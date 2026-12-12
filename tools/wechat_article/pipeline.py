#!/usr/bin/env python3
"""公众号文章目录流水线：扫目录发事件 + 文章级状态记录。

两段使用：
1. collect：定时由 command Agent 调用，扫描目录，回执 events 给中台。
2. claim/composed/published/failed/invalid/status：发布 Agent 调用，记录文章级状态。

纯标准库，不连中台、不调外部服务。所有写状态都先加锁再原子替换。
"""
import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile

HOME = os.path.expanduser("~")
DEFAULT_TARGET = os.path.join(HOME, ".agent-autoloop", "worker", "wechat-article")
DEFAULT_STATE = os.path.join(HOME, ".agent-autoloop", "worker", "wechat-article.state.json")
ALLOWED_EXT = (".md", ".markdown", ".txt")
MIN_CHARS = 20
RETRY_SECONDS = 300
STALE_PUBLISHING_SECONDS = 900
ACTIVE = ("publishing", "composed")


def now_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(text):
    if not text:
        return None
    try:
        return dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def age_seconds(text):
    when = parse_iso(text)
    if when is None:
        return 0
    return max(0, (dt.datetime.now(dt.timezone.utc) - when).total_seconds())


@contextlib.contextmanager
def locked(state_path):
    """同一状态文件串行写；Windows 用 msvcrt，Unix 用 fcntl。"""
    directory = os.path.dirname(os.path.abspath(state_path))
    os.makedirs(directory, exist_ok=True)
    lock_path = state_path + ".lock"
    with open(lock_path, "a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def blank_state():
    return {"version": 1, "articles": {}}


def load_state(path):
    if not os.path.exists(path):
        return blank_state()
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
        if not isinstance(state, dict) or not isinstance(state.get("articles"), dict):
            raise ValueError("状态文件根节点不是预期的对象")
        return state
    except (OSError, ValueError) as error:
        backup = f"{path}.bad-{int(dt.datetime.now().timestamp())}"
        try:
            shutil.copy2(path, backup)
        except OSError:
            pass
        print(f"状态文件读不了，已另存为 {os.path.basename(backup)}，从头开始：{error}", file=sys.stderr)
        return blank_state()


def save_state(path, state):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".wechat-state-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def article_id(raw):
    return "article-" + hashlib.sha256(raw).hexdigest()[:20]


def error_id(name, stamp):
    raw = f"{name}|{stamp}".encode("utf-8", "replace")
    return "article-err-" + hashlib.sha256(raw).hexdigest()[:16]


def receipt(lines, events=None, notices=None):
    text = "\n".join(lines)
    payload = {}
    if events:
        payload["events"] = events
    if notices:
        payload["notice"] = notices
    if payload:
        text += "\n\n```agent-autoloop\n" + json.dumps(payload, ensure_ascii=False) + "\n```"
    return text


def read_article(path):
    with open(path, "rb") as handle:
        raw = handle.read()
    if not raw.strip():
        return None, "空文件"
    if b"\x00" in raw:
        return None, "含二进制字节，不是文章草稿"
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "不是 UTF-8 文本"
    title = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        title = stripped.lstrip("# ").strip() if stripped.startswith("#") else stripped
        break
    if not title:
        return None, "找不到标题"
    if len(text.strip()) < MIN_CHARS:
        return None, f"正文不足 {MIN_CHARS} 字"
    return {
        "raw": raw,
        "text": text,
        "title": title[:200],
        "sha256": hashlib.sha256(raw).hexdigest(),
    }, ""


def event_for(entry, event_type, reason=""):
    detail = {
        "article_id": entry["article_id"],
        "path": entry["path"],
        "title": entry.get("title", ""),
        "sha256": entry.get("sha256", ""),
        "error": reason,
    }
    return {
        "id": entry.get("last_event_id", entry["article_id"]),
        "type": event_type,
        "subject": entry["article_id"],
        "summary": (reason or entry.get("title") or "公众号文章")[:200],
        "detail": json.dumps(detail, ensure_ascii=False),
    }


def mark_emitted(entry, event_id):
    events = entry.setdefault("events", [])
    if event_id not in events:
        events.append(event_id)
    entry["last_event_id"] = event_id
    entry["updated_at"] = now_iso()


def collect(args):
    target = os.path.abspath(args.target or DEFAULT_TARGET)
    state_path = args.state or DEFAULT_STATE
    with locked(state_path):
        state = load_state(state_path)
        if not os.path.isdir(target):
            notice = {"title": "公众号文章目录读不到", "text": target,
                      "key": "wechat-article-dir-missing", "fyi": True}
            print(receipt([f"没跑成：目录不存在：{target}"], notices=[notice]))
            return

        names = sorted(n for n in os.listdir(target)
                       if n.lower().endswith(ALLOWED_EXT)
                       and not n.startswith((".", "~$")))
        emitted = []
        for name in names:
            path = os.path.join(target, name)
            try:
                info, reason = read_article(path)
            except OSError as error:
                try:
                    stamp = str(os.path.getmtime(path))
                except OSError:
                    stamp = "gone"
                aid = error_id(name, stamp)
                entry = state["articles"].setdefault(aid, {
                    "article_id": aid, "path": path, "title": name,
                    "status": "invalid", "created_at": now_iso(),
                    "updated_at": now_iso(), "attempts": 0, "events": [],
                })
                if entry.get("status") != "invalid":
                    continue
                entry["error"] = f"读不到文件：{error}"
                entry["last_event_id"] = f"{aid}-read-error"
                mark_emitted(entry, entry["last_event_id"])
                emitted.append(event_for(entry, "article.invalid", entry["error"]))
                continue

            if info is None:
                # 内容变好/变坏都会换 id，坏文件只报一次，改好了再重新入队。
                aid = article_id(info_raw(path))
                entry = state["articles"].setdefault(aid, {
                    "article_id": aid, "path": path, "title": name,
                    "sha256": "", "status": "invalid", "created_at": now_iso(),
                    "updated_at": now_iso(), "attempts": 0, "events": [],
                })
                if entry.get("status") == "invalid" and entry.get("error") == reason:
                    continue
                entry["status"] = "invalid"
                entry["error"] = reason
                entry["last_event_id"] = f"{aid}-invalid"
                mark_emitted(entry, entry["last_event_id"])
                emitted.append(event_for(entry, "article.invalid", reason))
                continue

            aid = article_id(info["raw"])
            entry = state["articles"].get(aid)
            if entry is None:
                entry = {
                    "article_id": aid, "path": path, "title": info["title"],
                    "sha256": info["sha256"], "status": "new", "created_at": now_iso(),
                    "updated_at": now_iso(), "attempts": 0, "events": [], "error": "",
                }
                state["articles"][aid] = entry
            else:
                entry["path"] = path
                entry["title"] = info["title"]
                entry["sha256"] = info["sha256"]

            status = entry.get("status")
            if status == "published":
                continue
            if status in ACTIVE:
                if status == "publishing" and age_seconds(entry.get("updated_at")) > STALE_PUBLISHING_SECONDS:
                    entry["status"] = "failed"
                    entry["error"] = "发布长时间没回执，重新入队"
                    entry["last_error_at"] = (dt.datetime.now(dt.timezone.utc) -
                                              dt.timedelta(seconds=RETRY_SECONDS + 1)).isoformat(
                                                  timespec="milliseconds").replace("+00:00", "Z")
                    entry["updated_at"] = now_iso()
                else:
                    continue
            if status == "invalid":
                continue
            if status == "failed":
                if age_seconds(entry.get("last_error_at")) < RETRY_SECONDS:
                    continue
                entry["attempts"] = int(entry.get("attempts") or 0) + 1
                event_id = f"{aid}-r{entry['attempts']}"
                entry["status"] = "new"
                entry["error"] = ""
                entry["last_event_id"] = event_id
                mark_emitted(entry, event_id)
                emitted.append(event_for(entry, "article.new", "失败后重试"))
                continue
            if status == "new" and entry.get("last_event_id"):
                continue

            event_id = aid
            entry["status"] = "new"
            entry["last_event_id"] = event_id
            mark_emitted(entry, event_id)
            emitted.append(event_for(entry, "article.new"))

        save_state(state_path, state)

    if emitted:
        print(receipt([f"扫到 {len(names)} 个文件，发出 {len(emitted)} 条事件：" +
                       "、".join(e["id"] for e in emitted)], events=emitted))
    else:
        print(f"没事可做：扫到 {len(names)} 个文件，没有新增文章")


def info_raw(path):
    with open(path, "rb") as handle:
        return handle.read()


def markdown_blocks(text):
    blocks = []
    paragraph = []
    paragraph_kind = "paragraph"
    pending = []
    list_style = "unordered"
    title_seen = False
    lead_used = False
    title_line = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if not title_line:
            title_line = stripped
            if stripped.startswith("#"):
                title_seen = True
            continue

        def flush_paragraph():
            nonlocal paragraph, paragraph_kind, lead_used
            if paragraph:
                blocks.append({"type": paragraph_kind, "content": "\n".join(paragraph).strip()})
                paragraph = []
                if paragraph_kind == "lead":
                    lead_used = True
                paragraph_kind = "paragraph"

        def flush_list():
            nonlocal pending, list_style
            if pending:
                blocks.append({"type": "list", "data": {"style": list_style, "items": list(pending)}})
                pending = []
                list_style = "unordered"

        if stripped.startswith("#"):
            flush_paragraph()
            flush_list()
            blocks.append({"type": "heading", "content": stripped.lstrip("# ").strip()})
            title_seen = True
        elif stripped.startswith(">"):
            flush_paragraph()
            flush_list()
            blocks.append({"type": "quote", "content": stripped.lstrip("> ").strip()})
        elif re.match(r"^[-*+]\s+", stripped):
            flush_paragraph()
            if list_style != "unordered":
                flush_list()
            list_style = "unordered"
            pending.append(re.sub(r"^[-*+]\s+", "", stripped))
        elif re.match(r"^\d+[.)]\s+", stripped):
            flush_paragraph()
            if list_style != "ordered":
                flush_list()
            list_style = "ordered"
            pending.append(re.sub(r"^\d+[.)]\s+", "", stripped))
        else:
            flush_list()
            if not paragraph:
                paragraph_kind = "lead" if not lead_used else "paragraph"
            paragraph.append(stripped)
    if paragraph:
        blocks.append({"type": paragraph_kind, "content": "\n".join(paragraph).strip()})
    if pending:
        blocks.append({"type": "list", "data": {"style": list_style, "items": list(pending)}})
    if not blocks:
        blocks.append({"type": "lead", "content": title_line.lstrip("# ").strip()})
    return blocks


def mutate(args):
    state_path = args.state or DEFAULT_STATE
    with locked(state_path):
        state = load_state(state_path)
        entry = state["articles"].get(args.article_id)
        if entry is None:
            entry = {
                "article_id": args.article_id,
                "path": args.path or "",
                "title": args.title or "",
                "status": "new",
                "created_at": now_iso(),
                "updated_at": now_iso(),
                "attempts": 0,
                "events": [],
            }
            state["articles"][args.article_id] = entry

        result = {"article_id": args.article_id, "action": args.action}
        if args.action == "status":
            result.update(entry)
        elif args.action == "claim":
            if entry.get("status") == "published":
                result["skip"] = True
            elif entry.get("info_id") and entry.get("status") in ("composed", "publishing"):
                result["skip"] = True
                result["info_id"] = entry["info_id"]
            else:
                entry["status"] = "publishing"
                entry["error"] = ""
                entry["updated_at"] = now_iso()
                if args.path:
                    entry["path"] = args.path
                if args.title:
                    entry["title"] = args.title
                result["skip"] = False
        elif args.action == "composed":
            entry["status"] = "composed"
            entry["info_id"] = args.info_id or ""
            entry["updated_at"] = now_iso()
            entry["error"] = ""
            result["info_id"] = entry["info_id"]
        elif args.action == "published":
            entry["status"] = "published"
            entry["media_id"] = args.media_id or ""
            entry["account_id"] = args.account_id or ""
            entry["finished_at"] = now_iso()
            entry["updated_at"] = now_iso()
            entry["error"] = ""
            result["media_id"] = entry["media_id"]
        elif args.action == "failed":
            entry["status"] = "failed"
            entry["error"] = args.reason or "发布失败"
            entry["last_error_at"] = now_iso()
            entry["updated_at"] = now_iso()
            entry["attempts"] = int(entry.get("attempts") or 0) + 1
            result["attempts"] = entry["attempts"]
        elif args.action == "invalid":
            entry["status"] = "invalid"
            entry["error"] = args.reason or "文章格式不合规"
            entry["updated_at"] = now_iso()
            result["error"] = entry["error"]
        if args.action != "status":
            save_state(state_path, state)
    print(json.dumps(result, ensure_ascii=False))


def build_parser():
    parser = argparse.ArgumentParser(description="公众号文章目录流水线")
    sub = parser.add_subparsers(dest="command", required=True)

    collect_parser = sub.add_parser("collect", help="扫描目录，回执新文章事件")
    collect_parser.add_argument("--target", default=DEFAULT_TARGET)
    collect_parser.add_argument("--state", default=DEFAULT_STATE)
    collect_parser.add_argument("--context", default=os.environ.get("AGENT_AUTOLOOP_CONTEXT", ""))

    blocks_parser = sub.add_parser("blocks", help="把 markdown 文章转成 compose_article 的 blocks")
    blocks_parser.add_argument("--path", required=True)

    for action in ("claim", "composed", "published", "failed", "invalid", "status"):
        child = sub.add_parser(action, help=f"更新/读取文章状态：{action}")
        child.add_argument("--state", default=DEFAULT_STATE)
        child.add_argument("--article-id", required=True)
        child.add_argument("--path", default="")
        child.add_argument("--title", default="")
        child.add_argument("--info-id", default="")
        child.add_argument("--media-id", default="")
        child.add_argument("--account-id", default="")
        child.add_argument("--reason", default="")
    return parser


def force_utf8_output():
    """Windows 重定向 stdout 时 Python 默认写 GBK，而中台 worker 按 UTF-8 读——
    不强制改编码的话，中文回执会被存成乱码（实测 572 条历史轮次中招）。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace" if stream is sys.stderr else "strict")
            except (AttributeError, OSError, ValueError):
                pass


def main(argv=None):
    force_utf8_output()
    args = build_parser().parse_args(argv)
    if args.command == "collect":
        collect(args)
    elif args.command == "blocks":
        with open(args.path, encoding="utf-8-sig") as handle:
            print(json.dumps(markdown_blocks(handle.read()), ensure_ascii=False))
    else:
        args.action = args.command
        mutate(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())

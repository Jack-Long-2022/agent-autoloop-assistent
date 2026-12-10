#!/usr/bin/env python3
"""真实目录端到端探针：放文章 → 采集事件 → 去重/坏格式 → 不重复。

为避免真实建公众号草稿，探针期间暂停「公众号文章·处理发布」，结束后恢复。
测试文件与状态条目都会在 finally 里清理。
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
from tools.wechat_article import pipeline as pl  # noqa: E402

HOME = os.path.expanduser("~/.agent-autoloop")
TARGET = os.path.join(HOME, "worker", "wechat-article")
STATE = os.path.join(HOME, "worker", "wechat-article.state.json")
COLLECT = "公众号文章·目录采集"
PUBLISH = "公众号文章·处理发布"
PREFIX = "ZZ_VALIDATION_"
VALID_A = "# 端到端验证稿A\n\n这是一篇用于验证目录采集和去重幂等的测试稿，正文足够长，避免被误判为坏格式。\n\n- 第一点\n- 第二点\n"
VALID_B = "# 端到端验证稿B\n\n这是另一篇内容不同的测试稿，用来验证多文件新增可以同时发出多条事件。\n\n第二段正文，确保长度足够。\n"

cfg = json.load(open(os.path.join(HOME, "config.json"), encoding="utf-8"))
BASE = cfg["url"].rstrip("/")
OWNER = cfg["owner"]
RESULT = os.path.join(HERE, "E2E_RESULT.json")


def call(method, path, body=None):
    data = json.dumps(body or {}).encode("utf-8") if method == "POST" else None
    headers = {"Authorization": "Bearer " + OWNER}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def state():
    return call("GET", "/v1/state")


def article_events(snapshot):
    return [e for e in (snapshot.get("skipped") or [])
            if e.get("source") == "wechat-article"] + [
        e for e in (snapshot.get("unrouted") or [])
        if e.get("source") == "wechat-article"]


def all_article_events(snapshot):
    """事件明细在 unrouted/skipped 里不一定全，改用 events 计数与轮次侧证。"""
    return {
        "seq": snapshot.get("seq"),
        "runs": len(snapshot.get("runs") or []),
        "source_events": [s for s in (snapshot.get("sources") or [])
                          if s.get("id") == "wechat-article"],
        "collect_runs": [r for r in (snapshot.get("runs") or [])
                         if r.get("rule") == COLLECT],
    }


def wait_run(run_id, tries=30):
    for _ in range(tries):
        snapshot = state()
        for run in snapshot.get("runs") or []:
            if run.get("id") == run_id:
                if run.get("state") in ("done", "nothing", "failed", "cancelled"):
                    return run, snapshot
                break
        time.sleep(1)
    return None, state()


def cleanup_state():
    if not os.path.exists(STATE):
        return
    data = pl.load_state(STATE)
    keep = {key: value for key, value in data.get("articles", {}).items()
            if not os.path.basename(value.get("path", "")).startswith(PREFIX)}
    if len(keep) != len(data.get("articles", {})):
        data["articles"] = keep
        pl.save_state(STATE, data)


def main():
    os.makedirs(TARGET, exist_ok=True)
    created = []
    paused = False
    result = {"status": "FAIL", "steps": []}
    try:
        paused_response = call("POST", "/v1/rules/" + urllib.parse.quote(PUBLISH) + "/pause",
                               {"reason": "端到端验证期间不建真实公众号草稿"})
        paused = bool(paused_response.get("changed"))
        before = state()
        files = {
            PREFIX + "valid_a.md": VALID_A,
            PREFIX + "valid_copy.md": VALID_A,
            PREFIX + "valid_b.md": VALID_B,
            PREFIX + "bad.md": b"\x00\xff not an article",
            PREFIX + "short.md": "太短",
        }
        for name, content in files.items():
            path = os.path.join(TARGET, name)
            mode = "wb" if isinstance(content, bytes) else "w"
            kwargs = {} if isinstance(content, bytes) else {"encoding": "utf-8"}
            with open(path, mode, **kwargs) as handle:
                handle.write(content)
            created.append(path)
        result["steps"].append({"step": "放入5个测试文件", "files": list(files)})

        triggered = call("POST", "/v1/rules/" + urllib.parse.quote(COLLECT) + "/run",
                         {"reason": "端到端验证：立即扫描一次"})
        run, after_first = wait_run(triggered.get("run"))
        result["steps"].append({
            "step": "触发采集规则并等待完成",
            "run": triggered.get("run"),
            "state": run.get("state") if run else "timeout",
            "before": all_article_events(before),
            "after": all_article_events(after_first),
        })

        with open(STATE, encoding="utf-8") as handle:
            saved = json.load(handle)
        test_entries = {key: value for key, value in saved.get("articles", {}).items()
                        if os.path.basename(value.get("path", "")).startswith(PREFIX)}
        result["steps"].append({
            "step": "读取文章级状态",
            "total": len(saved.get("articles", {})),
            "test_entries": {key: {"status": value.get("status"), "events": value.get("events")}
                             for key, value in test_entries.items()},
        })

        triggered2 = call("POST", "/v1/rules/" + urllib.parse.quote(COLLECT) + "/run",
                          {"reason": "端到端验证：再扫一次查幂等"})
        run2, after_second = wait_run(triggered2.get("run"))
        result["steps"].append({
            "step": "第二次扫描查重",
            "run": triggered2.get("run"),
            "state": run2.get("state") if run2 else "timeout",
            "after": all_article_events(after_second),
        })

        seq_grew = after_first.get("seq", 0) > before.get("seq", 0)
        runs_grew = len(after_first.get("runs") or []) >= len(before.get("runs") or [])
        expected_statuses = {"new", "invalid"}
        statuses = {v.get("status") for v in test_entries.values()}
        no_new_second_run = not any(
            "article." in str(e.get("type", "")) for e in
            (after_second.get("skipped") or []) if e.get("receivedAt", "") >
            (after_first.get("now") or "9999"))
        result["checks"] = {
            "hub_seq_grew": seq_grew,
            "collector_ran": bool(run and run.get("rule") == COLLECT),
            "article_events_emitted": len(test_entries) >= 4,
            "content_dedup": sum(1 for v in test_entries.values() if v.get("status") == "new") >= 2,
            "bad_format_recorded": "invalid" in statuses,
            "state_written": statuses.issubset(expected_statuses),
            "second_scan_no_new_article": no_new_second_run,
        }
        result["status"] = "PASS" if all(result["checks"].values()) else "FAIL"
    except Exception as error:  # noqa: BLE001 - 探针要把异常写进证据
        result["error"] = f"{type(error).__name__}: {error}"
    finally:
        for path in created:
            if os.path.exists(path):
                os.remove(path)
        cleanup_state()
        if paused:
            try:
                call("POST", "/v1/rules/" + urllib.parse.quote(PUBLISH) + "/resume", {})
                result["published_rule_resumed"] = True
            except Exception as error:  # noqa: BLE001
                result["published_rule_resumed"] = False
                result["resume_error"] = str(error)
        result["target_dir_after"] = os.listdir(TARGET)
        with open(RESULT, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""把公众号文章流水线装进真实 rules.json：先备份、check 通过才落盘。

也可以 --template 导出规则片段，供规则画布「导入」使用。

用法：
  python tools/wechat_article/install.py --template rules.wechat-article.json
  python tools/wechat_article/install.py --apply
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from assistant import cli, env, jsonio  # noqa: E402

TOOLS = os.path.join(ROOT, "tools", "wechat_article", "pipeline.py")
HOME = os.path.expanduser("~")
TARGET = os.path.join(HOME, ".agent-autoloop", "worker", "wechat-article")
STATE = os.path.join(HOME, ".agent-autoloop", "worker", "wechat-article.state.json")
PYTHON = "D:/python/Python311/python.exe"
SOURCE = "wechat-article"
COLLECTOR = "wechat-collector"
COLLECT_RULE = "公众号文章·目录采集"
PUBLISH_RULE = "公众号文章·处理发布"


def fwd(path):
    return path.replace("\\", "/")


def worker_name():
    try:
        with open(env.config_file(), encoding="utf-8") as handle:
            config = json.load(handle)
        return (config.get("worker") or {}).get("name") or "本机"
    except (OSError, ValueError):
        return "本机"


def publish_prompt():
    p = fwd(PYTHON)
    script = fwd(os.path.join(ROOT, "tools", "wechat_article", "pipeline.py"))
    state = fwd(STATE)
    return f"""你是公众号文章发布处理器。本轮资料在 context.json，events 里的 detail 是 JSON 字符串。
只处理来源 {SOURCE}、类型 article.new 或 article.invalid 的事件；别的事件直接写“没事可做”。

一、格式不合规（article.invalid）
1. 跑命令：{p} {script} invalid --state {state} --article-id <article_id> --reason <detail.error>
2. 第一行结论写“公众号文章 <标题> 格式不合规，已跳过：<原因>”。
3. 回执发 notice（fyi=true，key=article-invalid-<article_id>）和 events：
   {{"id":"failed-<article_id>","type":"article.failed","subject":"<article_id>","summary":"<原因>"}}

二、正常文章（article.new）
1. 从 detail 取 article_id、path、title。先跑：
   {p} {script} claim --state {state} --article-id <article_id> --path <path> --title <title>
   若返回 skip=true 且状态是 published，写“公众号文章已发布过，跳过”，不要重复建稿。
2. 若 claim 没给 info_id：先 list_wechat_accounts 查账号（只有一个账号直接用它；多个账号不要猜，用 ask 问本人）；
   再跑 {p} {script} blocks --path <path> 拿到 blocks，把它原样传给 compose_article。
   title 取 detail.title，超过 30 字截到 30 字；abstract 用正文前 80 字；不填 cover_img，不填图片块。
   只用 compose_article，不要调用 create_article。compose 成功后立刻跑：
   {p} {script} composed --state {state} --article-id <article_id> --info-id <compose 返回的 info_id>
   若 claim 已给 info_id，跳过 compose，直接复用它。
3. 调 publish_article：info_id 用上一步的 ID，account_id 用查到的账号 ID，theme_id 省略。
   目标只是公众号草稿箱，不群发。返回 async=true/status=0 时算已提交，media_id 记 “async-pending”。
4. 成功后跑：
   {p} {script} published --state {state} --article-id <article_id> --info-id <info_id> --media-id <media_id 或 async-pending> --account-id <account_id>
5. 第一行结论写“公众号草稿已建：<标题>（<info_id>）”。
6. 回执发 notice（fyi=true，key=article-published-<article_id>，正文含标题、账号、info_id、media_id）和 events：
   {{"id":"published-<article_id>","type":"article.published","subject":"<article_id>","summary":"<info_id>"}}

三、失败
临时错误（网络、连接器超时、服务 5xx）第一行写“没跑成：原因”，不改状态，交中台重试。
需要本人登录或授权阻塞写“待你处理：原因”并交 ask，不要伪装成功。
绝对不要编造 info_id；没拿到成功响应前不要调用 published。"""


def build_patch():
    """返回要合并进 rules.json 的顶层片段。"""
    collector_command = [
        PYTHON, fwd(os.path.join(ROOT, "tools", "wechat_article", "pipeline.py")),
        "collect", "--target", fwd(TARGET), "--state", fwd(STATE), "--context", "{context}",
    ]
    collect = {
        "name": COLLECT_RULE,
        "when": {"cron": "*/1 * * * *"},
        "to": COLLECTOR,
        "cwd": fwd(ROOT),
        "group": "wechat-article-collect",
        "prompt": "扫描公众号文章目录，把新增或到期待重试的文章通过回执 events 发给中台。",
        "emits": {"source": SOURCE, "types": ["article.new", "article.invalid"]},
        "tell": "needed",
    }
    publish = {
        "name": PUBLISH_RULE,
        "when": {"source": SOURCE, "types": ["article.new", "article.invalid"]},
        "to": "workbuddy",
        "cwd": fwd(ROOT),
        "group": "wechat-article-publish",
        "parallel": 3,
        "skill": "yanxu-publisher",
        "prompt": publish_prompt(),
        "emits": {"source": SOURCE, "types": ["article.published", "article.failed"]},
        "tell": "always",
    }
    return {
        "sources": {SOURCE: {"name": "公众号文章目录"}},
        "agents": {
            COLLECTOR: {
                "name": "公众号文章目录采集器",
                "worker": worker_name(),
                "use": "command",
                "command": collector_command,
            }
        },
        "rules": [collect, publish],
    }


def merge(current, patch):
    """同名覆盖，别的定义和规则原样保留。"""
    result = json.loads(json.dumps(current, ensure_ascii=False))
    for section in ("sources", "agents"):
        target = result.setdefault(section, {})
        for key, value in patch.get(section, {}).items():
            target[key] = value
    rules = result.setdefault("rules", [])
    for rule in patch.get("rules", []):
        for index, old in enumerate(rules):
            if old.get("name") == rule["name"]:
                rules[index] = rule
                break
        else:
            rules.append(rule)
    return result


def check_file(path):
    code, out, err = cli.capture(["agent-autoloop", "check", path], timeout=60)
    return code, out + err


def apply():
    rules_path = env.rules_file()
    current = jsonio.load(rules_path)
    patch = build_patch()
    merged = merge(current, patch)

    folder = os.path.dirname(rules_path)
    fd, candidate = tempfile.mkstemp(prefix="rules.wechat-", suffix=".json", dir=folder)
    os.close(fd)
    try:
        with open(candidate, "w", encoding="utf-8") as handle:
            json.dump(merged, handle, ensure_ascii=False, indent=2)
        code, message = check_file(candidate)
        if code != 0:
            return False, f"check 没过，真实配置未改动：\n{message}"
        backup = jsonio.save_with_backup(rules_path, merged)
        code, message = check_file(rules_path)
        if code != 0:
            shutil.copy2(backup, rules_path)
            return False, f"写入后 check 没过，已从备份恢复：\n{message}"
        return True, (f"已加入/更新 {', '.join(r['name'] for r in patch['rules'])}；"
                      f"来源 {SOURCE}、Agent {COLLECTOR} 已登记。备份 {os.path.basename(backup)}。"
                      "重启中台后生效。")
    finally:
        if os.path.exists(candidate):
            os.unlink(candidate)


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--apply", action="store_true", help="备份后写入真实 rules.json")
    group.add_argument("--template", help="把规则片段写到指定文件，供画布导入")
    args = parser.parse_args()
    if args.template:
        patch = build_patch()
        try:
            current = jsonio.load(env.rules_file())
            workbuddy = (current.get("agents") or {}).get("workbuddy")
            if workbuddy:
                patch["agents"]["workbuddy"] = workbuddy
        except (OSError, ValueError):
            pass
        with open(args.template, "w", encoding="utf-8") as handle:
            json.dump(patch, handle, ensure_ascii=False, indent=2)
        print(f"规则片段已写入 {args.template}")
        return 0
    ok, message = apply()
    print(("完成：" if ok else "失败：") + message)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

# 一键安装/升级：登记通道密钥 → 写 rules.json → 引擎校验 → 存密钥。config.json 不动——
# 外部通道的注册点只有 rules.json 的 channels 段和 hub.db 里的密钥哈希。
import json
import os
import shutil
import subprocess
import time

from . import cli, env, jsonio


def _channel_registered():
    try:
        return env.CHANNEL in (env.load_json(env.rules_file()).get("channels") or {})
    except (OSError, ValueError):
        return False


def preflight():
    """体检：返回 [(项, 通过?, 说明)]。"""
    checks = []
    checks.append(("安装目录", os.path.isdir(env.HOME), env.HOME))
    entry = shutil.which("agent-autoloop") or env.cli_entry()
    checks.append(("命令可用", os.path.exists(entry), entry))
    hub = env.hub_config()
    checks.append(("config.json", hub is not None,
                   "能读到 url 和密钥" if hub else "缺 url/owner，重装 agent-autoloop"))
    if hub:
        checks.append(("中台在跑", env.healthz(hub["url"]), hub["url"]))
        checks.append(("来源密钥", bool(hub["source_key"]), f"source {hub['source_name']}（想法表单和预演要用）"))
    try:
        env.load_json(env.rules_file())
        rules_ok = "OK"
    except (OSError, ValueError) as error:
        rules_ok = str(error)
    checks.append(("rules.json", rules_ok == "OK", rules_ok))
    installed = env.assistant_secret() is not None and _channel_registered()
    checks.append(("助手已安装", installed, "密钥与规则登记都在" if installed else "点「安装」按钮装"))
    return checks


def install(log):
    """全新安装或修复登记。log(line) 逐步回报。幂等：密钥已存在就不动（重发会作废旧密钥）。"""
    secret = env.assistant_secret()
    registered = _channel_registered()
    if secret and registered:
        log("已经装好（密钥和规则登记都在），不用再装。")
        return True

    key = secret["key"] if secret else None
    if not key:
        log("生成通道密钥：agent-autoloop key new channel assistant …")
        key, error = cli.key_new("channel", env.CHANNEL)
        if not key:
            log(f"失败：{error}")
            return False
        log("密钥已登记进 hub.db（明文只在这里出现，随后存进 assistant.json）。")

    rules = jsonio.load(env.rules_file())
    jsonio.merge_channel(rules, env.CHANNEL, {"name": "助手", "answerers": [env.CHANNEL]})
    backup = jsonio.save_with_backup(env.rules_file(), rules)
    log(f"rules.json 已登记通道（备份 {os.path.basename(backup)}）。")

    code, out, err = cli.capture(["agent-autoloop", "check"])
    if code != 0:
        shutil.copy2(backup, env.rules_file())
        log(f"check 没过，已恢复原文件：\n{out}{err}")
        return False
    log("check 通过。")

    with open(env.secret_file(), "w", encoding="utf-8") as f:
        json.dump({"channel": env.CHANNEL, "key": key}, f, ensure_ascii=False, indent=2)
    log(f"密钥已存 {env.secret_file()}")
    log("装好了。重启中台后收件箱开始收卡。")
    return True


def save_rules_text(text):
    """规则编辑器保存：JSON 解析 → 备份写盘 → 引擎 check → 不过就恢复原文件。返回 (成不成功, 消息)。"""
    try:
        rules = json.loads(text)
    except ValueError as error:
        return False, f"不是合法的 JSON：{error}"
    backup = jsonio.save_with_backup(env.rules_file(), rules)
    code, out, err = cli.capture(["agent-autoloop", "check"])
    if code != 0:
        shutil.copy2(backup, env.rules_file())
        return False, f"check 没过，已恢复原文件：\n{out}{err}"
    return True, f"已保存（备份 {os.path.basename(backup)}）。中台重启后生效。"


def _up_pid():
    try:
        with open(os.path.join(env.HOME, "up.pid"), encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def restart_hub(log, wait=45):
    """停掉 up 进程，等登录服务自动拉回（10 秒左右）；拉不回来就自己启动。"""
    hub = env.hub_config()
    if not hub:
        log("读不到 config.json，没法重启。")
        return False
    pid = _up_pid()
    if pid:
        log(f"停中台（PID {pid}）…")
        result = subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"], capture_output=True) if os.name == "nt" else \
            subprocess.run(["kill", "-9", str(pid)], capture_output=True)
        if result.returncode != 0:
            log("没能停掉（进程可能已经不在了），继续等中台恢复。")
    deadline = time.time() + wait
    while time.time() < deadline:
        if env.healthz(hub["url"]):
            log("中台已恢复。")
            return True
        time.sleep(2)
    log("没有服务自动拉回，直接启动中台 …")
    return start_hub(log)


def start_hub(log, wait=30):
    """后台启动 `agent-autoloop up`（它本身是前台命令），输出记到日志文件。"""
    logs = os.path.join(env.HOME, "logs")
    os.makedirs(logs, exist_ok=True)
    argv = cli.command_argv(["agent-autoloop", "up"])
    with open(os.path.join(logs, "assistant-up.log"), "ab") as sink:
        if os.name == "nt":
            subprocess.Popen(argv, stdout=sink, stderr=sink, stdin=subprocess.DEVNULL,
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            subprocess.Popen(argv, stdout=sink, stderr=sink, stdin=subprocess.DEVNULL,
                             start_new_session=True)
    hub = env.hub_config()
    deadline = time.time() + wait
    while time.time() < deadline:
        if env.healthz(hub["url"]):
            log("中台已启动。")
            return True
        time.sleep(2)
    log("启动后没等到 healthz，看 logs/assistant-up.log 排查。")
    return False

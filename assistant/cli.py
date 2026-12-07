# agent-autoloop 命令行封装：谁能跑（白名单）、怎么跑（子进程拿完整输出）。
import json
import os
import shutil
import subprocess

# 要按 y 交互确认的命令，窗口里跑会卡死
INTERACTIVE = {"restore", "uninstall", "init", "join", "mcp"}


def check_command(line):
    """把输入行变成 argv；不合规抛 ValueError 并说明原因。"""
    argv = line.split()
    if not argv:
        raise ValueError("空的")
    if argv[0] != "agent-autoloop":
        raise ValueError("这里只跑 agent-autoloop 开头的命令；别的去终端。")
    if len(argv) > 1 and argv[1] in INTERACTIVE:
        raise ValueError(f"{argv[1]} 要在终端里交互确认（窗口里会卡死）；去真终端跑。")
    return argv


def command_argv(argv):
    """真正要启动的进程：Windows 上 .cmd 要经 cmd /c。"""
    entry = shutil.which("agent-autoloop") or os.path.join(
        os.path.expanduser("~"), ".agent-autoloop", "app", "bin", "agent-autoloop.cmd")
    if os.name == "nt":
        return ["cmd", "/c", entry, *argv[1:]]
    return [entry, *argv[1:]]


def capture(argv, timeout=120):
    """跑完拿全部输出：安装器（key new / check）和预演（emit --dry-run）用。"""
    done = subprocess.run(command_argv(argv), capture_output=True, timeout=timeout)
    return (done.returncode,
            done.stdout.decode("utf-8", "replace"),
            done.stderr.decode("utf-8", "replace"))


def key_new(kind, name):
    """生成并登记密钥；返回 (密钥或 None, 错误文本)。密钥明文只在 key new 的 stdout 出现一次。"""
    code, out, err = capture(["agent-autoloop", "key", "new", kind, name])
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    if code != 0 or not lines:
        return None, (err.strip() or out.strip() or f"退出码 {code}")
    return lines[-1], ""


def emit_dry_run(event):
    """事件预演：跑官方 `emit --dry-run`，纯本地不连中台。返回 (输出, 错误)。"""
    argv = ["agent-autoloop", "emit", event["type"]]
    if event.get("subject"):
        argv += ["--subject", event["subject"]]
    if event.get("summary"):
        argv += ["--summary", event["summary"]]
    if event.get("detail"):
        argv += ["--detail", event["detail"]]
    if event.get("link"):
        argv += ["--link", event["link"]]
    code, out, err = capture(argv + ["--dry-run"])
    return out.strip(), (err.strip() if code != 0 else "")

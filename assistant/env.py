# 本机 agent-autoloop 环境：装在哪、中台在不在跑、密钥从哪来。全部现读不缓存。
import json
import os
import urllib.request

HOME = os.path.join(os.path.expanduser("~"), ".agent-autoloop")
CHANNEL = "assistant"  # 本工具在中台登记的通道名


def config_file():
    return os.path.join(HOME, "config.json")


def rules_file():
    return os.path.join(HOME, "rules.json")


def secret_file():
    # 本工具自己的通道密钥。外部通道的密钥归自己保管，不进 config.json。
    return os.path.join(HOME, "assistant.json")


def cli_entry():
    # 官方安装把 app/bin 加进用户 PATH；这里兜底指到仓库里的 wrapper（.cmd 自己会找 node）。
    return os.path.join(HOME, "app", "bin", "agent-autoloop.cmd")


def cli_main():
    return os.path.join(HOME, "app", "cli", "main.ts")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def hub_config():
    """{url, owner, source_name, source_key}；没装或 config 坏了返回 None。"""
    try:
        config = load_json(config_file())
    except (OSError, ValueError):
        return None
    url = config.get("url")
    if not url and config.get("hub", {}).get("listen"):
        url = "http://" + config["hub"]["listen"]
    if not url:
        return None
    source = config.get("source") or {}
    return {
        "url": url,
        "owner": config.get("owner"),
        "source_name": source.get("name", "local"),
        "source_key": source.get("key"),
    }


def assistant_secret():
    """本工具登记的通道密钥 {"channel","key"}；没安装返回 None。"""
    try:
        return load_json(secret_file())
    except (OSError, ValueError):
        return None


def healthz(url, timeout=3):
    """中台在不在跑。/healthz 不要密钥。"""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/healthz", timeout=timeout) as r:
            return json.load(r).get("ok") is True
    except (OSError, ValueError):
        return False

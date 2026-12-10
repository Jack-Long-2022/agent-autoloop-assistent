"""质量基线入口：一条命令跑完整回归（编译检查 + 全量单测）。

用法：
    python tests/run_baseline.py

后续任何代码改动，只要这个脚本全绿，就说明前面的功能没被破坏。
退出码 0 = 全部通过；非 0 = 有失败，阻止提交/合并。
"""
import importlib.util
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
PACKAGES = [os.path.join(ROOT, "assistant"), TESTS]

# 离屏 Qt，保证无人值守、CI 和服务器都能跑，不弹窗。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def compile_check():
    print("[1/2] 编译检查 ...")
    result = subprocess.run(
        [sys.executable, "-m", "compileall", "-q", *PACKAGES],
        cwd=ROOT,
    )
    if result.returncode != 0:
        print("  编译失败")
        return False
    print("  编译通过")
    return True


def run_tests():
    print("[2/2] 全量单测 ...")
    # Qt 子进程在管道末端退出时可能崩在 teardown；落临时文件再读回，退出码才可信。
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as output:
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", TESTS, "-v"],
            cwd=ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        output.seek(0)
        print(output.read(), end="")
    return result.returncode == 0


def missing_deps():
    """先查依赖，免得最后抛一堆 ModuleNotFoundError 让人猜解释器。"""
    missing = [name for name in ("PySide6", "qfluentwidgets")
               if importlib.util.find_spec(name) is None]
    return missing


def suggest_python():
    candidates = [
        os.environ.get("WORKBUDDY_PYTHON", ""),
        "D:/python/Python311/python.exe",
        "C:/Python311/python.exe",
        "C:/Users/Administrator/AppData/Local/Programs/Python/Python311/python.exe",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return "装了 requirements.txt 里依赖的 Python 3.11"


def main():
    missing = missing_deps()
    if missing:
        print("质量基线：失败 ❌")
        print(f"  当前解释器 {sys.executable} 缺：{'、'.join(missing)}")
        print(f"  请改用：{suggest_python()} tests/run_baseline.py")
        print("  安装依赖：pip install -r requirements.txt")
        return 2
    ok = compile_check() and run_tests()
    print("\n" + ("质量基线：通过 ✅" if ok else "质量基线：失败 ❌"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

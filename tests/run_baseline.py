"""质量基线入口：一条命令跑完整回归（编译检查 + 全量单测）。

用法：
    python tests/run_baseline.py

后续任何代码改动，只要这个脚本全绿，就说明前面的功能没被破坏。
退出码 0 = 全部通过；非 0 = 有失败，阻止提交/合并。
"""
import os
import subprocess
import sys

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
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", TESTS, "-v"],
        cwd=ROOT,
    )
    return result.returncode == 0


def main():
    ok = compile_check() and run_tests()
    print("\n" + ("质量基线：通过 ✅" if ok else "质量基线：失败 ❌"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

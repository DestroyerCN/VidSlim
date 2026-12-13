# -*- coding: utf-8 -*-
"""测试脚本共用的小工具：让「打印 ✗」真的变成「测试失败」。

背景（2026-12-13 code review 的 A-6）：
项目里有 9 个测试用 `print("✓ ...")` / `print("✗ ...")` 表达判断，
但从不设退出码。而 `_dev/t.py` 判一个测试过没过，看的是
`r.returncode == 0` —— 于是**输出里打满 ✗ 也照样记成通过**。
`test_engine.py`（3176 行状态机的主测试）就是这样一棵"全绿"的假树。

用法：

    from _tutil import Result

    def main():
        r = Result("test_xxx")
        r.ok("不会重复劳动", pending == 0, f"仍有 {pending} 个待处理")
        r.ok("输出目录已建", os.path.isdir(out), out)
        return r.finish()      # 有失败就返回 1

    if __name__ == "__main__":
        sys.exit(main())

不强制改造全部旧测试 —— 只有被改到的那几个顺手接上即可。
新写的测试请直接用这个。
"""
import sys


class Result:
    """累计通过/失败，最后给一个能反映真实结果的退出码。"""

    def __init__(self, name: str = ""):
        self.name = name
        self.passed = 0
        self.failed = []

    def ok(self, label: str, cond: bool, detail="") -> bool:
        """记一条判断。cond 为假时打印 ✗ 并记入失败。"""
        if cond:
            self.passed += 1
            print("  ✓ %s" % label)
        else:
            self.failed.append(label if not detail else "%s（%s）" % (label, detail))
            print("  ✗ %s%s" % (label, ("：" + str(detail)) if detail else ""))
        return bool(cond)

    def info(self, text: str) -> None:
        """只打印，不参与判定。"""
        print("  " + text)

    def finish(self) -> int:
        """打印汇总并返回退出码（0 全过 / 1 有失败）。"""
        total = self.passed + len(self.failed)
        print("\n" + "=" * 60)
        print("%s：通过 %d / 共 %d" % (self.name or "测试", self.passed, total))
        if self.failed:
            print("失败 %d 项：" % len(self.failed))
            for f in self.failed:
                print("  - " + f)
        print("=" * 60)
        return 0 if not self.failed else 1


def silence_encoding() -> None:
    """Windows 控制台默认 GBK，打中文/符号会崩。统一成 utf-8。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

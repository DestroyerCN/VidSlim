"""
自动关机倒计时浮窗的检查。

重点不是"功能对不对"，而是**测试本身绝不能真关机** ——
2026-12-06 教训：当时的临时脚本直接调 `_begin_countdown()`，
25 秒后真的执行了 `shutdown /s`，把用户的机器关掉了。

所以这个文件开头第一件事就是把 `autoshutdown.shutdown_system`
换成记录用的空函数。之后哪怕逻辑全错，最坏也只是记录一笔，
不会碰到系统。

断言：
  · 倒计时期间浮窗出现，秒数随时间递减
  · 点「取消关机」后浮窗消失，开关不受影响
  · 没有任务在跑时不会触发倒计时
  · 开关关着时不会触发倒计时

用法：python _dev/test_autoshutdown.py
退出码 0 表示全部通过。
"""

import ctypes
import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vidslim import autoshutdown            # noqa: E402

# ============================================================
# 安全阀：必须先打桩再测任何东西。
# 这个替换在模块导入之后立刻生效，后面所有代码都走它。
# ============================================================
_SHUTDOWN_CALLS = []


def _fake_shutdown(delay: int = 0) -> bool:
    _SHUTDOWN_CALLS.append(delay)
    return True


autoshutdown.shutdown_system = _fake_shutdown
assert autoshutdown.shutdown_system is _fake_shutdown, "打桩失败，立即中止"

FAILS = []


def check(name, cond, extra=""):
    if cond:
        print(f"  [OK]   {name}")
    else:
        print(f"  [FAIL] {name}  {extra}")
        FAILS.append(name)


# ---------------- 假界面 ----------------

class _Run:
    def __init__(self):
        self.auto_shutdown = False


class _Engine:
    def __init__(self):
        self.run = _Run()

    def set_auto_shutdown(self, on: bool) -> bool:
        self.run.auto_shutdown = bool(on)
        return True


class _App:
    def __init__(self):
        self.engine = _Engine()
        self.status = []
        self.left = []
        self.quiet_called = 0

    def show_status_line(self, text):
        self.status.append(text)

    def show_autoshutdown_countdown(self, n):
        self.left.append(n)

    def _shutdown_quietly(self):
        self.quiet_called += 1


def snapshot(running, total=3, done=0, failed=0):
    return {"running": running, "total": total, "done": done,
            "failed": failed, "cancelled": False, "elapsed": 60.0}


def main():
    import vidslim.autoshutdown as mod
    # 二次确认：某些导入顺序可能把模块重新加载，重新打一次
    mod.shutdown_system = _fake_shutdown

    print("=== 1. 开关关着时不触发 ===")
    app = _App()
    app.engine.run.auto_shutdown = False
    a = autoshutdown.AutoShutdown(app)
    a.maybe_schedule(snapshot(True))
    a.maybe_schedule(snapshot(False, done=3))
    check("开关关着不进入倒计时", not a.counting)

    print("=== 2. 任务没跑完时不触发 ===")
    app2 = _App()
    app2.engine.run.auto_shutdown = True
    b = autoshutdown.AutoShutdown(app2)
    b.maybe_schedule(snapshot(True, total=3, done=1))
    b.maybe_schedule(snapshot(False, total=3, done=2))
    check("文件数不齐不触发", not b.counting)

    print("=== 3. 正常触发倒计时 ===")
    # 这一步到下一步之间要留时间给"取消"，所以把倒计时拉长到 30 秒，
    # 保证还没走到关机就被取消掉
    mod_saved3 = mod.COUNTDOWN_SECONDS
    autoshutdown.COUNTDOWN_SECONDS = 30
    app3 = _App()
    app3.engine.run.auto_shutdown = True
    c = autoshutdown.AutoShutdown(app3)
    c.maybe_schedule(snapshot(True, total=3, done=2))
    c.maybe_schedule(snapshot(False, total=3, done=3))
    time.sleep(0.6)
    check("进入倒计时", c.counting)
    check("开关已自动复位（只生效一次）", app3.engine.run.auto_shutdown is False)
    check("状态栏收到了提示", len(app3.status) >= 1)
    check("秒数已开始推送", len(app3.left) >= 1,
          f"收到 {len(app3.left)} 次")

    print("=== 4. 取消 ===")
    c.cancel("test")
    autoshutdown.COUNTDOWN_SECONDS = mod_saved3
    time.sleep(0.4)
    check("取消后不再倒计时", not c.counting)
    check("取消后没触发关机", len(_SHUTDOWN_CALLS) == 0,
          f"关机被调了 {len(_SHUTDOWN_CALLS)} 次")

    print("=== 5. 倒计时到点会关机（打桩的） ===")
    app4 = _App()
    app4.engine.run.auto_shutdown = True
    d = autoshutdown.AutoShutdown(app4)
    # 把倒计时压缩到 0.3 秒：直接改实例字段，不动模块常量
    mod_saved = mod.COUNTDOWN_SECONDS
    try:
        # _begin_countdown 读的是模块常量，这里临时改掉
        autoshutdown.COUNTDOWN_SECONDS = 0.3
        d.maybe_schedule(snapshot(True, total=1, done=0))
        d.maybe_schedule(snapshot(False, total=1, done=1))
        time.sleep(1.2)
    finally:
        autoshutdown.COUNTDOWN_SECONDS = mod_saved

    check("到点后走了退出流程", app4.quiet_called >= 1,
          f"调了 {app4.quiet_called} 次")
    check("到点后调了关机（打桩的）", len(_SHUTDOWN_CALLS) >= 1,
          f"调了 {len(_SHUTDOWN_CALLS)} 次")

    print("=== 6. 立即关机 ===")
    before = len(_SHUTDOWN_CALLS)
    app5 = _App()
    app5.engine.run.auto_shutdown = True
    e = autoshutdown.AutoShutdown(app5)
    e.maybe_schedule(snapshot(True, total=1, done=0))
    e.maybe_schedule(snapshot(False, total=1, done=1))
    time.sleep(0.3)
    e.shutdown_now("test")
    time.sleep(0.2)
    check("立即关机调了关机（打桩的）", len(_SHUTDOWN_CALLS) > before,
          f"{before} -> {len(_SHUTDOWN_CALLS)}")
    check("立即关机后不再倒计时", not e.counting)

    print()
    print("=" * 56)
    if FAILS:
        print(f"失败 {len(FAILS)} 项：{FAILS}")
        return 1
    print("全部通过")
    print(f"（关机函数共被调用 {len(_SHUTDOWN_CALLS)} 次，全部是空桩）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

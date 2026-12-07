# -*- coding: utf-8 -*-
"""用假引擎跑真实方法，验证自动继续的四个分支。"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vidslim import bridge as B  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [OK]   " + name)
    else:
        FAIL += 1
        print("  [FAIL] " + name + "  " + str(detail))


class FakeStore:
    def __init__(self, pending):
        self._pending = pending

    def pending_tasks(self, checked_only=False):
        return self._pending


class FakeEngine:
    def __init__(self, resume_on, pending, running=False, paused=False):
        self.run = types.SimpleNamespace(resume_on_start=resume_on)
        self.job_store = FakeStore(pending)
        self.is_running = running
        self.is_paused = paused
        self.started = 0
        self.paused_calls = 0

    def start(self):
        self.started += 1
        return True

    def pause(self):
        self.paused_calls += 1
        self.is_paused = True


class FakeBridge:
    engine = None
    _mark_dirty = lambda self: None


# 取出未绑定的方法，挂到一个最小对象上
fn = B.Bridge.maybe_resume_on_start


def run(eng):
    obj = types.SimpleNamespace(engine=eng, _mark_dirty=lambda: None)
    return fn(obj)


print("[1] 开关关着 → 不动")
e = FakeEngine(resume_on=False, pending=[1, 2])
r = run(e)
check("reason=disabled", r["reason"] == "disabled", r)
check("没有调用 start", e.started == 0, e.started)

print("\n[2] 开关开着但队列没有未完成任务 → 不动")
e = FakeEngine(resume_on=True, pending=[])
r = run(e)
check("reason=nothing_pending", r["reason"] == "nothing_pending", r)
check("没有调用 start", e.started == 0, e.started)

print("\n[3] 开关开着 + 有待执行任务 → 开跑")
e = FakeEngine(resume_on=True, pending=[1, 2, 3])
r = run(e)
check("started=True", r["started"] is True, r)
check("调用了一次 start", e.started == 1, e.started)
check("回报待执行数量", r.get("pending") == 3, r)

print("\n[4] 已经在跑 → 不重复启动")
e = FakeEngine(resume_on=True, pending=[1], running=True)
r = run(e)
check("reason=already_running", r["reason"] == "already_running", r)
check("没有调用 start", e.started == 0, e.started)

print("\n[5] 上次是暂停退出 → 起来后仍保持暂停")
e = FakeEngine(resume_on=True, pending=[1], paused=True)
r = run(e)
check("reason=paused", r["reason"] == "paused", r)
check("调用过 pause()", e.paused_calls == 1, e.paused_calls)

print("\n" + "=" * 50)
print("结果：通过 %d　失败 %d" % (PASS, FAIL))
print("=" * 50)
sys.exit(0 if FAIL == 0 else 1)

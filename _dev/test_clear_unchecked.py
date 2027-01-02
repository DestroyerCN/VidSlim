# -*- coding: utf-8 -*-
"""
「清空未勾选」：clear_unchecked 的批量行为。

覆盖：
  1 只删「待执行 + 未勾选」的那批
  2 已勾选的待执行、正在跑、已完成的都不动
  3 没有任何未勾选时，返回 tasks=0 且不报错
  4 删完会把引擎里对应的 job 也摘掉（统计条不残留）
"""

import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vidslim import (bridge as bridge_mod, cache as cache_mod,  # noqa: E402
                     engine as engine_mod, jobstore as jobstore_mod,
                     presets, runtime as runtime_mod)

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def make(tmp):
    st = presets.RuleStore(os.path.join(tmp, "r.json"))
    rt = runtime_mod.RuntimeStore(os.path.join(tmp, "rt.json"))
    eng = engine_mod.Engine(
        sample_cache=cache_mod.SampleCache(os.path.join(tmp, "c.json")),
        state=cache_mod.TaskState(os.path.join(tmp, "s.json")),
        rule_store=st, runtime_store=rt,
        job_store=jobstore_mod.JobStore(os.path.join(tmp, "q.json")))
    return eng, bridge_mod.Bridge(eng)


def names(store):
    return sorted(os.path.basename(t.path) for t in store.tasks)


def main():
    tmp = tempfile.mkdtemp(prefix="clruc_")
    try:
        print("[1] 只删待执行 + 未勾选")
        eng, br = make(os.path.join(tmp, "e1"))
        store = eng.job_store
        for name, checked, state in (("A", True, "pending"),
                                     ("B", False, "pending"),
                                     ("B2", False, "pending"),
                                     ("C", True, "running"),
                                     ("D", True, "done"),
                                     ("E", False, "done")):
            t = store.add_task(os.path.join(tmp, name), "", "r")
            t.checked = checked
            t.state = state
        store.save()
        r = br.clear_unchecked()
        check("返回 ok 且删了 2 条", r.get("ok") is True and r.get("tasks") == 2, r)
        check("剩下的 4 条是 A/C/D/E",
              names(store) == ["A", "C", "D", "E"], names(store))
        check("B/B2 已删", not any(n in names(store) for n in ("B", "B2")))
        check("已勾选 A 仍在", "A" in names(store))
        check("正在跑 C 仍在", "C" in names(store))
        check("已完成 D/E 仍在", "D" in names(store) and "E" in names(store))

        print("\n[2] 没有未勾选时安全返回")
        eng2, br2 = make(os.path.join(tmp, "e2"))
        store2 = eng2.job_store
        for name, checked, state in (("A", True, "pending"),
                                     ("C", True, "running"),
                                     ("D", True, "done")):
            t = store2.add_task(os.path.join(tmp, name), "", "r")
            t.checked = checked
            t.state = state
        store2.save()
        r2 = br2.clear_unchecked()
        check("无未勾选时 tasks=0", r2.get("ok") is True and r2.get("tasks") == 0, r2)
        check("任务一条没少", len(store2.tasks) == 3, names(store2))

        print("\n[3] 删完引擎里对应 job 也被摘掉")
        eng3, br3 = make(os.path.join(tmp, "e3"))
        store3 = eng3.job_store
        gone_dir = os.path.join(tmp, "gone")
        os.makedirs(gone_dir, exist_ok=True)
        t = store3.add_task(gone_dir, "", "r")
        t.checked = False
        t.state = "pending"
        store3.save()
        # 在引擎里挂上一个同路径的 job（模拟扫描后入了队列）
        job = eng3.add_folder(gone_dir, scan=False)
        check("前置：引擎里有这个 job", job is not None)
        r3 = br3.clear_unchecked()
        check("删除成功", r3.get("ok") is True and r3.get("tasks") == 1, r3)
        still = [j for j in eng3.jobs_snapshot()
                 if os.path.basename(j.path) == "gone"]
        check("引擎 job 已摘掉", not still, [j.path for j in still])

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

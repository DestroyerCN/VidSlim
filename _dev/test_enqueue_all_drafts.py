# -*- coding: utf-8 -*-
"""
「全部加入压缩任务」：enqueue_drafts 的批量行为。

覆盖：
  1 空草稿区            → 不报错，计数为 0
  2 多条待加入          → 一次全部送进扫描，扫完后各自成为任务
  3 重复调用            → 已在扫描/已在队列的不重复入队，计入 skipped
  4 指定路径列表        → 只处理给定子集，其余草稿保持待加入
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
FIX = os.path.join(ROOT, "_dev", "fixtures", "f_cover_mp4.mp4")


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def make_engine(tmp):
    st = presets.RuleStore(os.path.join(tmp, "r.json"))
    rt = runtime_mod.RuntimeStore(os.path.join(tmp, "rt.json"))
    eng = engine_mod.Engine(
        sample_cache=cache_mod.SampleCache(os.path.join(tmp, "c.json")),
        state=cache_mod.TaskState(os.path.join(tmp, "s.json")),
        rule_store=st, runtime_store=rt,
        job_store=jobstore_mod.JobStore(os.path.join(tmp, "q.json")))
    return eng, bridge_mod.Bridge(eng)


def make_dir(tmp, name):
    d = os.path.join(tmp, name)
    os.makedirs(d, exist_ok=True)
    # 每个目录各放一个真实视频，扫描才会通过
    shutil.copy(FIX, os.path.join(d, "a.mp4"))
    return d


def wait_all_task(store, n, timeout=60):
    import time
    end = time.time() + timeout
    while time.time() < end:
        if len(store.tasks) >= n:
            return True
        time.sleep(0.3)
    return len(store.tasks) >= n


def main():
    tmp = tempfile.mkdtemp(prefix="enqall_")
    try:
        print("[1] 空草稿区")
        eng, br = make_engine(os.path.join(tmp, "e1"))
        r = br.enqueue_drafts()
        check("空草稿返回 ok 且计数为 0",
              r.get("ok") is True and r.get("total") == 0, r)

        print("\n[2] 多条待加入一次送进扫描")
        eng2, br2 = make_engine(os.path.join(tmp, "e2"))
        store2 = eng2.job_store
        dirs = [make_dir(tmp, "d%d" % i) for i in (1, 2, 3)]
        for d in dirs:
            store2.add_draft(d, "")
        store2.save()
        r = br2.enqueue_drafts()
        check("三条全部排队", r.get("queued") == 3 and r.get("skipped") == 0, r)
        ok = wait_all_task(store2, 3)
        check("扫完变成 3 条任务", ok and len(store2.tasks) == 3,
              len(store2.tasks))
        check("草稿区已清空", len(store2.drafts) == 0, len(store2.drafts))

        print("\n[3] 重复调用不重复入队")
        eng3, br3 = make_engine(os.path.join(tmp, "e3"))
        store3 = eng3.job_store
        d1 = make_dir(tmp, "r1")
        d2 = make_dir(tmp, "r2")
        store3.add_draft(d1, "")
        store3.add_draft(d2, "")
        store3.save()
        br3.enqueue_drafts()
        wait_all_task(store3, 2)
        # 两条都已成为任务；再全部加入应没有可加入项
        r2 = br3.enqueue_drafts()
        check("已入队后再次全部加入不新增任务",
              len(store3.tasks) == 2 and r2.get("queued", 0) == 0, r2)

        print("\n[4] 指定路径子集")
        eng4, br4 = make_engine(os.path.join(tmp, "e4"))
        store4 = eng4.job_store
        s1, s2 = make_dir(tmp, "s1"), make_dir(tmp, "s2")
        store4.add_draft(s1, "")
        store4.add_draft(s2, "")
        store4.save()
        r3 = br4.enqueue_drafts([s1])
        wait_all_task(store4, 1)
        check("只入队给定路径", r3.get("total") == 1 and r3.get("queued") == 1, r3)
        check("另一条草稿仍在", store4.get_draft(s2) is not None
              and store4.get_draft(s1) is None)

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

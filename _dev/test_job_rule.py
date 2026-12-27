"""
路径级规则 + 单路径并发 的验证。

守三件事：
  1. 每条路径可以各自指定规则，扫描按各自的规则出方案
  2. 并发只发生在一条路径内 —— 不会同时跑两条路径的文件
  3. 正在处理的路径 / 正在用的规则锁住，别的路径和规则不受影响

用法：python _dev/test_job_rule.py
"""

import io
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS = 0
FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}" + (f"  {detail}" if detail else ""))


def main():
    from vidslim import cache, engine, presets, runtime

    tmp = tempfile.mkdtemp(prefix="jobrule_")
    try:
        st = presets.RuleStore(os.path.join(tmp, "rules.json"))
        rt = runtime.RuntimeStore(os.path.join(tmp, "rt.json"))
        eng = engine.Engine(
            sample_cache=cache.SampleCache(os.path.join(tmp, "c.json")),
            state=cache.TaskState(os.path.join(tmp, "s.json")),
            rule_store=st, runtime_store=rt)

        # 造两条路径 + 一条自定义规则
        pa = os.path.join(tmp, "A")
        pb = os.path.join(tmp, "B")
        os.makedirs(pa)
        os.makedirs(pb)

        r2 = st.add_blank()
        r2.name = "小体积"
        st.save()

        print("=" * 56)
        print("① 路径各自指定规则")
        print("=" * 56)

        j_a = eng.add_folder(pa)
        j_b = eng.add_folder(pb)
        check("两条路径都加进去了", j_a is not None and j_b is not None)

        ok, msg = eng.set_job_rule(pa, r2.id)
        check("给 A 指定规则成功", ok, msg)
        job_a = next(j for j in eng.jobs if j.path == pa)
        check("A 的 rule_id 记住了", job_a.rule_id == r2.id,
              f"实际 {job_a.rule_id!r}")

        job_b = next(j for j in eng.jobs if j.path == pb)
        check("B 仍跟随全局", job_b.rule_id == "")

        # _rule_for 各取各的
        check("A 取到自定义规则", eng._rule_for(job_a).id == r2.id)
        check("B 取到当前选中规则",
              eng._rule_for(job_b).id == st.active_id)

        print()
        print("=" * 56)
        print("② 空闲时占用信息为空")
        print("=" * 56)
        check("没有占用路径", eng.active_path == "")
        check("_active_job 为 None", eng._active_job() is None)

        print()
        print("=" * 56)
        print("③ 规则被删后回退到当前选中（不报错）")
        print("=" * 56)
        st.remove(r2.id)
        check("回退不抛异常", True)
        check("A 回退到全局当前规则",
              eng._rule_for(job_a).id == st.active_id,
              f"实际 {eng._rule_for(job_a).id!r}")

        print()
        print("=" * 56)
        print("④ 单路径并发：并发数大于路径文件数时不会跨路径")
        print("=" * 56)

        # 造假任务：A 有 1 个待处理文件，B 有 5 个
        from vidslim.engine import FolderJob, FileTask
        from vidslim.probe import MediaInfo
        out_a = os.path.join(pa, "vsOutput")
        out_b = os.path.join(pb, "vsOutput")
        job_a.tasks = [FileTask(src_path=os.path.join(pa, "a.mp4"),
                                folder=pa, out_dir=out_a)]
        job_b.tasks = [FileTask(src_path=os.path.join(pb, f"b{i}.mp4"),
                                folder=pb, out_dir=out_b) for i in range(5)]
        for t in job_a.tasks + job_b.tasks:
            t.status = engine.Status.PENDING

        eng._running = True
        eng._batch_paths = None
        eng._active_path = ""

        picked = []
        for _ in range(4):          # 模拟并发 4
            t = eng._next_pending()
            if t:
                picked.append(t)
                # 和真实派发一样：取到就立刻置为 ENCODING，
                # 否则下一次会被当成"还没派发"重复取到
                t.status = engine.Status.ENCODING

        folders = {os.path.dirname(t.src_path) for t in picked}
        check("前 4 个任务都来自同一条路径", len(folders) == 1,
              f"实际 {folders}")
        check("那一条路径是 A（队列里排第一）", folders == {pa},
              f"实际 {folders}")
        check("A 只有 1 个文件，所以只取了 1 个", len(picked) == 1,
              f"实际 {len(picked)}")

        # 把 A 那个跑完，应该切到 B
        for t in picked:
            t.status = engine.Status.DONE
        t2 = eng._next_pending()
        check("A 跑完后切到 B", t2 is not None and t2.folder == pb,
              f"实际 {getattr(t2, 'folder', None)!r}")
        check("切换后 active_path 变成 B", eng._active_path == pb)

        eng._running = False
        eng._active_path = ""

        print()
        print("=" * 56)
        print(f"结果：通过 {PASS}　失败 {FAIL}")
        print("=" * 56)
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

"""老数据迁移：state.folders → 草稿区。"""

import io
import os
import shutil
import sys
import tempfile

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
    from vidslim import cache, engine, jobstore as J, presets, runtime

    tmp = tempfile.mkdtemp(prefix="mig_")
    try:
        pa = os.path.join(tmp, "老路径A")
        pb = os.path.join(tmp, "老路径B")
        os.makedirs(pa)
        os.makedirs(pb)

        st = presets.RuleStore(os.path.join(tmp, "rules.json"))
        state_path = os.path.join(tmp, "state.json")
        stt = cache.TaskState(state_path)
        # 模拟老版本：state 里存着路径列表
        stt.set_folders([pa, pb])
        stt.save()
        stt2 = cache.TaskState(state_path)
        check("老 state 里有两条路径", len(stt2.folders) == 2, str(stt2.folders))

        js = J.JobStore(os.path.join(tmp, "queue.json"))
        eng = engine.Engine(
            sample_cache=cache.SampleCache(os.path.join(tmp, "c.json")),
            state=stt2,
            rule_store=st,
            runtime_store=runtime.RuntimeStore(os.path.join(tmp, "rt.json")),
            job_store=js)

        print()
        print("=" * 56)
        print("① 迁移")
        print("=" * 56)
        moved = eng.migrate_old_folders()
        check("搬了两条", moved == 2, str(moved))
        check("草稿里有两条", len(js.drafts) == 2, str(len(js.drafts)))
        paths = {d.path for d in js.drafts}
        check("路径对得上", paths == {os.path.abspath(pa), os.path.abspath(pb)},
              str(paths))
        check("队列是空的（没自动扫）", len(js.tasks) == 0)
        check("引擎里登记了这两条",
              sum(1 for j in eng.jobs if j.path in paths) == 2)

        print()
        print("=" * 56)
        print("② 再跑一次不重复")
        print("=" * 56)
        moved2 = eng.migrate_old_folders()
        check("第二次搬 0 条", moved2 == 0, str(moved2))
        check("草稿仍是两条", len(js.drafts) == 2, str(len(js.drafts)))

        print()
        print("=" * 56)
        print("③ 不存在的路径跳过")
        print("=" * 56)
        stt2.set_folders([pa, os.path.join(tmp, "不存在")])
        stt2.save()
        stt3 = cache.TaskState(state_path)
        eng.state = stt3
        eng.job_store = js
        moved3 = eng.migrate_old_folders()
        check("只搬存在的", moved3 == 0, str(moved3))

        print()
        print("=" * 56)
        print("④ 目标已在队列里不重复搬")
        print("=" * 56)
        # 用一个还没进过草稿的新路径，塞进队列，验证迁移不会把它再搬进草稿
        pc = os.path.join(tmp, "已在队列C")
        os.makedirs(pc)
        js.tasks.append(J.QueueTask(id="x", path=os.path.abspath(pc)))
        stt3.set_folders([pc])
        stt3.save()
        eng.state = cache.TaskState(state_path)
        moved4 = eng.migrate_old_folders()
        check("已在队列的不搬进草稿", moved4 == 0, str(moved4))
        check("草稿里没有它",
              not any(d.path == os.path.abspath(pc) for d in js.drafts))

        print()
        print("=" * 56)
        print("⑤ 已完成任务的老路径不再迁移（2026-12-21 用户报）")
        print("=" * 56)
        # 老 version 的 state.folders 里留着一批已经完成（state=done）的路径。
        # 按 has_task_for 判断时 —— 它只认"未完成" —— 会把这些路径再 add_folder
        # 一次，建出一条只有空壳的 job，把报告页的 ghost 行顶掉：
        # 行变成「0 文件 0 成功 0 跳过」且没有生成时间，点进去是空的。
        # 所以这里要按「队列里有该路径的任务（任意状态）」来跳过。
        pd_ = os.path.join(tmp, "已完成D")
        os.makedirs(pd_)
        pd_abs = os.path.abspath(pd_)
        js.tasks.append(J.QueueTask(id="done-1", path=pd_abs, state=J.DONE))
        stt3.set_folders([pd_])
        stt3.save()
        eng.state = cache.TaskState(state_path)
        eng.jobs.clear()
        moved5 = eng.migrate_old_folders()
        check("已完成任务的老路径不搬进草稿", moved5 == 0, str(moved5))
        check("草稿里没有它",
              not any(d.path == pd_abs for d in js.drafts))
        check("引擎里没被建出空 job",
              not any(j.path == pd_abs for j in eng.jobs))

        print()
        print("=" * 56)
        print(f"结果：通过 {PASS}　失败 {FAIL}")
        print("=" * 56)
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

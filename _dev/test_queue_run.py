"""队列驱动执行：指纹复核、任务串联、锁定。"""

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
    from vidslim import cache, engine, jobstore as J, presets, runtime

    tmp = tempfile.mkdtemp(prefix="qd_")
    try:
        st = presets.RuleStore(os.path.join(tmp, "rules.json"))
        rt = runtime.RuntimeStore(os.path.join(tmp, "rt.json"))
        js = J.JobStore(os.path.join(tmp, "queue.json"))
        eng = engine.Engine(
            sample_cache=cache.SampleCache(os.path.join(tmp, "c.json")),
            state=cache.TaskState(os.path.join(tmp, "s.json")),
            rule_store=st, runtime_store=rt, job_store=js)

        pa = os.path.join(tmp, "A")
        pb = os.path.join(tmp, "B")
        os.makedirs(pa)
        os.makedirs(pb)
        fa = os.path.join(pa, "a.mp4")
        fb = os.path.join(pb, "b.mp4")
        io.open(fa, "wb").write(b"x" * 100)
        io.open(fb, "wb").write(b"y" * 200)

        print("=" * 56)
        print("① 指纹复核")
        print("=" * 56)
        fp = eng.read_fingerprint(pa)
        check("指纹记录了文件", list(fp) == ["a.mp4"], str(list(fp)))
        task = js.add_task(pa, "", "默认")
        # 存一份副本：直接存 fp 的话，后面改文件时 fp 不变但对象是同一个，
        # 容易看不出问题（这里刻意 copy）
        import copy as _copy
        task.fingerprint = _copy.deepcopy(fp)
        ok, why = eng.check_task_fingerprint(task)
        check("未改动 → 可以处理", ok and why == "", f"{ok} {why}")

        # 改大小
        io.open(fa, "wb").write(b"x" * 300)
        ok, why = eng.check_task_fingerprint(task)
        check("大小变了 → 拦下", not ok and why == "changed", f"{ok} {why}")

        # 新增文件
        task.fingerprint = _copy.deepcopy(fp)
        io.open(os.path.join(pa, "c.mp4"), "wb").write(b"z")
        ok, why = eng.check_task_fingerprint(task)
        check("新增文件 → 拦下", not ok and why == "changed", f"{ok} {why}")

        # 删掉新增的文件，并把 a.mp4 大小改回去 —— 前面测试把 100 字节改成了 300
        os.remove(os.path.join(pa, "c.mp4"))
        io.open(fa, "wb").write(b"x" * 100)
        # mtime 也回到原值，否则只比大小会漏判
        os.utime(fa, (fp["a.mp4"][1], fp["a.mp4"][1]))
        task.fingerprint = _copy.deepcopy(fp)
        ok, why = eng.check_task_fingerprint(task)
        check("恢复后 → 放行", ok, f"{ok} {why}")

        task.fingerprint = {}
        ok, why = eng.check_task_fingerprint(task)
        check("无指纹（老任务）→ 放行", ok, f"{ok} {why}")

        print()
        print("=" * 56)
        print("② 队列推进")
        print("=" * 56)
        js.tasks = []
        eng.jobs = []
        ja = eng.add_folder(pa, scan=False)
        jb = eng.add_folder(pb, scan=False)
        # 造假任务：各一个文件，直接可跑
        from vidslim.engine import FileTask, Status
        ja.tasks = [FileTask(src_path=fa, folder=pa,
                             out_dir=os.path.join(pa, "vsOutput"))]
        jb.tasks = [FileTask(src_path=fb, folder=pb,
                             out_dir=os.path.join(pb, "vsOutput"))]
        for t in ja.tasks + jb.tasks:
            t.status = Status.PENDING

        ta = js.add_task(pa, "", "默认")
        tb = js.add_task(pb, "", "默认")
        ta.fingerprint = eng.read_fingerprint(pa)
        tb.fingerprint = eng.read_fingerprint(pb)

        eng._batch_paths = {pa}
        eng.mark_task_running(ta)
        check("A 已锁定", ta.state == J.RUNNING)
        check("B 仍待执行", tb.state == J.PENDING)
        check("跑中不能移除 A", not js.remove_task(ta.id))

        # 结算 A，推进到 B
        for t in ja.tasks:
            t.status = Status.DONE
        adv = eng._advance_queue()
        check("推进到下一条", adv is True)
        check("A 变已完成", ta.state == J.DONE, ta.state)
        check("B 变跑中", tb.state == J.RUNNING, tb.state)
        check("A 有实际结果", ta.done_count == 1, str(ta.done_count))
        check("批次只剩 B", eng._batch_paths == {pb}, str(eng._batch_paths))

        # 结算 B，队列空
        for t in jb.tasks:
            t.status = Status.DONE
        adv = eng._advance_queue()
        check("队列跑完返回 False", adv is False)
        check("B 变已完成", tb.state == J.DONE, tb.state)

        print()
        print("=" * 56)
        print("③ 复核失败的跳过")
        print("=" * 56)
        js.tasks = []
        tc = js.add_task(pa, "", "默认")
        tc.fingerprint = {"不存在的.mp4": [1, 1]}
        ok = eng._advance_queue()
        check("没推进（任务被判失效）", ok is False)
        check("C 标失效", tc.state == J.STALE, tc.state)
        check("原因记下了", tc.reason == "changed", tc.reason)
        check("失效的留在队列里", js.get_task(tc.id) is not None)

        print()
        print("=" * 56)
        print(f"结果：通过 {PASS}　失败 {FAIL}")
        print("=" * 56)
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

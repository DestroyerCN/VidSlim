"""草稿 → 扫描 → 队列 的完整链路。"""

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


def wait_for(fn, timeout=25.0, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(step)
    return False


def main():
    from vidslim import (bridge, cache, engine, jobstore as J, presets,
                         runtime)

    tmp = tempfile.mkdtemp(prefix="qflow_")
    try:
        st = presets.RuleStore(os.path.join(tmp, "rules.json"))
        rt = runtime.RuntimeStore(os.path.join(tmp, "rt.json"))
        js = J.JobStore(os.path.join(tmp, "queue.json"))
        eng = engine.Engine(
            sample_cache=cache.SampleCache(os.path.join(tmp, "c.json")),
            state=cache.TaskState(os.path.join(tmp, "s.json")),
            rule_store=st, runtime_store=rt, job_store=js)
        br = bridge.Bridge(eng)

        pa = os.path.join(tmp, "A")
        os.makedirs(pa)
        # 放一个真实的空视频文件（能过 ffprobe 才有后续；这里只要流程）
        io.open(os.path.join(pa, "a.mp4"), "wb").write(b"\0" * 1000)

        print("=" * 56)
        print("① 加路径 = 只进草稿，不扫描")
        print("=" * 56)
        r = br.add_folder(pa)
        check("加成功", r["ok"], str(r))
        check("草稿有这条", len(js.drafts) == 1, str(len(js.drafts)))
        check("队列还是空的", len(js.tasks) == 0)
        job = next(j for j in eng.jobs if j.path == os.path.abspath(pa))
        check("引擎里没有任务（没扫）", len(job.tasks) == 0, str(len(job.tasks)))
        check("重复加被拒", not br.add_folder(pa)["ok"])

        print()
        print("=" * 56)
        print("② 草稿改规则")
        print("=" * 56)
        r2 = st.add_blank()
        r2.name = "小体积"
        st.save()
        check("改规则成功", br.set_draft_rule(pa, r2.id)["ok"])
        check("草稿记住了", js.get_draft(pa).rule_id == r2.id)
        check("仍未扫描", len(job.tasks) == 0)

        print()
        print("=" * 56)
        print("③ 加入队列 → 扫描 → 进队列")
        print("=" * 56)
        r = br.enqueue_draft(pa)
        check("发起成功", r["ok"], str(r))
        check("状态变扫描中", js.get_draft(pa).state == J.DRAFT_SCANNING,
              js.get_draft(pa).state)

        # 等扫描结束（目录里是假文件，扫描会失败，但要能收尾）
        done = wait_for(lambda: js.get_draft(pa) is None or
                        js.get_draft(pa).state != J.DRAFT_SCANNING, 30)
        check("扫描有收尾", done)

        if js.get_draft(pa) is not None:
            check("扫描失败 → 退回未扫", js.get_draft(pa).state == J.DRAFT_IDLE,
                  js.get_draft(pa).state)
            print("     （假文件扫不出内容，退回草稿是预期行为）")
        else:
            t = js.task_of_path(pa)
            check("进了队列", t is not None)
            check("带摘要", t.file_count >= 0)
            check("带指纹", bool(t.fingerprint))

        print()
        print("=" * 56)
        print("④ 直接造一条队列任务验证队列操作")
        print("=" * 56)
        pb = os.path.join(tmp, "B")
        os.makedirs(pb)
        io.open(os.path.join(pb, "b.mp4"), "wb").write(b"\0" * 100)
        eng.add_folder(pb, scan=False)
        tb = js.add_task(pb, "", "默认")
        check("建任务", tb is not None)
        tb.fingerprint = eng.read_fingerprint(pb)

        tb2_path = os.path.join(tmp, "C")
        os.makedirs(tb2_path)
        io.open(os.path.join(tb2_path, "c.mp4"), "wb").write(b"\0" * 50)
        eng.add_folder(tb2_path, scan=False)
        tc = js.add_task(tb2_path, "", "默认")
        tc.fingerprint = eng.read_fingerprint(tb2_path)

        n_before = len(js.tasks)
        check("移除非锁定任务", br.remove_task(tb.id)["ok"], str(n_before))
        check("移除后少一条", len(js.tasks) == n_before - 1)

        tc.state = J.RUNNING
        check("锁定的不能移除", not br.remove_task(tc.id)["ok"])
        tc.state = J.PENDING

        print()
        print("=" * 56)
        print("⑤ 队列数据给前端")
        print("=" * 56)
        q = br.queue()
        check("有 drafts 字段", "drafts" in q)
        check("有 tasks 字段", "tasks" in q)
        check("有 stats", "stats" in q, str(q.get("stats")))
        check("任务带摘要字段",
              all("file_count" in t and "skip_count" in t for t in q["tasks"]))

        print()
        print("=" * 56)
        print(f"结果：通过 {PASS}　失败 {FAIL}")
        print("=" * 56)
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

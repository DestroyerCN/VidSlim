"""任务队列数据层：草稿/队列分离、顺序、锁、持久化。"""

import io
import os
import shutil
import sys
import tempfile

sys.path.insert(0, r".")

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
    from vidslim import jobstore as J

    tmp = tempfile.mkdtemp(prefix="js_")
    try:
        path = os.path.join(tmp, "queue.json")
        store = J.JobStore(path)

        print("=" * 56)
        print("① 草稿")
        print("=" * 56)
        a = store.add_draft(os.path.join(tmp, "A"), "r1")
        check("加草稿成功", a is not None)
        check("重复加被拒", store.add_draft(os.path.join(tmp, "A")) is None)
        check("改草稿规则",
              store.set_draft_rule(a.path, "r2") and store.get_draft(a.path).rule_id == "r2")
        check("草稿状态", store.get_draft(a.path).state == J.DRAFT_IDLE)
        store.set_draft_state(a.path, J.DRAFT_SCANNING)
        check("改草稿状态", store.get_draft(a.path).state == J.DRAFT_SCANNING)

        print()
        print("=" * 56)
        print("② 队列：同一路径只能一条")
        print("=" * 56)
        t1 = store.add_task(a.path, "r2", "小体积")
        check("建任务成功", t1 is not None)
        check("同路径再建被拒", store.add_task(a.path, "r1", "默认") is None)
        check("has_task_for 为真", store.has_task_for(a.path))

        print()
        print("=" * 56)
        print("③ 顺序调整")
        print("=" * 56)
        b = os.path.join(tmp, "B")
        c = os.path.join(tmp, "C")
        t2 = store.add_task(b, "", "默认")
        t3 = store.add_task(c, "", "默认")
        check("顺序是 A,B,C",
              [t.path for t in store.tasks] == [a.path, b, c],
              str([os.path.basename(t.path) for t in store.tasks]))
        check("C 上移", store.move_task(t3.id, -1))
        check("顺序变成 A,C,B",
              [t.path for t in store.tasks] == [a.path, c, b],
              str([os.path.basename(t.path) for t in store.tasks]))
        check("B 下移越界被拒", not store.move_task(t2.id, 1))
        check("A 上移越界被拒", not store.move_task(t1.id, -1))

        print()
        print("=" * 56)
        print("④ 锁：正在跑的不许移动、不许移除")
        print("=" * 56)
        t1.state = J.RUNNING
        check("跑中不能移除", not store.remove_task(t1.id))
        check("跑中不能移动", not store.move_task(t1.id, 1))
        check("别的任务不能越过它",
              not store.move_task(store.tasks[1].id, -1))
        check("非跑中可以移除", store.remove_task(t2.id))
        t1.state = J.PENDING
        check("解锁后可以移除", store.remove_task(t1.id))

        print()
        print("=" * 56)
        print("⑤ 取队首")
        print("=" * 56)
        check("队首是 C", store.next_pending_task().path == c)
        check("没有跑中的", store.running_task() is None)
        store.tasks[0].state = J.DONE
        check("C 完成后队首为空", store.next_pending_task() is None)
        st = store.stats()
        check("统计正确", st == {"pending": 0, "running": 0, "done": 1, "stale": 0},
              str(st))

        print()
        print("=" * 56)
        print("⑥ 持久化")
        print("=" * 56)
        store.add_draft(os.path.join(tmp, "D"), "r1")
        store.add_task(os.path.join(tmp, "E"), "r1", "规则一")
        store.tasks[-1].state = J.RUNNING
        store.save()
        check("文件写出来了", os.path.exists(path))

        again = J.JobStore(path)
        check("草稿恢复", len(again.drafts) == 2, str(len(again.drafts)))
        check("任务恢复", len(again.tasks) == 2, str(len(again.tasks)))
        running = [t for t in again.tasks if t.state == J.RUNNING]
        check("上次跑中的恢复成待执行", not running,
              str([t.state for t in again.tasks]))

        print()
        print("=" * 56)
        print("⑦ 坏文件不影响启动")
        print("=" * 56)
        bad = os.path.join(tmp, "bad.json")
        io.open(bad, "w", encoding="utf-8").write("{不是 json")
        bk = J.JobStore(bad)
        check("坏文件不抛异常", True)
        check("有加载提示", bool(bk.load_notes), str(bk.load_notes))
        check("空队列", not bk.tasks and not bk.drafts)

        print()
        print("=" * 56)
        print(f"结果：通过 {PASS}　失败 {FAIL}")
        print("=" * 56)
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""进度条口径的回归测试（2026-12-13 用户报的两个显示问题）。

问题 1：进度条那行「已压 / 总数」的**分母用了"压缩 + 跳过"**。
        截图里 27 个文件、4 个要压、23 个跳过，进度条却写 0/27。
        应该是 0/4 —— 那 23 个判定为"源已够小"，不该占进度条位置。

问题 2：取消勾选任务后，进度条那个数字**不跟着变**（上面统计条变了）。
        原因是 batch_total 只在 start() 时填，没开始跑时是 0，
        而显示侧退回用了"全部任务数"，那个数不随勾选变化。

两个都靠 snapshot() 的 total / batch_done 字段反映，所以直接测它。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, engine, jobstore  # noqa: E402

DEV = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(DEV, "fixtures")

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def make_engine(tmp):
    """干净引擎：缓存/状态/队列都用自己的临时文件。

    队列必须隔离 —— 否则会读到用户真实的 queue.json，
    勾选状态全是别人的，测试结论不成立。
    """
    return engine.Engine(
        sample_cache=cache.SampleCache(os.path.join(tmp, "c.json")),
        state=cache.TaskState(os.path.join(tmp, "s.json")),
        job_store=jobstore.JobStore(os.path.join(tmp, "q.json")),
    )


def main():
    tmp = tempfile.mkdtemp()
    eng = make_engine(tmp)

    # ---------------------------------------------------------------
    print("[1] 分母只算「要压缩的」，不含跳过的")
    # ---------------------------------------------------------------
    # 每次运行前清掉上次残留的 vsOutput（否则文件会被识别为「已复用」）
    import shutil
    out_dir = os.path.join(FIX, "vsOutput")
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir, ignore_errors=True)
    job = eng.add_folder(FIX, scan=False)
    # 真实流程里：加路径进草稿 → 点「加入压缩任务」→ 扫描 → 建队列任务。
    # 这里直接建队列任务，跳过按钮那一步（扫描由下面手动触发）。
    # 必须真的建 QueueTask：勾选状态存在 QueueTask 上，草稿上没有。
    eng.job_store.add_task(FIX, "default", "默认规则")
    eng.enqueue_scan([job])
    eng.scan_jobs_wait(timeout=180)

    pend = [t for t in job.tasks if t.status == "pending"]
    will = [t for t in pend if t.plan and t.plan.will_encode]
    skipped = [t for t in pend if t.plan and not t.plan.will_encode]
    print("  待处理 %d：要压 %d、跳过 %d" % (len(pend), len(will), len(skipped)))


    snap = eng.snapshot()
    check("待处理里确实有被跳过的（否则这条测不出来）", len(skipped) > 0,
          "skipped=%d" % len(skipped))
    check("total == 要压的数量", snap["total"] == len(will),
          "total=%s 应为 %d" % (snap["total"], len(will)))
    check("total != 待处理总数", snap["total"] != len(pend),
          "total=%s, pend=%d" % (snap["total"], len(pend)))
    check("未开始时 batch_done 为 0", snap["batch_done"] == 0,
          snap["batch_done"])

    # ---------------------------------------------------------------
    print("\n[2] 取消勾选后数字要跟着变")
    # ---------------------------------------------------------------
    before = eng.snapshot()["total"]
    for t in eng.job_store.tasks:
        if os.path.abspath(t.path) == os.path.abspath(job.path):
            t.checked = False
    after = eng.snapshot()["total"]
    check("取消勾选后 total 变小", after < before,
          "before=%s after=%s" % (before, after))
    check("取消勾选后 total 为 0", after == 0, after)

    # 重新勾选要能恢复
    for t in eng.job_store.tasks:
        if os.path.abspath(t.path) == os.path.abspath(job.path):
            t.checked = True
    again = eng.snapshot()["total"]
    check("重新勾选后 total 恢复", again == before,
          "before=%s again=%s" % (before, again))

    # ---------------------------------------------------------------
    print("\n[3] 队列里没有的路径不能被当成「未勾选」排除")
    # ---------------------------------------------------------------
    eng2 = make_engine(os.path.join(tmp, "b"))
    job2 = eng2.add_folder(FIX, scan=False)
    eng2.enqueue_scan([job2])           # 故意不 add_draft
    eng2.scan_jobs_wait(timeout=180)
    s2 = eng2.snapshot()
    will2 = [t for t in job2.tasks
             if t.status == "pending" and t.plan and t.plan.will_encode]
    check("不入队的路径也照常统计", s2["total"] == len(will2),
          "total=%s 应为 %d" % (s2["total"], len(will2)))

    # ---------------------------------------------------------------
    print("\n[4] 重启后（engine.jobs 为空）也要显示对的数")
    # ---------------------------------------------------------------
    # 这是 2026-12-13 用户第二次报的场景：关掉软件再打开，路径只在
    # queue.json 里，engine.jobs 是空的。只数 job.tasks 会得 0，
    # 界面就成了「0 / 0」而上面统计条还写着「可压缩 4」。
    tmp3 = os.path.join(tmp, "c")
    os.makedirs(tmp3, exist_ok=True)
    qpath = os.path.join(tmp3, "q.json")
    eng3 = make_engine(tmp3)
    qt = eng3.job_store.add_task(FIX, "default", "默认规则")
    qt.file_count = 27
    qt.skip_count = 23
    qt.checked = True
    # 关键：不扫描，engine.jobs 保持为空，模拟重启
    check("前置：engine.jobs 是空的", len(eng3.jobs_snapshot()) == 0,
          len(eng3.jobs_snapshot()))
    check("重启后按队列摘要算（file-skip）", eng3.snapshot()["total"] == 4,
          "total=%s 应为 4" % eng3.snapshot()["total"])

    qt.checked = False
    check("重启后取消勾选归零", eng3.snapshot()["total"] == 0,
          eng3.snapshot()["total"])
    qt.checked = True
    check("重启后重新勾选恢复", eng3.snapshot()["total"] == 4,
          eng3.snapshot()["total"])

    # 会话内已扫过的不该被重复数一遍（job.tasks 和 queue 各数一次）
    eng4 = make_engine(os.path.join(tmp, "d"))
    job4 = eng4.add_folder(FIX, scan=False)
    eng4.job_store.add_task(FIX, "default", "默认规则")
    eng4.enqueue_scan([job4])
    eng4.scan_jobs_wait(timeout=180)
    will4 = [t for t in job4.tasks
             if t.status == "pending" and t.plan and t.plan.will_encode]
    check("扫过的路径不重复计数", eng4.snapshot()["total"] == len(will4),
          "total=%s 应为 %d" % (eng4.snapshot()["total"], len(will4)))

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

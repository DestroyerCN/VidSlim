# -*- coding: utf-8 -*-
"""引擎状态机的回归测试（2026-12-13 code review S-2 / S-3）。

这两条是 review 找出来的真缺陷，都满足「不报错、但行为错了」的特征，
所以必须用能真正观察到状态变化的断言钉住，不能靠 print。

覆盖：
  S-3  start() 走 hold 分支时不能留下 _running=True 的中间态
       （否则 is_running 假真、wait() 永不返回、CLI 死循环）
  S-2  压缩中触发扫描，不能把压缩的取消标志清掉
       （否则用户点「取消」无法终止 ffmpeg）

两个用例都**不跑真实编码**：只把引擎摆到目标状态，观察标志位。
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, config, engine, jobstore  # noqa: E402

DEV = os.path.dirname(os.path.abspath(__file__))
TMP_CACHE = os.path.join(DEV, "_st_cache.json")
TMP_STATE = os.path.join(DEV, "_st_state.json")
TMP_RULES = os.path.join(DEV, "_st_rules.json")
TMP_QUEUE = os.path.join(DEV, "_st_queue.json")

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def make_engine():
    """干净引擎。场景目录用 fixtures，但本测试不真的编码。

    规则库**和队列都用临时文件**：不传的话会读用户目录的 rules.json
    和 queue.json —— 用户把质量改成 low 时 fixtures 全被判"已达标跳过"，
    或者队列里有待办任务时 `next_pending_task()` 会取到它而不是 fixtures
    （2026-12-23 踩过：batch 变成了 用户那条待办，pending 为 0 → start 返回 False）。
    """
    from vidslim import presets
    return engine.Engine(
        sample_cache=cache.SampleCache(TMP_CACHE),
        state=cache.TaskState(TMP_STATE),
        rule_store=presets.RuleStore(TMP_RULES),
        job_store=jobstore.JobStore(TMP_QUEUE),
    )


def clean():
    for p in (TMP_CACHE, TMP_STATE, TMP_RULES, TMP_QUEUE):
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


def main():
    clean()

    # ---------------------------------------------------------------
    print("[1] S-3：hold 分支不能泄漏 _running")
    # ---------------------------------------------------------------
    # 要真正走到 hold 分支，必须有可压的任务：先扫描 fixtures，
    # 再置暂停位、调 start()。扫描本身不编码，几秒内完成。
    FIX = os.path.join(DEV, "fixtures")
    eng = make_engine()
    job = eng.add_folder(FIX, scan=False)
    if job is None:
        check("前置：能加载 fixtures", False, FIX)
    else:
        eng.enqueue_scan([job])
        eng.scan_jobs_wait(timeout=120)
        pending = [t for t in job.tasks if t.status == "pending"]
        check("前置：扫描出待压文件", len(pending) > 0, len(pending))

        # 摆成「上次是暂停退出」：pause 位已置，然后 start()
        eng.pause()
        check("前置：处于暂停态", eng.is_paused)
        check("前置：未运行", not eng.is_running)

        started = eng.start()
        check("start() 进入了 hold 分支", bool(started) and eng.is_paused,
              "started=%s paused=%s" % (started, eng.is_paused))

        # 核心断言
        check("hold 后 is_running 为假", not eng.is_running,
              "is_running=%s（应为 False，否则再点开始会被 already_running 拒）"
              % eng.is_running)
        t0 = time.monotonic()
        eng.wait(timeout=1.0)
        dt = time.monotonic() - t0
        check("hold 后 wait() 不会无限等", dt < 1.5, "%.2fs" % dt)
        check("hold 后没有残留派发线程",
              not any(t.name == "vidslim-dispatch" and t.is_alive()
                      for t in threading.enumerate()),
              [t.name for t in threading.enumerate()])
        # 收尾：撤掉暂停，别把状态留给后面的用例
        eng.cancel()
        eng.resolve_pause()

    # ---------------------------------------------------------------
    print("\n[2] S-2：压缩中扫描不能清掉压缩的取消标志")
    # ---------------------------------------------------------------
    eng2 = make_engine()
    # 模拟「压缩进行中」：置运行标志 + 置取消标志
    eng2._running = True
    eng2.cancel()
    check("前置：取消标志已置", eng2.is_cancelled)
    check("前置：处于运行中", eng2.is_running)

    # 扫描一个不存在的路径：会失败，但**进入 scan_job 就会清标志**，
    # 这正是要测的副作用（不论扫描成功与否）
    from vidslim.engine import FolderJob
    job = FolderJob(path=os.path.join(DEV, "_no_such_dir_for_test"))
    try:
        eng2.scan_job(job)
    except Exception:
        pass

    check("扫描后取消标志仍在", eng2.is_cancelled,
          "取消标志被 scan_job 清掉了 —— 压缩中的取消会失效")

    # ---------------------------------------------------------------
    print("\n[3] 未运行时，扫描仍应复位取消标志（别改坏原行为）")
    # ---------------------------------------------------------------
    eng3 = make_engine()
    eng3.cancel()          # 但没在运行
    eng3._running = False
    check("前置：取消标志已置且未运行", eng3.is_cancelled and not eng3.is_running)
    job3 = FolderJob(path=os.path.join(DEV, "_no_such_dir_for_test2"))
    try:
        eng3.scan_job(job3)
    except Exception:
        pass
    check("空闲时扫描复位了取消标志", not eng3.is_cancelled,
          "2026-11-27 的老 bug 会复发：暂停后再加路径，整批标失败")

    clean()
    print("\n" + "=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

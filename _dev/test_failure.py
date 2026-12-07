# -*- coding: utf-8 -*-
"""
失败处理四件事的回归测试。

  1. 压不动 → 跳过（不算失败）+ 记进缓存，下次连编码都省了
  2. 失败分五类，详情（ffmpeg 原文）落 logs\\失败详情\\
  3. 编码/写入类失败自动重试 1 次，仍失败就定格
  4. 失败记录跨重启保留 —— 报告里的失败数不该因为重开软件而变成 0

每条都有明确的旧行为作对照，改坏了要能立刻看出来。

用法：python _dev/test_failure.py
"""

import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vidslim import cache as cache_mod          # noqa: E402
from vidslim import config, encoder, failure, report  # noqa: E402
from vidslim.engine import (Engine, FileTask, FolderJob, Status,  # noqa: E402
                            _looks_incompressible, _only_size_issue,
                            _stage_from_error, _worth_keeping)
from vidslim.probe import MediaInfo, VideoStream  # noqa: E402
from vidslim.verify import VerifyIssue, VerifyResult  # noqa: E402

FAILS = []
COUNT = [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    print(("  [OK]   " if ok else "  [FAIL] ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def mk_engine(tmp):
    """一个用临时文件的引擎，不碰用户真实的 cache.json / state.json。"""
    return Engine(
        sample_cache=cache_mod.SampleCache(os.path.join(tmp, "cache.json")),
        state=cache_mod.TaskState(os.path.join(tmp, "state.json")),
    )


def mk_info(path, size=1_000_000, duration=600.0):
    return MediaInfo(
        path=path, size=size, duration=duration,
        format_name="mov,mp4,m4a,3gp,3g2,mj2",
        video=VideoStream(index=0, codec="h264", width=1920, height=1080,
                          fps=29.97),
    )


def main():
    tmp = tempfile.mkdtemp(prefix="vidslim_fail_")
    # 失败详情改到临时目录：本测试**故意**造坏源，不重定向的话
    # 会往用户真实的 logs\failures 里写一堆假失败（踩过，攒了 90 条）。
    from vidslim import logger
    logger.FAILURE_DIR = os.path.join(tmp, "failures")
    try:
        run_all(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 60)
    if FAILS:
        print(f"失败 {len(FAILS)} / {COUNT[0]} 项：")
        for name in FAILS:
            print("   × " + name)
        sys.exit(1)
    print(f"全部通过：{COUNT[0]} / {COUNT[0]} 项")


def run_all(tmp):
    # ==================================================================
    print("\n[A] 体积判断：什么算压得动")
    check("省 30% 值得换", _worth_keeping(1000, 700) is True)
    check("省 3% 不值得换（低于 5% 门槛）", _worth_keeping(1000, 970) is False)
    check("压完反而变大 → 不换", _worth_keeping(1000, 1100) is False)
    check("体积取不到时不瞎判（按值得处理）", _worth_keeping(0, 0) is True)

    only_size = VerifyResult()
    only_size.add("体积", "< 100.0 MB", "120.0 MB（未变小）")
    check("只有体积这一条问题 → 认作压不动", _only_size_issue(only_size) is True)

    mixed = VerifyResult()
    mixed.add("体积", "< 100.0 MB", "120.0 MB（未变小）")
    mixed.add("时长", "600.00s", "580.00s（差 20.00s）")
    check("体积 + 时长都有问题 → 不认作压不动", _only_size_issue(mixed) is False)

    warning_only = VerifyResult()
    warning_only.add("字幕", "2 条", "0 条", severe=False)
    check("只有非致命警告 → 不算压不动", _only_size_issue(warning_only) is False)

    # ==================================================================
    print("\n[B] 失败分类：阶段 + 能不能重试")
    check("编码可重试", failure.retryable(failure.ENCODE) is True)
    check("写入可重试", failure.retryable(failure.WRITE) is True)
    check("探测不可重试（确定性）", failure.retryable(failure.PROBE) is False)
    check("校验不可重试（确定性）", failure.retryable(failure.VERIFY) is False)

    text = failure.summarize(failure.ENCODE, "ffmpeg 退出码 1")
    check("摘要带中文阶段名", text.startswith("编码　"), text)

    cause = failure.guess_cause(
        "[hevc_nvenc @ 0x123] OpenEncodeSessionEx failed: out of memory")
    check("认得出显卡编码器忙", "显卡编码器" in cause, cause)
    cause = failure.guess_cause("No space left on device")
    check("认得出磁盘满", "磁盘" in cause, cause)
    check("认不出就不瞎说", failure.guess_cause("some random text") == "")

    summary = failure.summarize(failure.ENCODE, "ffmpeg 退出码 1", 1,
                                "Invalid data found when processing input")
    check("认得出原因时优先说原因", "源文件本身已损坏" in summary, summary)

    # ==================================================================
    print("\n[C] 详情落盘（完整报错有地方看）")
    eng = mk_engine(tmp)
    src = os.path.join(tmp, "某部片子.mp4")
    with open(src, "wb") as fh:
        fh.write(b"fake" * 100)

    log_text = "\n".join(f"line {i}" for i in range(1, 61))     # 60 行
    path = failure.save_detail(src, failure.ENCODE, "ffmpeg 退出码 1",
                               exit_code=1, log_text=log_text, src_size=12345)
    check("详情文件生成了", bool(path) and os.path.isfile(path), path)
    if path:
        body = open(path, encoding="utf-8").read()
        check("里有阶段", "阶段　编码" in body)
        check("里有原因", "ffmpeg 退出码 1" in body)
        check("里有退出码", "退出码　1" in body)
        # 释义本身带 "exit code 1" 前缀，模板再写一次就成了 "1（exit code 1 (…)）"
        # （2026-11-27 在真实日志里看到过这种重复）
        check("退出码没有重复表述",
              "1（exit code" not in body
              and "1 (exit code" not in body
              and "generic ffmpeg failure" in body,
              [l for l in body.splitlines() if "退出码" in l])
        check("中文下用全角括号", "（generic ffmpeg failure" in body,
              [l for l in body.splitlines() if "退出码" in l])
        tail = body.strip().splitlines()[-1]
        check("只留最后 20 行（不是全文 60 行）", tail == "line 60", tail)
        check("第 41 行已被截掉", "line 40" not in body)

    other = os.path.join(tmp, "别的目录", "某部片子.mp4")
    os.makedirs(os.path.dirname(other), exist_ok=True)
    with open(other, "wb") as fh:
        fh.write(b"fake" * 100)
    path2 = failure.save_detail(other, failure.ENCODE, "x")
    check("同名不同目录不会互相覆盖", path2 and path2 != path,
          os.path.basename(path2 or ""))

    # ==================================================================
    print("\n[D] 压不动 = 跳过，且记进缓存")
    eng = mk_engine(tmp)
    folder = os.path.join(tmp, "文件夹")
    os.makedirs(folder, exist_ok=True)
    src2 = os.path.join(folder, "压不动.mp4")
    with open(src2, "wb") as fh:
        fh.write(b"x" * 4096)

    # 缓存里先放一条记录，mark_incompressible 才有地方写
    eng.cache.store(folder, [src2], {
        "压不动.mp4": cache_mod.CachedEntry(name="压不动.mp4", size=4096,
                                            mtime=os.path.getmtime(src2),
                                            media={}, sample={"estimated_size": 3000}),
    })

    task = FileTask(src_path=src2, folder=folder,
                    out_dir=os.path.join(folder, "vsOutput"),
                    info=mk_info(src2, size=4096), src_size=4096)
    task.out_path = os.path.join(task.out_dir, "压不动.mp4")
    task.plan = None

    eng._mark_incompressible(task, 4500)      # 压完比源大
    check("状态是跳过，不是失败", task.status == Status.SKIPPED, task.status)
    check("报告里写明了原因", "源文件已足够紧凑" in task.note and "大" in task.note, task.note)
    check("没有留下失败原因", task.error == "", task.error)
    # 默认「跳过处理」= skip，输出目录不生成文件；另两种策略见 test_skip_action.py
    check("默认「跳过」不在输出目录生成文件", not os.path.isfile(task.out_path))

    hit = eng.cache.lookup(folder, [src2])
    entry = hit.get("压不动.mp4")
    check("缓存记下了 incompressible",
          bool(entry) and entry.sample.get("incompressible") is True,
          str(entry.sample if entry else None))

    # 下次扫到这个文件 → 直接跳过，不再编码
    job = FolderJob(path=folder)
    eng._build_tasks(job, [src2], {src2: mk_info(src2, size=4096)},
                     {src2: {"incompressible": True,
                             "estimated_size": 3000}}, reused={})
    t2 = job.tasks[0]
    check("下次扫描直接判跳过", t2.plan.will_encode is False, str(t2.plan.will_encode))
    check("并说明了原因", "未减小" in (t2.note or ""), t2.note or "")

    # ==================================================================
    print("\n[E] 自动重试：只重试值得重试的")
    config.RETRY_DELAY_SEC = 0.0        # 测试里不要真的等 3 秒
    try:
        # --- 编码失败 → 第二次成功 ---
        eng = mk_engine(tmp)
        folder2 = os.path.join(tmp, "重试")
        os.makedirs(folder2, exist_ok=True)
        src3 = os.path.join(folder2, "a.mp4")
        with open(src3, "wb") as fh:
            fh.write(b"x" * 2048)
        info3 = mk_info(src3, size=2048)

        task = FileTask(src_path=src3, folder=folder2,
                        out_dir=os.path.join(folder2, "vsOutput"),
                        info=info3, src_size=2048)
        from vidslim import rules
        task.plan = rules.build_plan(info3, 0)
        task.out_path = os.path.join(task.out_dir, "a.mp4")

        state = {"n": 0}

        def flaky(t):
            state["n"] += 1
            if state["n"] == 1:
                eng._fail(t, "ffmpeg 退出码 1", stage=failure.ENCODE)
            else:
                t.status = Status.DONE
                t.out_size = 1000

        eng._encode = flaky
        eng._process_one(task)
        check("第一次失败后会自动再试一次", state["n"] == 2, f"跑了 {state['n']} 次")
        check("重试成功就是成功", task.status == Status.DONE, task.status)
        check("记下了重试次数", task.retries == 1, str(task.retries))
        check("成功了就不算终态失败", task.final is False)

        # --- 一直失败 → 定格，不再无休止重试 ---
        state["n"] = 0

        def always_fail(t):
            state["n"] += 1
            eng._fail(t, "ffmpeg 退出码 1", stage=failure.ENCODE)

        eng._encode = always_fail
        task2 = FileTask(src_path=src3, folder=folder2,
                         out_dir=os.path.join(folder2, "vsOutput"),
                         info=info3, src_size=2048)
        task2.plan = rules.build_plan(info3, 0)
        task2.out_path = os.path.join(task2.out_dir, "a.mp4")
        eng._process_one(task2)
        check("重试次数用完就停（不是无限重试）", state["n"] == 2, f"跑了 {state['n']} 次")
        check("状态是失败", task2.status == Status.FAILED, task2.status)
        check("标记为终态失败", task2.final is True)
        check("失败原因里带阶段", (task2.error or "").startswith("编码"), task2.error)

        # --- 探测失败不重试 ---
        state["n"] = 0
        bad_info = mk_info(src3, size=2048)
        bad_info.probe_error = "Invalid data found"
        task3 = FileTask(src_path=src3, folder=folder2,
                         out_dir=os.path.join(folder2, "vsOutput"),
                         info=bad_info, src_size=2048)
        task3.plan = rules.build_plan(bad_info, 0)
        eng._process_one(task3)
        check("探测失败一次就定格（不白跑）", task3.retries == 0 and task3.final)
        check("探测失败带阶段名", (task3.error or "").startswith("探测"), task3.error)
    finally:
        config.RETRY_DELAY_SEC = 3.0

    # ==================================================================
    print("\n[F] 跨重启：失败记录要留得住（报告数字不该变）")
    tmp2 = os.path.join(tmp, "重启")
    os.makedirs(tmp2, exist_ok=True)
    state_path = os.path.join(tmp2, "state.json")
    src4 = os.path.join(tmp2, "b.mp4")
    with open(src4, "wb") as fh:
        fh.write(b"x" * 1024)

    # 第一次运行：编码失败，写进 state
    # 真实运行时失败也会把原文件复制进 vsOutput，这里补上这个产物 ——
    # 否则重启后会被"产物已删"的判据当成陈旧记录清掉（见 2026-11-27 修复）。
    fail_out4 = os.path.join(tmp2, "vsOutput", "b.mp4")
    os.makedirs(os.path.dirname(fail_out4), exist_ok=True)
    shutil.copy2(src4, fail_out4)
    st = cache_mod.TaskState(state_path)
    st.mark_done(src4, action="failed", out_path=fail_out4,
                 src_size=1024, out_size=1024,
                 note="编码　ffmpeg 退出码 1（Invalid data）")
    st.save()

    # 第二次运行：新进程读同一个 state
    st2 = cache_mod.TaskState(state_path)
    eng2 = Engine(sample_cache=cache_mod.SampleCache(os.path.join(tmp2, "c.json")),
                  state=st2)
    job2 = FolderJob(path=tmp2)
    eng2._build_tasks(job2, [src4], {src4: mk_info(src4, size=1024)}, {}, reused={})
    t4 = job2.tasks[0]
    check("重启后仍然是失败（不是回到未处理）", t4.status == Status.FAILED, t4.status)
    check("失败原因带回来了", "编码" in (t4.error or ""), t4.error)
    check("认得出是哪一步失败的", t4.stage == failure.ENCODE, t4.stage)
    check("标记成上次留下来的", t4.from_last_run is True)
    check("是终态（不会自动再压一遍）", t4.final is True)
    check("输出体积也带回来了", t4.out_size == 1024, str(t4.out_size))

    # 报告里失败数不该因为重开而归零
    text = report.build_report([job2], 10.0, title="处理报告")
    check("报告里失败数还是 1", "失败 1" in text, [ln for ln in text.splitlines() if "合计" in ln])
    check("报告里给了处理建议", "怎么办" in text)
    check("报告里带完整报错的位置", "完整报错" in text or t4.detail == "")

    # 很老的记录（没有阶段信息）不能崩
    check("老记录认不出阶段也不出错", _stage_from_error("校验不通过：体积") == "")
    check("新记录认得出阶段", _stage_from_error("编码　ffmpeg 退出码 1") == failure.ENCODE)

    # ---- 旧记录迁移：老版本把"压完没变小"记成了失败 ----
    print("\n[F2] 旧失败记录改成压不动（用户那 7 个红字要能清零）")
    old_note = "校验不通过：体积（期望 < 211.5 MB，实际 225.4 MB（未变小））"
    check("认得出只有体积一条的老失败",
          _looks_incompressible(old_note) is True)
    check("夹着别的问题就不认（那是真失败）",
          _looks_incompressible(old_note + "；时长（期望 600.00s，实际 580.00s）")
          is False)
    check("完全不相干的原因不认", _looks_incompressible("ffmpeg 退出码 1") is False)
    check("空记录不认", _looks_incompressible("") is False)

    tmp3 = os.path.join(tmp, "迁移")
    os.makedirs(tmp3, exist_ok=True)
    src5 = os.path.join(tmp3, "c.mp4")
    with open(src5, "wb") as fh:
        fh.write(b"z" * 2048)

    st3 = cache_mod.TaskState(os.path.join(tmp3, "state.json"))
    # 同上：失败记录要配一份真实存在的产物，不然会被当成陈旧记录清掉
    fail_out5 = os.path.join(tmp3, "vsOutput", "c.mp4")
    os.makedirs(os.path.dirname(fail_out5), exist_ok=True)
    shutil.copy2(src5, fail_out5)
    st3.mark_done(src5, action="failed", out_path=fail_out5,
                  src_size=2048, out_size=3000, note=old_note)
    eng5 = Engine(sample_cache=cache_mod.SampleCache(os.path.join(tmp3, "c.json")),
                  state=st3)
    job5 = FolderJob(path=tmp3)
    eng5._build_tasks(job5, [src5], {src5: mk_info(src5, size=2048)}, {}, reused={})
    t5 = job5.tasks[0]
    check("老失败记录按压不动处理（状态是跳过）",
          t5.status == Status.SKIPPED, t5.status)
    check("不再是红字失败", t5.error == "", t5.error)
    check("报告文案说清了原因", "源文件已足够紧凑" in (t5.note or ""), t5.note or "")
    check("不会因为它算成失败计数", t5.status != Status.FAILED)

    # ==================================================================
    print("\n[G] 手动重试：右键「重试失败的文件」")
    eng3 = mk_engine(tmp)
    folder5 = os.path.join(tmp2, "手动")
    os.makedirs(folder5, exist_ok=True)
    srcs = []
    for i in range(3):
        p = os.path.join(folder5, f"f{i}.mp4")
        with open(p, "wb") as fh:
            fh.write(b"y" * 512)
        srcs.append(p)

    job3 = FolderJob(path=folder5)
    job3.tasks = []
    for p in srcs:
        t = FileTask(src_path=p, folder=folder5,
                     out_dir=os.path.join(folder5, "vsOutput"),
                     info=mk_info(p, size=512), src_size=512)
        t.status = Status.FAILED
        t.final = True
        t.error = "编码　ffmpeg 退出码 1"
        t.stage = failure.ENCODE
        job3.tasks.append(t)
    job3.tasks[2].status = Status.DONE       # 有一个是好的，不该被波及
    eng3.jobs = [job3]

    for t in job3.tasks[:2]:
        eng3.state.mark_done(t.src_path, action="failed",
                             out_path=t.out_path, note=t.error)

    n = eng3.retry_failed()
    check("重试了两个失败项", n == 2, str(n))
    check("失败的回到待处理", all(t.status == Status.PENDING for t in job3.tasks[:2]))
    check("成功的不受影响", job3.tasks[2].status == Status.DONE)
    check("失败标记被清掉", all(not t.final and not t.error for t in job3.tasks[:2]))
    check("state 里的失败记录已清除",
          all(eng3.state.get(t.src_path) is None for t in job3.tasks[:2]))

    # ==================================================================
    print("\n[H] 输出目录里只有视频，不许有报告（2026-09-27 起）")
    import threading
    eng4 = mk_engine(tmp)
    out4 = os.path.join(folder5, "vsOutput")
    os.makedirs(out4, exist_ok=True)
    # 先放一个"已经压好的成品"，模拟处理过一次的输出目录
    with open(os.path.join(out4, "已压好.mp4"), "wb") as fh:
        fh.write(b"\x00" * 64)
    job4 = FolderJob(path=folder5)
    job4.tasks = [
        FileTask(src_path=srcs[0], folder=folder5,
                 out_dir=out4, src_size=1000),
        FileTask(src_path=srcs[1], folder=folder5,
                 out_dir=out4, src_size=1000),
    ]
    job4.tasks[0].status = Status.DONE
    job4.tasks[0].out_size = 400
    job4.tasks[1].status = Status.FAILED
    job4.tasks[1].error = "编码　ffmpeg 退出码 1"
    job4.tasks[1].stage = failure.ENCODE
    eng4.jobs = [job4]

    # 直接跑派发循环走完收尾流程（没有待处理任务，进循环就结束）
    runner = threading.Thread(target=eng4._dispatch_loop, daemon=True)
    runner.start()
    runner.join(timeout=20)
    check("收尾流程跑完了（不是超时）", not runner.is_alive())

    left = sorted(os.listdir(out4))
    check("输出目录里没有多出报告文件", left == ["已压好.mp4"], str(left))
    check("报告落盘的代码确实没了",
          not hasattr(eng4, "_write_reports")
          and not hasattr(report, "save_report")
          and not hasattr(config, "REPORT_FILE_NAME"))
    check("报告功能本身还在（右键「查看处理报告」要用）",
          report.build_report([job4], 10.0).strip() != "")


if __name__ == "__main__":
    main()

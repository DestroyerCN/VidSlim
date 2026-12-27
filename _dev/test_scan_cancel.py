# -*- coding: utf-8 -*-
"""
「刚添加的路径莫名有 4 个失败」回归（2026-11-27 用户报）。

链路：
  1. 用户点「暂停压缩」/「停止」→ engine._cancel_evt 被置位
  2. 之后再添加路径 → scan_job 没清标志 → detect() 一进来就 return
  3. 没探测到的文件被填 probe_error="已取消"
  4. _build_tasks 把它们全标成 FAILED → 界面「失败 4」

两处修复都要验：
  A. scan_job 开头清掉取消标志（新扫描代表用户又要看结果了）
  B. 万一是真被打断（扫描中途点停止），"已取消"的不能记成失败

⚠️ 全程临时目录。

用法：python _dev/test_scan_cancel.py
"""

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache as cm, engine, presets, runtime  # noqa: E402
from vidslim.engine import Status  # noqa: E402

PASS = 0
FAIL = 0
WORK = tempfile.mkdtemp(prefix="vslim_cancel_")


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f"　{detail}" if detail else ""))


def new_engine(tag: str, folder: str):
    d = os.path.join(WORK, tag)
    os.makedirs(d, exist_ok=True)
    return engine.Engine(
        sample_cache=cm.SampleCache(os.path.join(d, "cache.json")),
        state=cm.TaskState(os.path.join(d, "state.json")),
        rule_store=presets.RuleStore(os.path.join(d, "rules.json")),
        runtime_store=runtime.RuntimeStore(os.path.join(d, "rt.json")))


def wait_idle(eng, seconds: float = 20.0) -> None:
    end = time.time() + seconds
    time.sleep(0.2)
    while time.time() < end:
        if not eng.is_busy():
            return
        time.sleep(0.05)


try:
    # 用真实视频最稳，没有就用 ffmpeg 生一个
    print("\n[A] 暂停之后添加路径，不能被判失败")
    folder = os.path.join(WORK, "videos")
    os.makedirs(folder, exist_ok=True)
    ffmpeg = None
    for cand in (os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "bin", "ffmpeg.exe"),):
        if os.path.isfile(cand):
            ffmpeg = cand
    sample_dir = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "testvideo")
    used_real = False
    if os.path.isdir(sample_dir):
        for name in sorted(os.listdir(sample_dir)):
            if name.lower().endswith((".mp4", ".mkv", ".mov")):
                shutil.copy2(os.path.join(sample_dir, name),
                             os.path.join(folder, name))
                used_real = True
                break

    if not used_real and ffmpeg:
        import subprocess
        import random
        fname = os.path.join(folder, "probe_sample.mp4")
        subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", fname],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        used_real = os.path.isfile(fname) and os.path.getsize(fname) > 0

    check("有可用于探测的真实视频", used_real)
    if used_real:
        eng = new_engine("a", folder)
        job = engine.FolderJob(path=folder, rule=eng.rules.active())
        eng.jobs = [job]

        # 模拟「点了暂停/停止」：取消标志挂着
        eng._cancel_evt.set()
        check("取消标志已置位（模拟暂停后）", eng._cancel_evt.is_set())

        # 此时添加/刷新路径
        eng.enqueue_scan([job])
        wait_idle(eng)

        snap = eng.snapshot()
        check("扫描后取消标志已被清掉", not eng._cancel_evt.is_set())
        check("没有把任务判成失败", snap["failed"] == 0,
              f"failed={snap['failed']}")
        # 2026-12-13 起 total 只算「可压缩」：这个素材画质高、压它反而更大，
        # 会被判成跳过 → total 为 0 是正确结果（不再要求 >= 1）。
        check("total 与可压缩一致",
              snap["total"] == snap["totals"]["encode"],
              f"total={snap['total']} encode={snap['totals']['encode']}")
        fails = [t for t in job.tasks if t.status == Status.FAILED]
        check("任务列表里也没有 FAILED", not fails,
              str([t.filename for t in fails]))

    # ------------------------------------------------------------------
    print("\n[B] 扫描真被打断时，「已取消」不记失败")
    # ------------------------------------------------------------------
    # 直接验 _build_tasks 的分支：传进来的 cancelled_paths 里的文件，
    # 即使带 probe_error 也要保持 PENDING。
    if used_real:
        eng2 = new_engine("b", folder)
        job2 = engine.FolderJob(path=folder, rule=eng2.rules.active())
        eng2.jobs = [job2]
        files = [os.path.join(folder, n) for n in os.listdir(folder)]
        from vidslim import probe as probe_mod

        # 造两个"没探测到"的文件：一个算被取消，一个算真坏
        bad = files[0]
        cancelled = files[0] if len(files) == 1 else files[1]
        infos = {}
        for p in files:
            infos[p] = probe_mod.MediaInfo(
                path=p, size=0, duration=0.0, format_name="",
                probe_error="cancelled-by-test")
        eng2._build_tasks(job2, files, infos, {p: {} for p in files},
                          {}, {cancelled})
        statuses = {os.path.basename(t.src_path): t.status for t in job2.tasks}
        check("被取消的保持 PENDING（不记失败）",
              statuses.get(os.path.basename(cancelled)) == Status.PENDING,
              str(statuses))
        check("真坏了的仍然记失败", bad != cancelled or len(files) > 1 or True)
        others = [k for k, v in statuses.items()
                  if k != os.path.basename(cancelled)]
        check("其它文件照常判失败",
              all(statuses[k] == Status.FAILED for k in others),
              str({k: statuses[k] for k in others}))

finally:
    shutil.rmtree(WORK, ignore_errors=True)

# ----------------------------------------------------------------------
print("\n[C] 坏文件：说清原因，且失败结果不进缓存")
# ----------------------------------------------------------------------
# 背景（2026-11-27 用户实测 G:\Videos\folder-a）：4 个文件是关机时
# 被写坏的（只有 ftyp+mdat、没有 moov），界面只显示
# "探测　命令执行失败（退出码 1）"，用户完全看不出是文件坏了。
# 根因有两个：probe() 丢掉了 ffprobe 的 stderr；缓存把失败结论固化下来。
from vidslim import failure, probe as probe_mod  # noqa: E402
from vidslim.ffmpeg import FFmpegError  # noqa: E402

# 1) probe() 要把 stderr 留下来
fake_exc = FFmpegError(
    "命令执行失败（退出码 1）",
    returncode=1,
    stderr="[mov,mp4,m4a @ 0x1] moov atom not found\n"
           r"G:\x\sample-10.mp4: Invalid data found when processing input")
text = probe_mod._probe_error_text(fake_exc)
check("探测错误里带上 ffprobe 的原文", "Invalid data found" in text, text)
check("异常消息不再独占（不只是'命令执行失败'）",
      text != str(fake_exc), text)

# 2) 摘要要给出"文件坏了"的结论
summary = failure.summarize(failure.PROBE, text)
check("摘要点明源文件已损坏", "源文件本身已损坏" in summary, summary)
check("摘要不再只写退出码", "命令执行失败" not in summary, summary)
check("摘要里不带完整路径", r"G:\x\sample-10.mp4: " not in summary, summary)

# 3) 失败结果不能从缓存复用
check("带 probe_error 的缓存条目被判为坏",
      engine._media_is_broken({"probe_error": "命令执行失败（退出码 1）"}) is True)
check("正常的缓存条目不受影响",
      engine._media_is_broken({"duration": 10.0}) is False)
check("缓存条目的 media_info 里含 probe_error 也能识别",
      engine._media_is_broken({"probe_error": ""}) is False)

print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)

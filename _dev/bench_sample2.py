# -*- coding: utf-8 -*-
"""补测：4K 源的采样耗时 + 解码占比。"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vidslim import config, encoder, probe, rules  # noqa: E402

# 临时产物写进 _dev\_bench\，别污染程序根目录
BENCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_bench")
os.makedirs(BENCH, exist_ok=True)

FFMPEG = config.FFMPEG


def measure(target, label):
    info = probe.probe(target)
    plan = rules.build_plan(info, estimated_size=0)
    print(f"\n=== {label} ===")
    print(f"  {info.video.width}x{info.video.height} @ {info.video.fps:.2f}fps "
          f"{info.video.codec}  {info.duration/60:.0f} 分钟")
    print(f"  → {plan.resolution.width}x{plan.resolution.height} "
          f"@ {plan.fps.fps or info.video.fps:.2f}fps")

    out = os.path.join(BENCH, "_bench_tmp2.mp4")

    # 3 段采样
    t0 = time.perf_counter()
    for frac in config.SAMPLE_POSITIONS:
        cmd = encoder.build_command(
            info, plan, out, sample=(info.duration * frac, config.SAMPLE_DURATION))
        encoder.run_encode(cmd, total_duration=config.SAMPLE_DURATION)
    d3 = time.perf_counter() - t0

    # 纯解码：不编码，只解封装 60 秒
    t0 = time.perf_counter()
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                    "-t", "60", "-i", target, "-map", "0:v:0", "-c", "copy", out],
                   capture_output=True)
    d_copy = time.perf_counter() - t0

    # 解码+丢弃（真正走解码器）
    t0 = time.perf_counter()
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                    "-t", "60", "-i", target, "-map", "0:v:0",
                    "-f", "null", "-"],
                   capture_output=True)
    d_decode = time.perf_counter() - t0

    print(f"  3 段 × 20 秒采样总耗时   {d3:6.2f}s")
    print(f"  仅解封装 60 秒（不解码） {d_copy:6.2f}s  → {60/d_copy:.0f}x 实时")
    print(f"  完整解码 60 秒（丢弃）   {d_decode:6.2f}s  → {60/d_decode:.0f}x 实时")
    print(f"  ⇒ 解码占采样耗时约 {d_decode/d3*100:.0f}%")
    try:
        if os.path.exists(out):
            os.remove(out)
    except OSError:
        pass
    return d3


a = measure(r"./testvideo\sample-01.mp4", "1080p HEVC 源")
b = measure(r"./testvideo\sample-02.mp4", "4K H.264 源")
print(f"\n4K 源采样是 1080p 源的 {b/a:.2f} 倍耗时")

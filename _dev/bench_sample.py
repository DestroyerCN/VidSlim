# -*- coding: utf-8 -*-
"""拆解采样耗时：进程开销 / seek 开销 / 真编码 各占多少。"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vidslim import config, encoder, probe, rules  # noqa: E402

TARGET = sys.argv[1] if len(sys.argv) > 1 else \
    r"./testvideo\sample-01.mp4"

FFMPEG = config.FFMPEG
# 基准测试的临时产物一律写进 _dev\_bench\，**别写进程序根目录** ——
# 以前这里用 config.APP_DIR，跑一次就在 . 根目录留一个 mp4。
BENCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_bench")
os.makedirs(BENCH, exist_ok=True)
print(f"目标：{os.path.basename(TARGET)}")
info = probe.probe(TARGET)
plan = rules.build_plan(info, estimated_size=0)
print(f"  {info.video.width}x{info.video.height} @ {info.video.fps:.3f}fps  "
      f"时长 {info.duration/60:.1f} 分钟  编码 {info.video.codec}")
out_fps = plan.fps.fps or info.video.fps
print(f"  目标输出：{plan.resolution.width}x{plan.resolution.height} "
      f"@ {out_fps:.3f}fps")
print()


def timed(label, start, duration):
    out = os.path.join(BENCH, "_bench_tmp.mp4")
    if os.path.exists(out):
        os.remove(out)
    cmd = encoder.build_command(info, plan, out, sample=(start, duration))
    t0 = time.perf_counter()
    res = encoder.run_encode(cmd, total_duration=duration)
    dt = time.perf_counter() - t0
    speed = duration / dt if dt > 0 else 0
    mb = res.size / 1024 ** 2 if res.size else 0
    mbs = round(mb / dt, 2) if dt > 0 else 0
    print(f"  {label:<26} 耗时 {dt:6.2f}s   "
          f"等效速度 {speed:5.2f}x 实时   产出 {mb:5.1f} MB ({mbs} MB/s)")
    if os.path.exists(out):
        os.remove(out)
    return dt


print("【1】现在的做法：3 段 × 20 秒（起点 15% / 50% / 85%）")
total3 = 0.0
for frac in config.SAMPLE_POSITIONS:
    start = info.duration * frac
    total3 += timed(f"第 {frac*100:.0f}% 处 20 秒", start, config.SAMPLE_DURATION)
print(f"  {'合计':<26} {total3:6.2f}s")
print()

print("【2】对照：起点 0 处的 20 秒（无 seek）")
d0 = timed("0% 处 20 秒", 0.0, config.SAMPLE_DURATION)
print()

print("【3】对照：连续 60 秒不分段（同样素材量，只启 1 次进程）")
d60 = timed("0% 起 60 秒连续", 0.0, 60.0)
print()

print("【4】纯进程开销：只编 0.5 秒")
d_min = timed("0% 起 0.5 秒", 0.0, 0.5)
print()

print("【5】纯解码开销：-c:v copy 不编码，跑 60 秒")
out = os.path.join(BENCH, "_bench_tmp.mp4")
t0 = time.perf_counter()
subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-t", "60", "-i", TARGET, "-map", "0:v:0", "-c", "copy", out],
               capture_output=True)
dt_copy = time.perf_counter() - t0
print(f"  {'仅解封装 60 秒':<26} 耗时 {dt_copy:6.2f}s   "
      f"等效速度 {60/dt_copy:5.2f}x 实时")
if os.path.exists(out):
    os.remove(out)
print()

print("=" * 64)
fixed = d_min
print(f"每次 ffmpeg 固定开销（进程启动+初始化）  ≈ {fixed:.2f}s"
      f"   × 3 段 = {fixed*3:.2f}s")
print(f"3 段合计 {total3:.2f}s，其中固定开销占 {fixed*3/total3*100:.0f}%")
print(f"若改成 1 段 60 秒：预计 {d60:.2f}s，比 3 段快 "
      f"{(total3-d60)/total3*100:.0f}%")

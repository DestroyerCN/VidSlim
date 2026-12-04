# -*- coding: utf-8 -*-
"""
性能基准：找出采样/处理到底慢在哪。

测三件事：
  1. 单个 ffprobe 探测耗时（串行 vs 并发）
  2. 加 -hwaccel cuda 硬件解码的提速比
  3. 采样并发路数对吞吐的影响
"""
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vidslim import config, encoder, probe, rules, sampler  # noqa: E402

# 临时产物写进 _dev\_bench\。以前这里是相对路径 "out.mp4"，
# 谁在 . 下跑一次，根目录就多一个 9MB 的 mp4。
BENCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_bench")
os.makedirs(BENCH, exist_ok=True)

SRC_DIR = r"./testvideo"
FILES = [
    os.path.join(SRC_DIR, "sample-01.mp4"),   # HEVC 1080p
    os.path.join(SRC_DIR, "sample-03.mp4"),   # HEVC 1080p
    os.path.join(SRC_DIR, "sample-04.mp4"),   # HEVC 1080p
    os.path.join(SRC_DIR, "sample-05.mp4"),   # HEVC 1080p
]


def bench_probe():
    print("=" * 60)
    print("1) ffprobe 探测耗时")
    print("=" * 60)
    for path in FILES[:2]:
        t0 = time.monotonic()
        probe.probe(path)
        print(f"  单次 {os.path.basename(path)[:26]:<28} "
              f"{time.monotonic() - t0:.3f} s")

    # 模拟 40 个文件串行
    many = FILES * 10
    t0 = time.monotonic()
    for p in many:
        probe.probe(p)
    serial = time.monotonic() - t0
    print(f"  串行 40 次：{serial:.2f} s")

    for workers in (4, 8):
        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(probe.probe, many))
        par = time.monotonic() - t0
        print(f"  并发 {workers} 路 40 次：{par:.2f} s"
              f"（快 {serial / par:.1f}×）")


def _run_cmd(args, label):
    t0 = time.monotonic()
    res = encoder.run_encode(encoder.EncodeCommand(args=args, output=""),
                             total_duration=20.0)
    dt = time.monotonic() - t0
    ok = res.ok and res.frames > 0
    print(f"  {label:<34} {dt:6.2f} s  速度 {res.speed:6.2f}x  "
          f"{'OK' if ok else '失败: ' + (res.error or '')[:40]}")
    return dt, res.speed, ok


def bench_hwaccel():
    print()
    print("=" * 60)
    print("2) 硬件解码（-hwaccel cuda）提速比")
    print("=" * 60)

    for path in (FILES[0], FILES[1]):
        info = probe.probe(path)
        plan = rules.build_plan(info)
        print(f"\n  {os.path.basename(path)}")
        print(f"    滤镜链: {encoder._video_filter(info, plan) or '(空)'}")

        base = encoder.build_command(info, plan, os.path.join(BENCH, "out.mp4"),
                                     sample=(600.0, 20.0))
        # 插入 hwaccel（必须在 -i 之前）
        args = list(base.args)
        idx = args.index("-t") if "-t" in args else args.index("-i")
        hw = args[:idx] + ["-hwaccel", "cuda"] + args[idx:]

        _run_cmd(base.args, "  当前（CPU 解码）")
        _run_cmd(hw, "  加 -hwaccel cuda")


def bench_sample_workers():
    print()
    print("=" * 60)
    print("3) 采样并发路数对吞吐的影响")
    print("=" * 60)

    infos = [probe.probe(p) for p in FILES]

    def one(i):
        info = infos[i % len(infos)]
        plan = rules.build_plan(info)
        cmd = encoder.build_command(info, plan, os.path.join(BENCH, "out.mp4"),
                                    sample=(600.0 + i * 30, 20.0))
        return encoder.run_encode(cmd, total_duration=20.0)

    for workers in (2, 4, 6):
        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(one, range(8)))
        dt = time.monotonic() - t0
        speeds = [r.speed for r in results if r.speed > 0]
        ok = sum(1 for r in results if r.ok and r.frames > 0)
        print(f"  {workers} 路 × 8 段(20s)：总 {dt:6.2f} s　"
              f"完成 {ok}/8　"
              f"单路均速 {sum(speeds)/len(speeds) if speeds else 0:6.2f}x　"
              f"吞吐 {sum(speeds) if speeds else 0:6.2f}x")


if __name__ == "__main__":
    bench_probe()
    bench_hwaccel()
    bench_sample_workers()

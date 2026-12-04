# -*- coding: utf-8 -*-
"""验证 VMAF 画质评分能跑通（拿真实素材，含缩放与降帧）。"""

import os
import sys

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import encoder, probe, rules, verify  # noqa: E402

OUT = r"./_dev\_out"
os.makedirs(OUT, exist_ok=True)

# (文件, 采样起点, 时长) —— 覆盖「缩放」和「降帧」两种情形
CASES = [
    ("test (5).mp4", 300.0, 20.0),   # 4K → 1080p（缩放）
    ("test (7).mp4", 60.0, 20.0),    # 60fps → 30fps（降帧）
    ("test (1).mp4", 300.0, 20.0),   # 1080p 原样（纯编码损失）
]


def main():
    for name, start, dur in CASES:
        src = os.path.join(r"./testVideo", name)
        info = probe.probe(src)
        plan = rules.build_plan(info, estimated_size=0)

        out = os.path.join(OUT, os.path.splitext(name)[0] + ".vmaf.mp4")
        cmd = encoder.build_command(info, plan, out, sample=(start, dur))
        res = encoder.run_encode(cmd, total_duration=dur)
        if not res.ok:
            print(f"{name}: 编码失败 {res.error}")
            continue

        target_fps = plan.fps.fps if plan.fps.changed else info.video.fps
        print(f"{name}: 编码完成 {res.size / 1024 / 1024:.2f} MB，"
              f"正在算 VMAF（{plan.resolution.width}x{plan.resolution.height} "
              f"@ {target_fps:.3f}fps）...", flush=True)

        score = verify.compute_vmaf(
            out, src,
            width=plan.resolution.width,
            height=plan.resolution.height,
            fps=target_fps,
            ref_start=start,
            duration=dur,
            dist_start=0.0,   # 采样产物时间轴从 0 开始
        )
        if score is None:
            print("  ✗ VMAF 计算失败")
        else:
            mark = "✓ 达标" if score >= 93 else "✗ 未达标"
            print(f"  VMAF = {score:.2f}  {mark}  (目标 ≥93)")


if __name__ == "__main__":
    main()

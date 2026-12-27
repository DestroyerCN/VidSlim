# -*- coding: utf-8 -*-
"""验证编码命令构造与执行（采样模式跑 20 秒小段）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import config, encoder, probe, rules  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tutil import Result  # noqa: E402

OUT = r"./_dev\_out"
os.makedirs(OUT, exist_ok=True)

CASES = [
    ("test (5).mp4", 60.0),    # 4K → 1080，缩放
    ("test (7).mp4", 30.0),    # 竖屏 720x1080 60fps → 降帧
    ("test (10).mkv", 60.0),   # MKV + 字幕
    ("test (9).wmv", 30.0),    # WMV/VC1 老格式
]


R = None


def main():
    global R
    R = Result("test_encode")
    for name, start in CASES:
        path = os.path.join(r"./testVideo", name)
        if not os.path.isfile(path):
            print(f"跳过（不存在）：{name}")
            continue

        info = probe.probe(path)
        plan = rules.build_plan(info, estimated_size=0)
        out = os.path.join(OUT, os.path.splitext(name)[0] + ".sample.mp4")

        cmd = encoder.build_command(info, plan, out, sample=(start, 20.0))

        print("=" * 78)
        print(f"{name}")
        print(f"  决策：分辨率 {plan.resolution.desc} | 帧率 {plan.fps.desc} | "
              f"音频 {'复制' if plan.copy_audio else 'AAC ' + plan.audio_bitrate}")
        print(f"  滤镜：{cmd.filter_chain or '(无)'}")
        print(f"  备注：{'；'.join(cmd.notes) or '(无)'}")

        pct_shown = [0]

        def on_progress(frac, st):
            pct = int(frac * 100)
            if pct >= pct_shown[0] + 25:
                pct_shown[0] = pct
                print(f"    ...{pct}%  {st['speed']:.1f}x")

        res = encoder.run_encode(cmd, total_duration=20.0, progress_cb=on_progress)

        if res.ok:
            print(f"  ✓ 成功  {res.size / 1024 / 1024:.2f} MB  "
                  f"{res.elapsed:.1f}s  {res.frames} 帧  {res.speed:.1f}x")
            # 复核输出
            oi = probe.probe(out)
            if oi.ok:
                v = oi.video
                print(f"    输出：{v.codec} {v.width}x{v.height} "
                      f"{v.fps:.3f}fps 音频 {len(oi.audios)}条 "
                      f"时长 {oi.duration:.2f}s")
                print(f"    {"      "}目标应为 {plan.resolution.width}x{plan.resolution.height}"
                      if plan.resolution.changed else "    （分辨率未变）")
            else:
                print(f"    !! 输出探测失败：{oi.probe_error}")
        else:
            R.ok(f"{name} 编码成功", False, res.error)
            if res.log:
                print("    ffmpeg 输出：")
                for ln in res.log.strip().splitlines()[-8:]:
                    print(f"      {ln}")

    return R.finish()


if __name__ == "__main__":
    sys.exit(main())

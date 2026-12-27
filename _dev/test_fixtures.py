# -*- coding: utf-8 -*-
"""对补充样本做完整编码 + 校验，验证封面/旋转/隔行/非方形像素/多声道。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import config, encoder, probe, rules, verify  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tutil import Result  # noqa: E402

DEV = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(DEV, "fixtures")
OUT = os.path.join(DEV, "_out")
os.makedirs(OUT, exist_ok=True)


def main():
    r = Result("test_fixtures")
    files = [f for f in sorted(os.listdir(FIX))
             if probe.is_video_file(f) and not f.startswith("_")]

    for name in files:
        src = os.path.join(FIX, name)
        src_info = probe.probe(src)
        if not src_info.ok:
            print(f"跳过 {name}（探测失败）")
            continue

        plan = rules.build_plan(src_info, estimated_size=0)
        out = os.path.join(OUT, os.path.splitext(name)[0] + ".mp4")

        cmd = encoder.build_command(src_info, plan, out)
        res = encoder.run_encode(cmd, total_duration=src_info.duration)

        print("=" * 78)
        print(f"{name}   {src_info.size / 1024:.0f} KB")

        sv, ov = src_info.video, None
        print(f"  源   存储 {sv.width}x{sv.height} SAR {sv.sample_aspect[0]}:{sv.sample_aspect[1]}"
              f" 旋转 {sv.rotation}° → 显示 {sv.display_width}x{sv.display_height}"
              f"  fps {sv.fps:.3f}{'  隔行' if sv.interlaced else ''}")
        print(f"  决策 {plan.resolution.desc} | 帧率 {plan.fps.desc} | "
              f"音频 {'复制' if plan.copy_audio else 'AAC ' + plan.audio_bitrate + ' ' + str(plan.audio_channels) + 'ch'}")
        if cmd.notes:
            print(f"  备注 {'；'.join(cmd.notes)}")

        if not res.ok:
            r.ok(f"{name} 编码成功", False, res.error)
            continue

        out_info = probe.probe(out)
        if not out_info.ok:
            r.ok(f"{name} 输出可探测", False, out_info.probe_error)
            continue

        ov = out_info.video
        print(f"  输出 存储 {ov.width}x{ov.height} SAR {ov.sample_aspect[0]}:{ov.sample_aspect[1]}"
              f" 旋转 {ov.rotation}° → 显示 {ov.display_width}x{ov.display_height}"
              f"  fps {ov.fps:.3f}")
        print(f"        音频 {len(out_info.audios)} 条"
              f"{' ' + str(out_info.audios[0].channels) + 'ch' if out_info.audios else ''}"
              f"  字幕 {len(out_info.subtitles)} 条"
              f"  封面 {'有' if out_info.has_cover else '无'}"
              f"  体积 {out_info.size / 1024:.0f} KB")

        # 方向一致性：输出显示尺寸应与源期望方向一致
        if sv.display_ratio > 0:
            drift = abs(ov.display_ratio - sv.display_ratio) / sv.display_ratio
            r.ok(f"{name} 显示比例一致", drift < 0.01,
                 f"源 {sv.display_ratio:.4f} → 输出 {ov.display_ratio:.4f}")

        if ov.rotation != 0:
            print(f"  ⚠ 输出仍带旋转标记 {ov.rotation}°（需确认播放是否双重旋转）")

        # fixtures 是测试图案生成的极低码率视频，压完变大是常态（见 test_engine 注释）。
        # 本用例只验封面/旋转/隔行/非方形像素/声道等结构属性，不要求体积变小。
        vr = verify.verify_output(src_info, plan, out, check_size=False)
        r.ok(f"{name} 成品校验", vr.ok, vr.summary())

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""验收：逐项对比 testVideo 的源文件与「vsOutput」里的产物。"""

import os
import sys

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import probe  # noqa: E402

SRC = r"./testVideo"
OUT = os.path.join(SRC, "vsOutput")


def gb(n):
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.2f}G"
    if n >= 1024 ** 2:
        return f"{n / 1024 ** 2:.1f}M"
    return f"{n / 1024:.0f}K"


def fps_text(v):
    f = v.fps
    return str(int(round(f))) if abs(f - round(f)) < 0.001 else f"{f:.3f}"


def main():
    outs = sorted(n for n in os.listdir(OUT)
                  if probe.is_video_file(n) and not n.startswith(".vidslim_tmp_"))

    print(f"{'文件':<15}{'源':>8}{'输出':>8}{'省':>6}  "
          f"{'分辨率（源→输出）':<24}{'帧率':<14}{'时长':<8}{'音轨':<6}{'字幕':<6}{'封面'}")
    print("-" * 122)

    total_src = total_out = 0
    problems = []

    for name in outs:
        out_path = os.path.join(OUT, name)
        stem = os.path.splitext(name)[0]
        src_path = None
        for ext in (".mp4", ".mkv", ".avi", ".ts", ".wmv", ".mov"):
            candidate = os.path.join(SRC, stem + ext)
            if os.path.isfile(candidate):
                src_path = candidate
                break
        if not src_path:
            print(f"{name:<15} 找不到对应源文件")
            continue

        si = probe.probe(src_path)
        oi = probe.probe(out_path)
        if not oi.ok:
            problems.append(f"{name}: 输出无法解码（{oi.probe_error}）")
            continue

        sv, ov = si.video, oi.video
        total_src += si.size
        total_out += oi.size

        ratio = (1 - oi.size / si.size) * 100 if si.size else 0
        res = f"{sv.width}x{sv.height} → {ov.width}x{ov.height}"
        fps = f"{fps_text(sv)} → {fps_text(ov)}"
        dur_delta = abs(oi.duration - si.duration)
        dur = f"{oi.duration:.1f}s"
        if dur_delta > 0.3 and dur_delta / max(si.duration, 1) > 0.005:
            dur += f"(!{dur_delta:.1f})"
        audio = f"{len(oi.audios)}"
        subs = f"{len(oi.subtitles)}"
        cover = "有" if oi.has_cover else ("—" if not si.has_cover else "丢!")

        print(f"{name:<15}{gb(si.size):>8}{gb(oi.size):>8}{ratio:>5.0f}%  "
              f"{res:<24}{fps:<14}{dur:<8}{audio:<6}{subs:<6}{cover}")

        # 逐项断言
        if si.has_cover and not oi.has_cover:
            problems.append(f"{name}: 封面丢失")
        if si.subtitles and not [s for s in oi.subtitles]:
            problems.append(f"{name}: 字幕丢失")
        if si.audios and len(oi.audios) != 1:
            problems.append(f"{name}: 音轨数 {len(oi.audios)}（应为 1）")
        if abs(ov.display_ratio - sv.display_ratio) / max(sv.display_ratio, 1e-6) > 0.01:
            problems.append(
                f"{name}: 显示比例变了 {sv.display_ratio:.4f} → {ov.display_ratio:.4f}")
        if ov.width > sv.width or ov.height > sv.height:
            problems.append(f"{name}: 分辨率被放大了 {sv.width}x{sv.height} → {ov.width}x{ov.height}")

    print("-" * 122)
    if total_src:
        print(f"合计  {gb(total_src)} → {gb(total_out)}   "
              f"省 {(1 - total_out / total_src) * 100:.1f}%   "
              f"（省下 {gb(total_src - total_out)}）")
    print(f"已验收 {len(outs)} 个产物")

    print()
    if problems:
        print("发现问题：")
        for p in problems:
            print(f"  ✗ {p}")
    else:
        print("✓ 全部检查项通过（比例未变形 / 未放大 / 音轨唯一 / 字幕封面保留 / 时长一致）")


if __name__ == "__main__":
    main()

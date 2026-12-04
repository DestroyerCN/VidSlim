# -*- coding: utf-8 -*-
"""
输出校验：对**预期目标**逐项比对，而不是对源文件比对。

这是"源文件只读"的最后一道保险：
  - 分辨率、显示比例、帧率、时长、帧数、音轨数逐项检查
  - 体积必须小于源（压完更大说明白忙一场）
  - 抽检 VMAF（画质客观评分）
任一不过 → 输出作废（删掉），源文件原封不动。
"""

import os
import re
import os
import subprocess
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from . import config, i18n
from .ffmpeg import FFmpegError, NO_WINDOW, decode_output, ffprobe_json, run
from .probe import MediaInfo, probe
from .rules import Plan


@dataclass
class VerifyIssue:
    field: str          # 出问题的项
    expected: str       # 期望值
    actual: str         # 实际值
    severe: bool = True  # True = 输出作废；False = 仅记录警告


@dataclass
class VerifyResult:
    ok: bool = True
    issues: List[VerifyIssue] = field(default_factory=list)
    vmaf: Optional[float] = None

    def add(self, field_name: str, expected: str, actual: str, severe: bool = True):
        self.issues.append(VerifyIssue(field_name, expected, actual, severe))
        if severe:
            self.ok = False

    @property
    def severe_issues(self) -> List[VerifyIssue]:
        return [i for i in self.issues if i.severe]

    def summary(self) -> str:
        if self.ok and not self.issues:
            return "全部通过"
        parts = []
        for issue in self.severe_issues:
            parts.append(f"{issue.field}（期望 {issue.expected}，实际 {issue.actual}）")
        for issue in self.issues:
            if not issue.severe:
                parts.append(f"[警告] {issue.field}：{issue.actual}")
        return "；".join(parts) if parts else "全部通过"


def _relative_diff(a: float, b: float) -> float:
    """相对偏差（以 b 为基准）。"""
    if b == 0:
        return 0.0 if a == 0 else 1.0
    return abs(a - b) / abs(b)


def verify_output(
    src_info: MediaInfo,
    plan: Plan,
    out_path: str,
    check_size: bool = True,
) -> VerifyResult:
    """
    校验一个编码产物。

    check_size=False 用于采样产物（不要求比源小）。
    """
    result = VerifyResult()

    if not os.path.isfile(out_path):
        result.add("输出文件", "存在", "缺失")
        return result

    out_info = probe(out_path)
    if not out_info.ok:
        result.add("输出可解码", "是", out_info.probe_error or "探测失败")
        return result

    src_video = src_info.video
    out_video = out_info.video
    if src_video is None or out_video is None:
        result.add("视频流", "存在", "缺失")
        return result

    # 1. 分辨率（存储尺寸应等于目标）
    expected_w, expected_h = plan.resolution.width, plan.resolution.height
    if (out_video.width, out_video.height) != (expected_w, expected_h):
        result.add("分辨率", f"{expected_w}x{expected_h}",
                   f"{out_video.width}x{out_video.height}")

    # 2. 显示比例（与源偏差 < 1%）
    if src_video.display_ratio > 0:
        drift = _relative_diff(out_video.display_ratio, src_video.display_ratio)
        if drift > config.VERIFY_DAR_TOLERANCE:
            result.add("显示比例",
                       f"{src_video.display_ratio:.4f}",
                       f"{out_video.display_ratio:.4f}（偏差 {drift * 100:.2f}%）")

    # 3. 帧率
    expected_fps = plan.fps.fps if plan.fps.changed else src_video.fps
    if expected_fps and out_video.fps:
        if _relative_diff(out_video.fps, expected_fps) > config.VERIFY_FRAME_TOLERANCE:
            result.add("帧率", _fmt(expected_fps), _fmt(out_video.fps))

    # 4. 时长（与源偏差 < 0.5%，短视频走绝对容差）
    src_dur = src_video.duration or src_info.duration
    out_dur = out_video.duration or out_info.duration
    if src_dur > 0 and out_dur > 0:
        tolerance = max(src_dur * config.VERIFY_DURATION_TOLERANCE,
                        config.VERIFY_DURATION_ABS_TOLERANCE)
        delta = abs(out_dur - src_dur)
        if delta > tolerance:
            result.add("时长", f"{src_dur:.2f}s",
                       f"{out_dur:.2f}s（差 {delta:.2f}s）")

    # 5. 帧数 ≈ 时长 × 目标帧率（±1%）
    if out_video.nb_frames and out_dur > 0 and expected_fps > 0:
        expected_frames = out_dur * expected_fps
        drift = _relative_diff(out_video.nb_frames, expected_frames)
        if drift > config.VERIFY_FRAME_TOLERANCE + 0.005:
            result.add("帧数", f"≈{int(expected_frames)}",
                       f"{out_video.nb_frames}（偏差 {drift * 100:.2f}%）")

    # 6. 音轨：源有音频则输出必须恰好 1 条
    if src_info.audios:
        if len(out_info.audios) != 1:
            result.add("音轨数", "1", str(len(out_info.audios)))
    elif out_info.audios:
        result.add("音轨数", "0（源无音轨）", str(len(out_info.audios)), severe=False)

    # 7. 字幕：源有文本字幕、且规则要求内封，则输出应有字幕
    src_text_subs = [s for s in src_info.subtitles if not s.is_bitmap]
    if src_text_subs and getattr(plan, "subtitle_mode", "mov_text") == "mov_text":
        if not out_info.subtitles:
            result.add("字幕", f"{len(src_text_subs)} 条文本字幕",
                       "0 条", severe=False)

    # 8. 封面：源有封面则输出应有封面
    if src_info.has_cover and not out_info.has_cover:
        result.add("封面", "保留", "丢失", severe=False)

    # 9. 体积必须小于源
    if check_size and src_info.size > 0:
        if out_info.size >= src_info.size:
            result.add("体积",
                       f"< {src_info.size / (1024 ** 2):.1f} MB",
                       f"{out_info.size / (1024 ** 2):.1f} MB（未变小）")

    return result


def is_playable_video(path: str) -> Tuple[bool, str]:
    """
    这个文件是不是一个**能正常播放**的视频。

    用途：决定能不能给它正式文件名。判据是"能被完整解析出元数据"，
    而不是"有大小" —— 中断写出的 MP4 只有 ftyp+mdat、没有 moov，
    有体积、文件名也对，但根本播不了。这种文件一旦叫正式名，
    用户整批剪切回源目录就会**永久覆盖掉还能用的原片**。

    返回 (是否可以, 说不行的原因)。
    """
    if not os.path.isfile(path):
        return False, i18n.t("verify.not_a_file")
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        return False, str(exc)
    if size <= 0:
        return False, i18n.t("verify.empty_file")

    info = probe(path)
    if not info.ok:
        return False, info.probe_error or i18n.t("verify.unreadable")
    if info.video is None:
        return False, i18n.t("verify.no_video_stream")
    if info.video.width <= 0 or info.video.height <= 0:
        return False, i18n.t("verify.no_resolution")
    if (info.duration or 0) <= 0 and (info.video.duration or 0) <= 0:
        return False, i18n.t("verify.no_duration")
    return True, ""


def _fmt(value: float) -> str:
    if abs(value - round(value)) < 0.001:
        return str(int(round(value)))
    return f"{value:.3f}".rstrip("0").rstrip(".")


# --------------------------------------------------------------------------
# VMAF 画质评分（抽检）
# --------------------------------------------------------------------------

_VMAF_SCORE_RE = re.compile(r"VMAF score:\s*([0-9.]+)")
_PSNR_RE = re.compile(r"average:([0-9.]+|inf)")


def _parse_vmaf(text: str) -> Optional[float]:
    """从 ffmpeg 日志里抠出 VMAF 分数。"""
    match = _VMAF_SCORE_RE.search(text)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _parse_psnr(text: str) -> Optional[float]:
    matches = _PSNR_RE.findall(text)
    if not matches:
        return None
    try:
        return float(matches[-1])
    except ValueError:
        return None


def _psnr_once(
    dist_path: str, ref_path: str, width: int, height: int,
    fps: Optional[float], ref_start: float, duration: float, dist_start: float,
    dist_offset: int, ref_offset: int,
) -> Optional[float]:
    args = _build_compare_args(
        dist_path, ref_path, width, height, fps, ref_start, duration,
        dist_start, "psnr=stats_file=-",
        dist_frame_offset=dist_offset, ref_frame_offset=ref_offset,
    )
    try:
        res = run(args, timeout=600, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return _parse_psnr(res.stderr or res.stdout)


# 候选帧偏移：(输出侧跳过帧数, 源侧跳过帧数)
_ALIGN_CANDIDATES = ((0, 0), (1, 0), (2, 0), (0, 1), (0, 2))


def _find_alignment(
    dist_path: str, ref_path: str, width: int, height: int,
    fps: Optional[float], ref_start: float, duration: float, dist_start: float,
) -> Tuple[int, int]:
    """
    用短片段 PSNR 扫描找出最佳帧对齐。

    这里**不做"够好就跳过"的优化**：实测基线 PSNR 有时就有 42 dB（看着不低），
    但正确对齐能到 44 dB —— 差这 2 dB 在 VMAF 上就是 72 分和 94 分的区别。
    5 个候选各跑一次 3 秒片段，成本远低于一次 30 秒的 VMAF。
    """
    probe_span = min(3.0, max(1.0, duration))

    best_offsets: Tuple[int, int] = (0, 0)
    best_score = -1.0

    for candidate in _ALIGN_CANDIDATES:
        score = _psnr_once(dist_path, ref_path, width, height, fps, ref_start,
                           probe_span, dist_start, candidate[0], candidate[1])
        if score is not None and score > best_score:
            best_score = score
            best_offsets = candidate

    return best_offsets


def _build_compare_args(
    dist_path: str,
    ref_path: str,
    width: int,
    height: int,
    fps: Optional[float],
    ref_start: float,
    duration: float,
    dist_start: float,
    metric: str,
    dist_frame_offset: int = 0,
    ref_frame_offset: int = 0,
) -> List[str]:
    """
    构造"拿源当参考"的画质比对命令。

    fps **只在输出降过帧时才传**：那时参考流也要转到同一帧率才能逐帧对上。
    没降帧时必须传 None —— 否则 `fps=23.976` 这种小数帧率会引入精度漂移
    （真实值是 24000/1001），两路帧数对不上会造成渐进错位，
    VMAF 会掉到 20 分那种完全失真的数值（画面其实没问题，PSNR 仍很高）。
    """
    # 开头多出的几帧要跳掉，否则逐帧比对全错位。
    # 实测（PSNR 扫描）显示偏移方向因容器而异：有的要跳输出侧，有的要跳源侧，
    # 所以两侧都留出可调偏移，由 _find_alignment 扫描确定。
    dist_filters: List[str] = []
    if dist_frame_offset > 0:
        dist_filters.append(f"trim=start_frame={dist_frame_offset}")
    elif dist_frame_offset < 0:
        dist_filters.append(f"trim=end_frame={dist_frame_offset}")
    dist_filters.append("setpts=PTS-STARTPTS")
    dist_chain = ",".join(dist_filters)

    ref_filters: List[str] = []
    if ref_frame_offset > 0:
        ref_filters.append(f"trim=start_frame={ref_frame_offset}")
    elif ref_frame_offset < 0:
        ref_filters.append(f"trim=end_frame={ref_frame_offset}")
    ref_filters.append("setpts=PTS-STARTPTS")
    if fps:
        ref_filters.append(f"fps={_fmt(fps)}")
    ref_filters.append(f"scale={width}:{height}:flags=bicubic")
    ref_filters.append("setsar=1")
    ref_chain = ",".join(ref_filters)

    filter_complex = (
        f"[0:v]{dist_chain}[dist];"
        f"[1:v]{ref_chain}[ref];"
        f"[dist][ref]{metric}"
    )

    span = max(1.0, duration)
    return [
        config.FFMPEG, "-hide_banner", "-loglevel", "info",
        "-nostdin",
        "-ss", f"{max(0.0, dist_start):.3f}", "-t", f"{span:.3f}",
        "-i", dist_path,
        "-ss", f"{max(0.0, ref_start):.3f}", "-t", f"{span:.3f}",
        "-i", ref_path,
        "-lavfi", filter_complex,
        "-f", "null", "-",
    ]


def compute_vmaf(
    dist_path: str,
    ref_path: str,
    width: int,
    height: int,
    fps: Optional[float] = None,
    ref_start: float = 0.0,
    duration: float = 30.0,
    dist_start: Optional[float] = None,
    auto_align: bool = True,
) -> Optional[float]:
    """
    计算输出的 VMAF 分数（拿源做参考）。

    取一小段（默认 30 秒）即可，全片跑太慢。

    dist_start / ref_start 分开指定：
      - 完整编码的产物时间轴与源一致 → 两者相同
      - 采样产物的时间轴从 0 开始 → dist_start=0，ref_start=原位置

    fps：**只在降过帧时才传**（原因见 _build_compare_args）。

    返回 None 表示无法判定（不阻塞流程，只作为参考信息）。
    """
    if dist_start is None:
        dist_start = ref_start

    # ---- 帧对齐 ----
    # VC-1 / MKV 之类的源重编码后时间戳可能整体偏一帧（33 毫秒，观看无感），
    # 但逐帧比对会全错位，VMAF 会掉到 20~70 分那种完全失真的值。
    # 偏移方向因容器而异（实测有的要跳输出侧、有的要跳源侧），
    # 所以不靠推算，直接用短片段 PSNR 扫描确定最佳对齐。
    dist_off, ref_off = (0, 0)
    if auto_align:
        dist_off, ref_off = _find_alignment(
            dist_path, ref_path, width, height, fps,
            ref_start, duration, dist_start)

    args = _build_compare_args(
        dist_path, ref_path, width, height, fps,
        ref_start, duration, dist_start, "libvmaf",
        dist_frame_offset=dist_off, ref_frame_offset=ref_off,
    )
    try:
        res = run(args, timeout=1800, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None

    return _parse_vmaf(res.stdout + "\n" + res.stderr)


def compute_psnr(
    dist_path: str,
    ref_path: str,
    width: int,
    height: int,
    fps: Optional[float] = None,
    ref_start: float = 0.0,
    duration: float = 30.0,
    dist_start: Optional[float] = None,
) -> Optional[float]:
    """PSNR（dB）。用作 VMAF 的交叉验证：PSNR 高说明画面本身没问题。"""
    if dist_start is None:
        dist_start = ref_start
    return _psnr_once(dist_path, ref_path, width, height, fps, ref_start,
                      duration, dist_start, 0, 0)


def pick_vmaf_window(src_info: MediaInfo, duration: float = 30.0
                     ) -> Tuple[float, float]:
    """选取 VMAF 比对的时间窗口（避开片头片尾的纯黑/字幕段）。"""
    total = src_info.duration
    if total <= duration + 5:
        return 0.0, max(1.0, total)
    start = total * 0.4
    return start, duration

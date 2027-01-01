# -*- coding: utf-8 -*-
"""
采样预估：抽取若干片段，按目标参数试压，以实测码率推算整体大小。

采用采样而非固定阈值的原因：
  素材内容类型差异较大（动漫 / 真人剧 / vlog / 老片），同等画质下所需码率
  可相差约 3 倍。与其按经验判断"1 GB/小时是否偏大"，不如实测该文件压缩后的实际体积。

采样同时记录**编码速度**，用于估算总耗时，较按经验值估算更为准确。
"""

import os
import shutil
import statistics
import tempfile
from dataclasses import dataclass
from typing import Callable, List, Optional

from . import config, encoder, rules
from .probe import MediaInfo


@dataclass
class SampleResult:
    path: str
    ok: bool = False
    estimated_size: int = 0        # 推算压后体积（字节）
    bitrate_bps: float = 0.0       # 实测码率（比特/秒）
    encode_speed: float = 0.0      # 编码速度（相对实时的倍数）
    clips_done: int = 0
    error: str = ""

    @property
    def gb_per_hour(self) -> float:
        """推算压后每小时占多少 GB。"""
        return self.bitrate_bps * 3600 / 8 / (1024 ** 3)


def _pick_positions(duration: float, count: int, clip_len: float,
                    fractions: Optional[List[float]] = None) -> List[float]:
    """挑采样起点，避开片头片尾（那里常是纯黑或标题）。

    会按顺序从左到右放点；某个点放不下（累计时长超出视频长度）就跳过它。
    一个都放不下时，至少保留第一个点（尽量缩短时长去采）。
    """
    if duration <= 0:
        return []

    # 太短的片子直接从头采，采到哪算哪
    if duration <= clip_len * 1.2:
        return [0.0]

    max_start = max(0.0, duration - clip_len)
    fracs = (fractions or list(config.SAMPLE_POSITIONS))[:max(1, count)]
    positions: List[float] = []
    used = 0.0
    for frac in fracs:
        start = min(duration * frac, max_start)
        # 与已选位置太近就跳过（短片时几个采样点可能撞一起）
        if any(abs(start - p) < clip_len * 0.8 for p in positions):
            continue
        # 累计已采时长 + 这一段会不会超出视频长度 → 放下一个就跳过它
        if positions and used + clip_len > duration + 1e-6:
            continue
        positions.append(start)
        used += clip_len

    if not positions:
        positions.append(min(duration * 0.5, max_start))

    return positions


def sample_file(
    info: MediaInfo,
    plan: rules.Plan,
    cancel_evt=None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> SampleResult:
    """
    对一个文件做采样预估。

    plan 用 estimated_size=0 生成的版本即可（采样阶段不关心跳过判断）。
    """
    result = SampleResult(path=info.path)

    if info.video is None:
        result.error = "无视频流"
        return result
    if info.duration <= 0:
        result.error = "时长为 0，无法采样"
        return result

    # 采样参数跟着规则走（段数 / 每段时长 / 采样点位置）
    rule = plan.rule
    clip_len = float(rule.sample_duration) if rule is not None else config.SAMPLE_DURATION
    clip_count = int(rule.sample_clips) if rule is not None else config.SAMPLE_CLIPS
    fractions = list(rule.sample_positions) if rule is not None else None
    positions = _pick_positions(info.duration, clip_count, clip_len, fractions)
    if not positions:
        result.error = "无法确定采样位置"
        return result

    workdir = tempfile.mkdtemp(prefix="vidslim_sample_")
    total_bytes = 0
    total_seconds = 0.0
    speeds: List[float] = []

    try:
        for index, start in enumerate(positions):
            if cancel_evt is not None and cancel_evt.is_set():
                result.error = "已取消"
                return result

            length = min(clip_len, max(1.0, info.duration - start))
            out = os.path.join(workdir, f"clip{index}.mp4")

            try:
                cmd = encoder.build_command(info, plan, out, sample=(start, length))
            except (ValueError, KeyError) as exc:
                result.error = f"构造采样命令失败：{exc}"
                return result

            res = encoder.run_encode(cmd, total_duration=length,
                                     cancel_evt=cancel_evt)
            # 必须同时检查帧数：ffmpeg 偶尔会"成功"退出却不产出任何帧
            # （例如输入 seek 的边界情况），这种空结果会污染预估
            if res.ok and res.size > 0 and res.frames > 0:
                total_bytes += res.size
                total_seconds += length
                if res.speed > 0:
                    speeds.append(res.speed)
                result.clips_done += 1

            if progress_cb:
                progress_cb(index + 1, len(positions))

        if total_seconds <= 0 or total_bytes <= 0:
            result.error = "所有采样段均失败"
            return result

        # 实测码率 → 推算整体大小
        result.bitrate_bps = total_bytes * 8 / total_seconds
        result.estimated_size = int(result.bitrate_bps * info.duration / 8)
        result.encode_speed = statistics.median(speeds) if speeds else 0.0
        result.ok = True
        return result

    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def estimate_seconds(
    total_frames: int,
    encode_speed: float,
    fps: float,
    concurrency: int = config.CONCURRENCY,
) -> float:
    """
    按实测编码速度估算耗时（秒）。

    encode_speed 是"相对实时的倍数"（比如 15x = 15 倍速）。
    采样片段较短、预热带宽收益大，实际长片速度会略低，故打 0.9 折。
    """
    if encode_speed <= 0 or total_frames <= 0 or fps <= 0:
        return 0.0
    duration = total_frames / fps
    effective = encode_speed * 0.9
    return duration / effective / max(1, concurrency)

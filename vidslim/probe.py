# -*- coding: utf-8 -*-
"""
媒体探测：用 ffprobe 提取决策所需的全部信息。

必须正确处理的三件事：
  1. **隐藏拉伸比例（SAR）** —— 720×480 的老 DVD 片源实际显示是 640×480，
     只按存储宽高算，压出来画面是扁的
  2. **旋转标记（display matrix）** —— 手机竖屏片存储是 1920×1080 + 旋转 90°，
     实际显示是 1080×1920，不读会方向错乱
  3. **封面流** —— 按 attached_pic 标记定位，MP4 与 MKV 表现一致
"""

import os
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

from . import config
from .ffmpeg import FFmpegError, ffprobe_json

# 隔行扫描的 field_order 取值
INTERLACED_ORDERS = {"tt", "bb", "tb", "bt"}


def _parse_ratio(text: Optional[str]) -> Optional[Tuple[int, int]]:
    """解析 "16:9" / "1:1" / "0:1" 这类比例串。"""
    if not text or not isinstance(text, str):
        return None
    try:
        num, _, den = text.partition(":")
        n, d = int(num), int(den or 1)
        if n <= 0 or d <= 0:
            return None
        return n, d
    except (ValueError, TypeError):
        return None


def _to_float(text: Any) -> Optional[float]:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if value == value else None  # 过滤 NaN


def _parse_fps(text: Optional[str]) -> Optional[float]:
    """解析 "30000/1001" 或 "30" 形式的帧率。"""
    if not text:
        return None
    try:
        f = Fraction(text)
    except (ValueError, ZeroDivisionError, TypeError):
        return None
    value = float(f)
    return value if value > 0 else None


def _extract_rotation(stream: Dict[str, Any]) -> int:
    """
    从流里读旋转角度（0 / 90 / 180 / 270）。

    新版本 ffmpeg 把旋转放在 side_data_list 的 displaymatrix 里；
    旧版本放在 tags.rotate。
    """
    # 1. side_data_list -> displaymatrix
    for side in stream.get("side_data_list") or []:
        if not isinstance(side, dict):
            continue
        if side.get("side_data_type") == "Display Matrix":
            rotation = _to_float(side.get("rotation"))
            if rotation is not None:
                return int(round(rotation)) % 360

    # 2. tags.rotate
    tags = stream.get("tags") or {}
    rotation = _to_float(tags.get("rotate"))
    if rotation is not None:
        return int(round(rotation)) % 360

    return 0


@dataclass
class VideoStream:
    """主视频流。"""

    index: int                 # 全局流索引（ffprobe 报的 index）
    codec: str
    width: int                 # 存储宽度（像素）
    height: int                # 存储高度（像素）
    rel_index: int = 0         # 视频流内序号（-map 0:v:N 用的就是它）
    sample_aspect: Tuple[int, int] = (1, 1)
    display_aspect: Optional[Tuple[int, int]] = None
    fps: float = 0.0           # 主帧率（取 r_frame_rate）
    avg_fps: float = 0.0
    fps_raw: str = ""
    nb_frames: Optional[int] = None
    duration: Optional[float] = None
    interlaced: bool = False
    field_order: str = ""
    rotation: int = 0
    bit_rate: Optional[int] = None
    pix_fmt: str = ""

    # ---- 派生 ----

    @property
    def rotation_swaps_axes(self) -> bool:
        """旋转 90 / 270 度时，显示的宽高与存储的宽高互换。"""
        return self.rotation in (90, 270)

    @property
    def coded_width(self) -> int:
        """解码后（已应用旋转）的帧宽度 —— scale 滤镜实际看到的宽。"""
        return self.height if self.rotation_swaps_axes else self.width

    @property
    def coded_height(self) -> int:
        """解码后（已应用旋转）的帧高度。"""
        return self.width if self.rotation_swaps_axes else self.height

    @property
    def display_width(self) -> int:
        """显示宽度 = 解码宽度 × 像素宽高比。"""
        num, den = self.sample_aspect
        return int(round(self.coded_width * num / den))

    @property
    def display_height(self) -> int:
        return self.coded_height

    @property
    def display_ratio(self) -> float:
        """显示宽高比（宽 / 高）。"""
        h = self.display_height
        if h <= 0:
            return 0.0
        return self.display_width / h

    @property
    def is_landscape(self) -> bool:
        return self.display_width >= self.display_height

    @property
    def short_side(self) -> int:
        """短边（横屏是高度，竖屏是宽度）。"""
        return min(self.display_width, self.display_height)

    @property
    def pixel_count(self) -> int:
        return self.display_width * self.display_height

    @property
    def estimated_frames(self) -> int:
        """总帧数：优先用 ffprobe 报的，否则按时长 × 帧率估算。"""
        if self.nb_frames:
            return int(self.nb_frames)
        if self.duration and self.fps:
            return int(round(self.duration * self.fps))
        return 0


@dataclass
class AudioStream:
    index: int
    codec: str
    rel_index: int = 0
    channels: int = 0
    channel_layout: str = ""
    bit_rate: Optional[int] = None
    sample_rate: Optional[int] = None
    duration: Optional[float] = None

    @property
    def is_mono(self) -> bool:
        return self.channels == 1

    @property
    def is_multichannel(self) -> bool:
        return self.channels > config.AUDIO_STEREO_CHANNELS

    def should_copy(self) -> bool:
        """
        是否可以直接复制音频流（不重编码）。

        规则：源已是 AAC 且码率 ≤ 192k → 直接复制，避免二次损失。
        """
        if self.codec != config.AUDIO_CODEC:
            return False
        if self.bit_rate is None:
            # 码率未知时保守处理：交给上层按"整体够不够瘦"判断，这里不复制
            return False
        return self.bit_rate <= config.AUDIO_COPY_IF_AAC_MAX_BITRATE


@dataclass
class SubtitleStream:
    index: int
    codec: str
    rel_index: int = 0
    language: str = ""
    title: str = ""

    @property
    def is_bitmap(self) -> bool:
        """位图字幕（PGS / VOBSUB / DVD），无法转成 mov_text。"""
        return self.codec.lower() in {
            "hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle",
            "xsub", "dvb_teletext",
        }


@dataclass
class MediaInfo:
    """一个视频文件的完整探测结果。"""

    path: str
    size: int
    duration: float
    format_name: str
    format_long_name: str = ""
    bit_rate: Optional[int] = None

    video: Optional[VideoStream] = None
    cover: Optional[VideoStream] = None
    audios: List[AudioStream] = field(default_factory=list)
    subtitles: List[SubtitleStream] = field(default_factory=list)

    probe_error: str = ""      # 探测失败原因（此时 video 为 None）

    # ---- 派生 ----

    @property
    def filename(self) -> str:
        return os.path.basename(self.path)

    @property
    def stem(self) -> str:
        return os.path.splitext(self.filename)[0]

    @property
    def ok(self) -> bool:
        return self.video is not None and not self.probe_error

    @property
    def duration_hours(self) -> float:
        return self.duration / 3600.0 if self.duration > 0 else 0.0

    @property
    def gb_per_hour(self) -> float:
        """码率密度：每小时占多少 GB。这是判断"值不值得压"的尺子。"""
        hours = self.duration_hours
        if hours <= 0:
            return 0.0
        return (self.size / (1024 ** 3)) / hours

    @property
    def has_subtitles(self) -> bool:
        return bool(self.subtitles)

    @property
    def has_cover(self) -> bool:
        return self.cover is not None

    @property
    def has_multichannel_audio(self) -> bool:
        return any(a.is_multichannel for a in self.audios)

    @property
    def total_frames(self) -> int:
        return self.video.estimated_frames if self.video else 0


def _to_video_stream(raw: Dict[str, Any], rel_index: int = 0) -> VideoStream:
    width = int(raw.get("width") or 0)
    height = int(raw.get("height") or 0)
    sar = _parse_ratio(raw.get("sample_aspect_ratio")) or (1, 1)
    dar = _parse_ratio(raw.get("display_aspect_ratio"))
    field_order = str(raw.get("field_order") or "").lower()

    fps = _parse_fps(raw.get("r_frame_rate")) or _parse_fps(raw.get("avg_frame_rate")) or 0.0
    avg_fps = _parse_fps(raw.get("avg_frame_rate")) or fps

    nb_frames = None
    raw_nb = raw.get("nb_frames")
    if raw_nb not in (None, "N/A", ""):
        try:
            nb_frames = int(raw_nb)
        except (TypeError, ValueError):
            nb_frames = None

    return VideoStream(
        index=int(raw.get("index") or 0),
        codec=str(raw.get("codec_name") or "unknown"),
        rel_index=rel_index,
        width=width,
        height=height,
        sample_aspect=sar,
        display_aspect=dar,
        fps=fps,
        avg_fps=avg_fps,
        fps_raw=str(raw.get("r_frame_rate") or ""),
        nb_frames=nb_frames,
        duration=_to_float(raw.get("duration")),
        interlaced=field_order in INTERLACED_ORDERS,
        field_order=field_order,
        rotation=_extract_rotation(raw),
        bit_rate=int(raw["bit_rate"]) if str(raw.get("bit_rate", "")).isdigit() else None,
        pix_fmt=str(raw.get("pix_fmt") or ""),
    )


def _to_audio_stream(raw: Dict[str, Any], rel_index: int = 0) -> AudioStream:
    bit_rate = None
    raw_br = raw.get("bit_rate")
    if str(raw_br or "").isdigit():
        bit_rate = int(raw_br)
    return AudioStream(
        index=int(raw.get("index") or 0),
        codec=str(raw.get("codec_name") or "unknown"),
        rel_index=rel_index,
        channels=int(raw.get("channels") or 0),
        channel_layout=str(raw.get("channel_layout") or ""),
        bit_rate=bit_rate,
        sample_rate=int(raw["sample_rate"]) if str(raw.get("sample_rate", "")).isdigit() else None,
        duration=_to_float(raw.get("duration")),
    )


def _to_subtitle_stream(raw: Dict[str, Any], rel_index: int = 0) -> SubtitleStream:
    tags = raw.get("tags") or {}
    return SubtitleStream(
        index=int(raw.get("index") or 0),
        codec=str(raw.get("codec_name") or "unknown"),
        rel_index=rel_index,
        language=str(tags.get("language") or ""),
        title=str(tags.get("title") or ""),
    )


def _probe_error_text(exc: FFmpegError) -> str:
    """
    探测失败的说明文字。

    取 ffprobe 的 stderr（真正的线索）比异常消息有用得多：文件损坏时报的是
    "moov atom not found / Invalid data found when processing input"，
    读的人一眼就知道是源文件的事，不是软件的事。
    太长就截断——它要进界面一行摘要。
    """
    detail = (getattr(exc, "stderr", "") or "").strip()
    if not detail:
        return str(exc)
    # 只要最后一行有意义的（ffprobe 常带前缀路径）
    lines = [ln.strip() for ln in detail.splitlines() if ln.strip()]
    tail = lines[-1] if lines else detail
    return tail[:200]


def probe(path: str, with_frames: bool = False) -> MediaInfo:
    """
    探测一个媒体文件。

    探测失败不抛异常，而是返回带 probe_error 的 MediaInfo
    —— 批量处理时坏文件不能中断整批。

    with_frames=True 时会精确统计帧数（需解码全片，很慢，默认关闭）。
    """
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        return MediaInfo(path=path, size=0, duration=0.0, format_name="",
                         probe_error=f"无法读取文件：{exc}")

    try:
        extra = None
        if with_frames:
            extra = ["-count_frames", "-show_entries",
                     "stream=index,nb_read_frames"]
        data = ffprobe_json(path, extra_args=extra)
    except FFmpegError as exc:
        # 把 ffprobe 的 stderr 一起留下：真正的线索在那里
        # （"moov atom not found" = 文件损坏 / 没写索引）。
        # 只留 str(exc) 的话，界面只能显示"命令执行失败（退出码 1）"，
        # 用户完全看不出是文件坏了还是程序有问题（2026-11-27 实测）。
        return MediaInfo(path=path, size=size, duration=0.0, format_name="",
                         probe_error=_probe_error_text(exc))

    fmt = data.get("format") or {}
    duration = _to_float(fmt.get("duration")) or 0.0
    bit_rate = None
    if str(fmt.get("bit_rate") or "").isdigit():
        bit_rate = int(fmt["bit_rate"])

    info = MediaInfo(
        path=path,
        size=size,
        duration=duration,
        format_name=str(fmt.get("format_name") or ""),
        format_long_name=str(fmt.get("format_long_name") or ""),
        bit_rate=bit_rate,
    )

    # 各类型流内的序号（-map 0:v:N / 0:a:N / 0:s:N 用的是这个序号）
    video_idx = audio_idx = sub_idx = 0

    for raw in data.get("streams") or []:
        codec_type = str(raw.get("codec_type") or "")
        disposition = raw.get("disposition") or {}
        is_cover = bool(disposition.get("attached_pic"))

        if codec_type == "video":
            stream = _to_video_stream(raw, video_idx)
            video_idx += 1
            if is_cover:
                info.cover = stream
            elif info.video is None:
                # 第一个非封面视频流 = 主视频
                info.video = stream
        elif codec_type == "audio":
            info.audios.append(_to_audio_stream(raw, audio_idx))
            audio_idx += 1
        elif codec_type == "subtitle":
            info.subtitles.append(_to_subtitle_stream(raw, sub_idx))
            sub_idx += 1

    if info.video is None:
        info.probe_error = "未找到视频流"

    # 视频流没报告时长时，用容器时长兜底
    if info.video is not None and not info.video.duration:
        info.video.duration = duration

    return info


def is_video_file(path: str) -> bool:
    """按扩展名判断是否是需要处理的视频文件。"""
    return os.path.splitext(path)[1].lower() in config.VIDEO_EXTS


# --------------------------------------------------------------------------
# 序列化：缓存探测结果，避免每次启动重新探测几百个文件
# --------------------------------------------------------------------------

def _pair(value) -> Optional[Tuple[int, int]]:
    if not value:
        return None
    return (int(value[0]), int(value[1]))


def video_to_dict(v: VideoStream) -> Dict[str, Any]:
    return {
        "index": v.index, "rel_index": v.rel_index, "codec": v.codec,
        "width": v.width, "height": v.height,
        "sample_aspect": list(v.sample_aspect),
        "display_aspect": list(v.display_aspect) if v.display_aspect else None,
        "fps": v.fps, "avg_fps": v.avg_fps, "fps_raw": v.fps_raw,
        "nb_frames": v.nb_frames, "duration": v.duration,
        "interlaced": v.interlaced, "field_order": v.field_order,
        "rotation": v.rotation, "bit_rate": v.bit_rate, "pix_fmt": v.pix_fmt,
    }


def video_from_dict(d: Dict[str, Any]) -> VideoStream:
    return VideoStream(
        index=int(d.get("index") or 0),
        codec=str(d.get("codec") or "unknown"),
        width=int(d.get("width") or 0),
        height=int(d.get("height") or 0),
        rel_index=int(d.get("rel_index") or 0),
        sample_aspect=_pair(d.get("sample_aspect")) or (1, 1),
        display_aspect=_pair(d.get("display_aspect")),
        fps=float(d.get("fps") or 0.0),
        avg_fps=float(d.get("avg_fps") or 0.0),
        fps_raw=str(d.get("fps_raw") or ""),
        nb_frames=d.get("nb_frames"),
        duration=d.get("duration"),
        interlaced=bool(d.get("interlaced")),
        field_order=str(d.get("field_order") or ""),
        rotation=int(d.get("rotation") or 0),
        bit_rate=d.get("bit_rate"),
        pix_fmt=str(d.get("pix_fmt") or ""),
    )


def audio_to_dict(a: AudioStream) -> Dict[str, Any]:
    return {
        "index": a.index, "rel_index": a.rel_index, "codec": a.codec,
        "channels": a.channels, "channel_layout": a.channel_layout,
        "bit_rate": a.bit_rate, "sample_rate": a.sample_rate,
        "duration": a.duration,
    }


def audio_from_dict(d: Dict[str, Any]) -> AudioStream:
    return AudioStream(
        index=int(d.get("index") or 0),
        codec=str(d.get("codec") or "unknown"),
        rel_index=int(d.get("rel_index") or 0),
        channels=int(d.get("channels") or 0),
        channel_layout=str(d.get("channel_layout") or ""),
        bit_rate=d.get("bit_rate"),
        sample_rate=d.get("sample_rate"),
        duration=d.get("duration"),
    )


def sub_to_dict(s: SubtitleStream) -> Dict[str, Any]:
    return {"index": s.index, "rel_index": s.rel_index, "codec": s.codec,
            "language": s.language, "title": s.title}


def sub_from_dict(d: Dict[str, Any]) -> SubtitleStream:
    return SubtitleStream(
        index=int(d.get("index") or 0),
        codec=str(d.get("codec") or "unknown"),
        rel_index=int(d.get("rel_index") or 0),
        language=str(d.get("language") or ""),
        title=str(d.get("title") or ""),
    )


def media_to_dict(info: MediaInfo) -> Dict[str, Any]:
    return {
        "size": info.size,
        "duration": info.duration,
        "format_name": info.format_name,
        "format_long_name": info.format_long_name,
        "bit_rate": info.bit_rate,
        "video": video_to_dict(info.video) if info.video else None,
        "cover": video_to_dict(info.cover) if info.cover else None,
        "audios": [audio_to_dict(a) for a in info.audios],
        "subtitles": [sub_to_dict(s) for s in info.subtitles],
        "probe_error": info.probe_error,
    }


def media_from_dict(path: str, d: Dict[str, Any]) -> MediaInfo:
    return MediaInfo(
        path=path,
        size=int(d.get("size") or 0),
        duration=float(d.get("duration") or 0.0),
        format_name=str(d.get("format_name") or ""),
        format_long_name=str(d.get("format_long_name") or ""),
        bit_rate=d.get("bit_rate"),
        video=video_from_dict(d["video"]) if d.get("video") else None,
        cover=video_from_dict(d["cover"]) if d.get("cover") else None,
        audios=[audio_from_dict(a) for a in d.get("audios") or []],
        subtitles=[sub_from_dict(s) for s in d.get("subtitles") or []],
        probe_error=str(d.get("probe_error") or ""),
    )


def list_subdirs(folder: str, limit: int = 50) -> List[str]:
    """
    列出文件夹**当前层**的子文件夹名（用于提醒用户"这里还有更深的层"）。

    刻意排除输出目录 vsOutput —— 它是本工具自己生成的，
    只要处理过一次就会存在，算进来会让每个路径都误报。

    limit 只是防御性的上限（目录下几百个子文件夹时没必要全记下来）。
    """
    names: List[str] = []
    try:
        entries = os.scandir(folder)
    except OSError:
        return names

    with entries:
        for entry in entries:
            try:
                if entry.name == config.OUTPUT_DIR_NAME:
                    continue
                if not entry.is_dir():
                    continue
            except OSError:
                continue
            names.append(entry.name)
            if len(names) >= limit:
                break

    names.sort(key=str.lower)
    return names


def quick_count(folder: str) -> Tuple[int, int]:
    """
    只数视频文件个数和总大小，**不探测内容**。

    和 list_videos 一样只看当前层，但连文件名过滤都用 scandir 边遍历边判，
    不 stat 非视频文件。一个几百个文件的目录也就几毫秒 —— 界面上每次
    刷新都要调它，不能跑 ffprobe。

    返回 (文件数, 总字节数)。目录读不了时返回 (0, 0)。
    """
    count = 0
    total = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    if not entry.is_file():
                        continue
                    if not is_video_file(entry.name):
                        continue
                    total += entry.stat().st_size
                    count += 1
                except OSError:
                    continue
    except OSError:
        return 0, 0
    return count, total


def list_videos(folder: str) -> List[str]:
    """
    列出文件夹**当前层**的视频文件（不进子目录）。

    只取当前层的文件，子目录（包括输出目录 vsOutput）天然不会被列进来，
    所以成品不会被再压一遍。
    """
    results: List[str] = []
    try:
        entries = os.scandir(folder)
    except OSError:
        return results

    with entries:
        for entry in entries:
            try:
                if not entry.is_file():
                    continue
            except OSError:
                continue
            if is_video_file(entry.name):
                results.append(entry.path)

    results.sort(key=lambda p: os.path.basename(p).lower())
    return results

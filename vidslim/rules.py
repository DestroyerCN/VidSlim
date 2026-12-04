# -*- coding: utf-8 -*-
"""
决策规则：纯函数，不碰 IO，便于单独验证。

三条规则：
  1. 分辨率 —— 短边对齐 1080，只在源更大时缩；宽度对齐 16 像素块
  2. 帧率   —— 封顶 30，**反复对半减**（保证丢帧均匀），原本 ≤30 的不动
  3. 跳过   —— 源体积 ≤ 采样实测目标体积 × 1.15 → 认为已经够瘦
"""

from dataclasses import dataclass
from typing import Any, Optional, Tuple

from . import config, presets
from .probe import MediaInfo, VideoStream


def align_to(value: int, block: int = config.WIDTH_ALIGN) -> int:
    """对齐到最近的 block 倍数（四舍五入）。"""
    if block <= 1:
        return int(value)
    return int(round(value / block) * block)


def _align_up(value: int, block: int = 2) -> int:
    """向上取整到 block 倍数（保证宽高都是偶数，4:2:0 编码要求）。"""
    return int((value + block - 1) // block * block)


@dataclass
class ResolutionPlan:
    """分辨率决策结果。"""

    width: int
    height: int
    changed: bool          # 是否需要缩放
    reason: str = ""
    # 源的显示尺寸（考虑 SAR 与旋转后）
    source_display_w: int = 0
    source_display_h: int = 0
    # 源的存储尺寸（写进文件的实际像素数）
    source_coded_w: int = 0
    source_coded_h: int = 0
    # 是否为非方形像素源
    nonsquare: bool = False

    @property
    def desc(self) -> str:
        """描述用**存储尺寸**：用户看到的是文件里真实的像素数。"""
        src = f"{self.source_coded_w}x{self.source_coded_h}"
        dst = f"{self.width}x{self.height}"
        if not self.changed:
            return f"{src}（保持）"
        if not self.nonsquare and (self.width, self.height) == (
                self.source_display_w, self.source_display_h):
            # 尺寸换算后其实没变（只是像素转方），不显示箭头避免误导
            return f"{src}（保持）"
        return f"{src} → {dst}"

    @property
    def detail(self) -> str:
        """带原因的详细说明。"""
        if self.nonsquare:
            return (f"非方形像素 → 方形像素（显示 "
                    f"{self.source_display_w}x{self.source_display_h} 不变）")
        return self.reason


def plan_resolution(video: VideoStream, rule: Any = None) -> ResolutionPlan:
    """
    计算目标分辨率。

    规则：
      - 以**显示尺寸**为准（已消除非方形像素、已应用旋转）
      - 短边（横屏是高度、竖屏是宽度）> 目标 → 缩到目标，长边按比例算并对齐 16
      - 短边 ≤ 目标 → 不缩放（只降不升）
      - 输出统一方形像素（SAR 1:1），所以非方形像素源即使不缩尺寸也要重采样

    rule 不传就用默认规则（参数全部来自 config.py）。
    """
    rule = rule or presets.default_rule()
    coded_w, coded_h = video.coded_width, video.coded_height
    dw, dh = video.display_width, video.display_height
    if dw <= 0 or dh <= 0:
        return ResolutionPlan(0, 0, False, "无法确定分辨率",
                              dw, dh, coded_w, coded_h)

    short = min(dw, dh)
    target_short = int(rule.short_side or 0)

    if not target_short:
        # 规则选了"保持原分辨率"：尺寸一律不动（非方形像素仍然要转方）
        tw, th = dw, dh
        reason = "规则要求保持原分辨率"
    elif short <= target_short:
        # 只降不升：尺寸不变
        tw, th = dw, dh
        if short == target_short:
            reason = f"短边已是 {target_short}"
        else:
            reason = f"短边 {short} ≤ {target_short}，不放大"
    else:
        scale = target_short / short
        if dw >= dh:
            # 横屏：短边是高度
            th = target_short
            tw = align_to(int(round(dw * scale)))
        else:
            # 竖屏：短边是宽度
            tw = target_short
            th = align_to(int(round(dh * scale)))
        reason = f"短边 {short} → {target_short}"

    # 宽高必须是偶数（4:2:0 编码要求）
    tw, th = _align_up(tw), _align_up(th)

    sar_is_square = video.sample_aspect == (1, 1)

    # 需要缩放的条件：尺寸变了，或者像素不是方形（要转成方形像素）
    changed = (tw, th) != (coded_w, coded_h) or not sar_is_square

    if not sar_is_square and (not target_short or short <= target_short):
        reason = (f"源为非方形像素 SAR {video.sample_aspect[0]}:"
                  f"{video.sample_aspect[1]}，转为方形像素")

    return ResolutionPlan(tw, th, changed, reason, dw, dh,
                          coded_w, coded_h, not sar_is_square)


@dataclass
class FpsPlan:
    """帧率决策结果。"""

    fps: Optional[float]     # None = 不处理帧率
    source_fps: float = 0.0
    was_vfr: bool = False

    @property
    def changed(self) -> bool:
        return self.fps is not None

    @property
    def desc(self) -> str:
        src = _fmt_fps(self.source_fps)
        if self.fps is None:
            return f"{src}（不动）" + ("（VFR 转固定）" if self.was_vfr else "")
        return f"{src} → {_fmt_fps(self.fps)}"


def _fmt_fps(value: float) -> str:
    if value <= 0:
        return "?"
    if abs(value - round(value)) < 0.001:
        return str(int(round(value)))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def plan_fps(video: VideoStream, rule: Any = None) -> FpsPlan:
    """
    计算目标帧率。

    规则：反复对半减直到 ≤ 上限。
      60 → 30   59.94 → 29.97   50 → 25   48 → 24
      120 → 60 → 30   100 → 50 → 25
      30 / 29.97 / 25 / 24 / 23.976 → 不动（本来就 ≤30）

    只有整数倍减半才能保证丢帧均匀 —— 硬砍到 30 会让 50fps 素材出现顿挫。
    规则里 fps_cap = 0 表示"保持原帧率"（此时只把 VFR 转成固定帧率）。
    """
    rule = rule or presets.default_rule()
    cap = float(rule.fps_cap or 0.0)

    fps = video.fps or 0.0
    avg = video.avg_fps or fps

    # 判定 VFR：标称帧率与平均帧率差异超过 5%
    was_vfr = False
    if fps > 0 and avg > 0:
        was_vfr = abs(fps - avg) / max(fps, avg) > 0.05

    if fps <= 0:
        return FpsPlan(None, fps, was_vfr)

    # 已经不超过上限（留 0.01 容差，避免浮点误差把 30 判成 >30）
    # cap = 0 时永不进入减半分支
    if not cap or fps <= cap + 0.01:
        # VFR 源需要强制转成固定帧率，否则 MP4 里时间戳会乱
        if was_vfr and avg > 0:
            return FpsPlan(_normalize_fps(avg), fps, True)
        return FpsPlan(None, fps, was_vfr)

    target = fps
    while target > cap + 0.01:
        target /= 2.0

    return FpsPlan(_normalize_fps(target), fps, was_vfr)


def _normalize_fps(value: float) -> float:
    """把 29.97002997... 这类浮点结果规整成常见帧率值。"""
    common = (23.976, 24.0, 25.0, 29.97, 30.0, 48.0, 50.0, 59.94, 60.0)
    for candidate in common:
        if abs(value - candidate) < 0.02:
            return candidate
    return round(value, 3)


@dataclass
class SkipDecision:
    """跳过判断结果。"""

    skip: bool
    reason: str = ""
    source_size: int = 0
    estimated_size: int = 0

    @property
    def saving_ratio(self) -> float:
        """预计节省比例（0~1）。"""
        if self.source_size <= 0 or self.estimated_size <= 0:
            return 0.0
        saved = self.source_size - self.estimated_size
        return max(0.0, saved / self.source_size) if saved > 0 else 0.0

    @property
    def desc(self) -> str:
        if self.estimated_size <= 0:
            return "采样无结果"
        return (f"预计 {_gb(self.estimated_size)}，"
                f"省 {self.saving_ratio * 100:.0f}%")


def _gb(size: int) -> str:
    return f"{size / (1024 ** 3):.2f} GB"


def decide_skip(info: MediaInfo, estimated_size: int,
                rule: Any = None) -> SkipDecision:
    """
    判断是否值得压缩。

    estimated_size 是采样实测推算出的压后体积（字节）。
    规则：源 ≤ 目标 × 系数 → 跳过。即便只省一点点，也不值得走完整流程
    （重编码会带来画质损失，省不下空间就纯亏）。

    系数来自规则（默认 1.15 = 省不到 13% 就不压）。
    """
    rule = rule or presets.default_rule()
    factor = float(rule.skip_factor)

    if estimated_size <= 0:
        # 采样没结果：保守地按"需要压缩"处理，让编码阶段去兜底
        return SkipDecision(False, "采样无结果，照常处理", info.size, 0)

    threshold = estimated_size * factor
    if info.size <= threshold:
        return SkipDecision(
            True,
            f"已够瘦（当前 {info.gb_per_hour:.2f} GB/小时 ≤ "
            f"压后预计 {estimated_size / (1024 ** 3) / max(info.duration_hours, 1e-6):.2f} GB/小时 × "
            f"{factor:g}）",
            info.size, estimated_size,
        )

    return SkipDecision(False, "值得压缩", info.size, estimated_size)


@dataclass
class Plan:
    """一个文件的完整处理方案。"""

    info: MediaInfo
    resolution: ResolutionPlan
    fps: FpsPlan
    skip: SkipDecision
    copy_audio: bool = False
    # 目标声道数：0 = 不加 -ac（保持源声道）
    audio_channels: int = 2
    audio_bitrate: str = config.AUDIO_BITRATE
    # 字幕处理方式（mov_text / burn / drop）
    subtitle_mode: str = config.SUBTITLE_MODE
    # 生成这个方案的规则（encoder 读它拿 cq / preset / 音频 / 字幕）
    rule: Any = None
    # 生成这个方案时用的编码格式（av1 / hevc / h264）与软硬解偏好，
    # 都来自规则（2026-11-29 起编码器归压缩规则）。
    # 单独存一份是给报告/日志用的：报告再看时规则可能已经被改过。
    encoder: str = ""
    encoder_mode: str = "auto"

    @property
    def will_encode(self) -> bool:
        return not self.skip.skip

    @property
    def target_size_hint(self) -> int:
        return self.skip.estimated_size


# --------------------------------------------------------------------------
# 粗算预估 —— 分级采样的第一道筛子（零成本，不跑 ffmpeg）
# --------------------------------------------------------------------------

# 编码代次系数：达到**同等画质**所需码率，以 H.264 为 1.0 基准。
# 数值越低 = 编码效率越高。用来把源码率折算成目标编码器下的码率。
CODEC_GENERATION = {
    "h264": 1.00, "avc": 1.00,
    "hevc": 0.72, "h265": 0.72,
    "av1": 0.52, "av01": 0.52,
    "vp9": 0.75, "vp8": 1.35,
    "mpeg4": 1.60, "msmpeg4v3": 1.75, "divx": 1.65,
    "mpeg2video": 2.20, "mpeg1video": 2.60,
    "vc1": 1.45, "wmv3": 1.45,
    "rv40": 1.70, "rv30": 1.90,
    "theora": 1.85,
}
# 未知编码：按"比 H.264 更老"保守处理（这样算出的预估值偏大 → 偏保守）
DEFAULT_GENERATION = 1.30
# 目标编码器 av1_nvenc（与 config.ENCODER_PROFILES["av1"] 对应）
TARGET_GENERATION = 0.52

# 容器与索引开销（moov、帧头等），小文件上占比更明显
CONTAINER_OVERHEAD = 1.01


def _codec_generation(codec: str) -> float:
    return CODEC_GENERATION.get((codec or "").lower(), DEFAULT_GENERATION)


def _target_generation(encoder: Optional[str] = None) -> float:
    """
    目标编码器的"代次系数"（同等画质所需码率，H.264 = 1.0）。

    ⚠️ 这个值必须跟着规则里的编码器走：HEVC 是 0.72、AV1 是 0.52。
    写死在 0.52 的话，用户切到 HEVC 后粗算会把体积低估 28%，
    粗筛就会把本该跳过的文件判成"值得压"。
    """
    return CODEC_GENERATION.get(encoder or "av1", TARGET_GENERATION)


def _bps(text: Any, default: float = 0.0) -> float:
    """把 "192k" 这类写法换算成 bps。"""
    try:
        return float(str(text).rstrip("kK")) * 1000.0
    except (ValueError, TypeError):
        return default


def _target_audio_bps(info: MediaInfo, rule: Any = None) -> float:
    """
    目标音频码率（与 build_plan 用同一套逻辑，粗算才不会和实测打架）。

    三种情况：没音轨 = 0；单声道固定 96k；其余按规则里的码率。
    "始终复制"按源码率算（不重编码，体积不变）。
    """
    if not info.audios:
        return 0.0
    first = info.audios[0]
    if rule is not None and rule.audio_bitrate == "copy":
        return float(first.bit_rate or 128_000)
    if first.is_mono:
        return _bps(config.AUDIO_BITRATE_MONO, 96_000.0)
    if rule is not None:
        return _bps(rule.audio_bitrate, 192_000.0)
    return 192_000.0


def coarse_estimate(info: MediaInfo, rule: Any = None,
                    encoder: Optional[str] = None) -> Optional[int]:
    """
    零成本粗估压后体积（字节）。**只依赖探测结果，不跑 ffmpeg。**

    公式：
        目标码率 = 源视频码率 × (目标像素率/源像素率)^0.75 × (目标代次/源代次)
        预估体积 = (目标视频码率 + 目标音频码率) × 时长 / 8 × 容器开销

    实测（9 个真实文件，与精采 3 段对照）：平均偏差 10.4%，最大 21%。
    所以它只能用来做"一眼就能定"的粗筛，不能替代精细采样 —— 见
    config.COARSE_BAND_HIGH / COARSE_BAND_LOW。

    返回 None = 算不准（缺关键字段），调用方应回退到精细采样。
    """
    rule = rule or presets.default_rule()
    video = info.video
    if video is None or info.size <= 0 or info.duration <= 0:
        return None

    fps = video.fps or video.avg_fps
    if not fps or fps <= 0:
        return None

    res = plan_resolution(video, rule)
    if res.width <= 0 or res.height <= 0:
        return None

    src_w = video.coded_width or video.width
    src_h = video.coded_height or video.height
    if src_w <= 0 or src_h <= 0:
        return None

    # 源视频码率：优先用流级报告值，否则从总码率里扣掉音频
    src_vbr = float(video.bit_rate or 0)
    if src_vbr <= 0:
        total_bps = info.size * 8 / info.duration
        audio_bps = sum(float(a.bit_rate or 128_000) for a in info.audios)
        src_vbr = max(0.0, total_bps - audio_bps)
    if src_vbr <= 0:
        return None

    fps_plan = plan_fps(video, rule)
    tgt_fps = fps_plan.fps or fps

    src_pix_rate = src_w * src_h * fps
    tgt_pix_rate = res.width * res.height * tgt_fps
    if src_pix_rate <= 0 or tgt_pix_rate <= 0:
        return None

    pix_ratio = tgt_pix_rate / src_pix_rate
    gen_ratio = _target_generation(encoder) / _codec_generation(video.codec)

    tgt_vbr = src_vbr * (pix_ratio ** config.COARSE_PIXEL_EXPONENT) * gen_ratio

    total = (tgt_vbr + _target_audio_bps(info, rule)) * info.duration / 8 * CONTAINER_OVERHEAD
    return int(total)


def coarse_saving_ratio(info: MediaInfo, estimated: int) -> Optional[float]:
    """粗算的预测节省率（0~1）。用于判断落在哪个分支。"""
    if info.size <= 0 or estimated <= 0:
        return None
    return (info.size - estimated) / info.size


def build_plan(info: MediaInfo, estimated_size: int = 0,
               rule: Any = None, encoder: Optional[str] = None) -> Plan:
    """根据探测结果与采样预估，生成完整处理方案。"""
    rule = rule or presets.default_rule()

    if info.video is None:
        empty_res = ResolutionPlan(0, 0, False, "无视频流", 0, 0)
        return Plan(info, empty_res, FpsPlan(None, 0, False),
                    SkipDecision(True, "无视频流，无法处理", info.size, 0),
                    rule=rule, encoder=encoder or rule.encoder,
                    encoder_mode=rule.encoder_mode)

    resolution = plan_resolution(info.video, rule)
    fps_plan = plan_fps(info.video, rule)

    # 音频：只留第一条音轨。
    # channels 存的是"要不要下混"：0 = 不加 -ac（保持源声道）。
    copy_audio = False
    channels = 0
    bitrate = rule.audio_bitrate

    if info.audios:
        first = info.audios[0]
        target_bps = _bps(rule.audio_bitrate, 192_000.0)
        src_bps = float(first.bit_rate or 0)

        if rule.audio_bitrate == "copy":
            # 用户明确要求"始终复制"：完全不碰音轨
            copy_audio = True
            bitrate = config.AUDIO_BITRATE
        elif (first.should_copy()
              and not first.is_multichannel
              and src_bps <= target_bps * 1.08):
            # 源已是 AAC 且不比目标码率高：直接复制，避免二次损失。
            # 注意要跟规则里的目标码率比 —— 用户选了 96k 就该真压到 96k，
            # 不能因为源是 192k AAC 就顺手复制过去（那等于没压）。
            copy_audio = True
            bitrate = config.AUDIO_BITRATE
        elif first.is_mono:
            # 单声道保持单声道（加 -ac 2 会把音轨体积翻倍，纯亏）
            channels = 0
            bitrate = config.AUDIO_BITRATE_MONO
        elif first.is_multichannel and rule.audio_channels == "stereo":
            channels = config.AUDIO_STEREO_CHANNELS
        else:
            channels = 0

    skip = decide_skip(info, estimated_size, rule)

    return Plan(
        info=info,
        resolution=resolution,
        fps=fps_plan,
        skip=skip,
        copy_audio=copy_audio,
        audio_channels=channels,
        audio_bitrate=bitrate,
        subtitle_mode=rule.subtitle,
        rule=rule,
        encoder=encoder or rule.encoder,
        encoder_mode=rule.encoder_mode,
    )

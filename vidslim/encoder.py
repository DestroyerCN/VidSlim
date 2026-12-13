# -*- coding: utf-8 -*-
"""
编码命令构造与执行。

这里是最容易出错的地方，几个关键约束：

  - **`-filter:v:0` 而不是 `-vf`** —— `-vf` 会作用于所有输出视频流，
    封面（mjpeg）流会被一并滤镜化，导致 `-c:v:1 copy` 失败
  - **`-fps_mode passthrough`** —— 绝不出现 `-r`，否则帧数/帧率会被强制改写
  - **滤镜链顺序 `bwdif → fps → scale → setsar`** —— 先丢帧再缩放更省算力
  - **`-progress pipe:1`** —— 进度走 stdout，比解析 stderr 的进度行可靠
  - **stderr 重定向到临时文件** —— 同时读两个管道会死锁
  - 输出**先写到临时文件**，校验通过才改名；失败直接删，不留残骸
"""

import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import config, ffmpeg, logger, presets, procstat
from .ffmpeg import NO_WINDOW, decode_output, run, FFmpegError
from .probe import MediaInfo, SubtitleStream
from .rules import Plan, _fmt_fps

TEMP_PREFIX = ".vidslim_tmp_"

# tune 参数支持情况缓存（不同编码器/版本不一定支持）
_TUNE_SUPPORT: Dict[str, bool] = {}


# --------------------------------------------------------------------------
# 命令构造
# --------------------------------------------------------------------------

@dataclass
class EncodeCommand:
    args: List[str]
    output: str
    filter_chain: str = ""
    notes: List[str] = field(default_factory=list)

    def readable(self) -> str:
        """给人看的命令（仅用于日志与排错）。"""
        parts = []
        for a in self.args:
            parts.append(f'"{a}"' if " " in a else a)
        return " ".join(parts)


# --------------------------------------------------------------------------
# 编码器能力表
# --------------------------------------------------------------------------
#
# 这张表回答一个问题：**这个编码器该怎么给参数**。
# 原来代码里是 `is_hw = codec.endswith("_nvenc")` 一刀切，
# 把"硬件编码"和"NVENC"划了等号 —— 接入 AMD / Intel 之后这个假设不成立
# （hevc_amf、av1_qsv 是硬件编码，但不以 _nvenc 结尾），会被误判成软件编码，
# 然后收到 -crf 参数，ffmpeg 直接报错。
#
# 改为按厂家声明：每家一套质量参数与速度档映射，build_command 查表拼装。
#
# 字段说明：
#   vendor     厂家（nvidia / amd / intel / sw），仅用于归类与日志
#   quality    质量参数的开关名。恒定质量是三家唯一的共同诉求，
#              但三家的旗子完全不同：NVENC 是 -cq，AMF 是 -qp，
#              QSV 是 -global_quality，软件编码是 -crf
#   quality_scale  质量参数的取值范围，用来把用户选的档位映射过去
#   preset     速度档。None 表示该编码器没有这个维度
#   tune       tune 取值白名单（NVENC 专属，其余为 None）
#
# ⚠️ AMD / Intel 两家的**质量取值尚未实机标定**（开发机只有 RTX 4070 Ti）。
#    当前取的是各家的常用保守值：AMF 的 qvbr_quality_level 与 x265 的 crf
#    语义接近（0-51，数值越小越清晰），QSV 的 global_quality 同理（0-51）。
#    等有实机再按 QUALITY_CQ_TABLE 同一套方法标定。
#
#    社区实测（2026-12-13 检索）给出的同画质参照，可作标定起点：
#      libx264 crf24 ≈ libx265 crf25 ≈ libsvtav1 crf30-34
#                    ≈ h264_qsv gq24 ≈ hevc_qsv gq23-24
#                    ≈ nvenc cq28-30 ≈ amf qp28
#    规律：同格式下 NVENC 的数值通常比 QSV 高 3-5；HEVC 比 H.264 可整体
#    抬 4-6 点；AV1 再抬 5-10 点。这些是社区经验值，各家 CQ 刻度并不严格
#    等价（NVENC 是 rate factor，QSV 是 ICQ，AMF 是 quantizer），
#    只适合当起点，不能当等价换算。
# AMF 的速度档。五档（重复 balanced）是为了让 p4 落在 balanced ——
# 映射公式是 round(lvl * (n-1))，四档时 p4 会落到 quality。
_AMF_PRESETS = ("speed", "balanced", "balanced", "quality", "high_quality")

ENCODER_CAPS: Dict[str, Dict[str, Any]] = {
    # ---- NVIDIA NVENC：-cq 0-51，preset p1-p7，支持 tune ----
    "av1_nvenc": {
        "vendor": "nvidia", "quality": "-cq", "quality_scale": (0, 51),
        "preset": True,
        "tunes": ("hq", "uhq", "ll", "ull", "lossless"),
    },
    "hevc_nvenc": {
        "vendor": "nvidia", "quality": "-cq", "quality_scale": (0, 51),
        "preset": True,
        "tunes": ("hq", "uhq", "ll", "ull", "lossless"),
    },
    "h264_nvenc": {
        "vendor": "nvidia", "quality": "-cq", "quality_scale": (0, 51),
        "preset": True,
        "tunes": ("hq", "ll", "ull", "lossless"),
    },

    # ---- AMD AMF：-rc qvbr + -qvbr_quality_level 0-51 ----
    # ⚠️ 不能用 -qp。
    # 本机 ffmpeg（2026-09-24 gyan build）的 *_amf 编码器**没有** -qp /
    # -qp_i / -qp_p 选项，传了会被静默忽略并打印
    #   "Codec AVOption qp ... has not been used for any stream"
    # —— 退出码仍是 0，所以从外面完全看不出来，实际用的是编码器默认画质，
    # 用户选五档等于没选（2026-12-13 对照 ffmpeg -h encoder=*_amf 查出来的，
    # 之前那版是凭 avcodec 文档写的 -qp，没在真的 ffmpeg 上核对过）。
    #
    # 正确做法是走 QVBR：-rc qvbr 打开质量优先模式，
    # -qvbr_quality_level 的取值正好是 0-51，与我们的质量刻度一一对应，
    # 不需要再换算。hqvbr 是它的高质量变体，留作以后调优。
    #
    # presets 用**四个**档（原来只有三个）：三家 AMF 都有 high_quality，
    # 而 quality 只是四档里的第三档 —— 只用三档的话，用户选 p7「最慢」
    # 也只到 quality，拿不到 AMF 自己的最高画质。实测枚举：
    #   hevc_amf: quality=0, balanced=5, speed=10, high_quality=15
    #   av1_amf : high_quality=0, quality=30, balanced=70, speed=100
    #   h264_amf: balanced=0, speed=1, quality=2, high_quality=3
    # 数值范围三家不同，但**名字→语义是一致的**（speed 最快、
    # high_quality 最好），ffmpeg 按名字查表，所以传名字没问题。
    #
    # ⚠️ 映射按 "round(lvl*(n-1))" 取整：四档时 p4（默认档）会落到
    # 索引 2 = quality，把默认行为从 balanced 推到 quality，等于悄悄
    # 改了 AMD 用户的默认设置。所以**重复 balanced** 凑成五档，
    # 让 p4 稳在中间的 balanced：
    #   p1 speed / p2 balanced / p3 balanced / p4 balanced
    #   p5 quality / p6 quality / p7 high_quality
    "av1_amf": {
        "vendor": "amd", "quality": "-qvbr_quality_level",
        "quality_scale": (0, 51),
        "extra_rc": ("-rc", "qvbr"),
        "preset": True,
        "presets": _AMF_PRESETS,
        "tunes": None,
    },
    "hevc_amf": {
        "vendor": "amd", "quality": "-qvbr_quality_level",
        "quality_scale": (0, 51),
        "extra_rc": ("-rc", "qvbr"),
        "preset": True,
        "presets": _AMF_PRESETS,
        "tunes": None,
    },
    "h264_amf": {
        "vendor": "amd", "quality": "-qvbr_quality_level",
        "quality_scale": (0, 51),
        "extra_rc": ("-rc", "qvbr"),
        "preset": True,
        "presets": _AMF_PRESETS,
        "tunes": None,
    },

    # ---- Intel QSV：-global_quality 0-51，-preset 七档 ----
    # preset 取值：veryfast / faster / fast / medium / slow / slower / veryslow
    "av1_qsv": {
        "vendor": "intel", "quality": "-global_quality",
        "quality_scale": (0, 51),
        "preset": True, "presets": ("veryfast", "fast", "medium",
                                     "slow", "veryslow"),
        "tunes": None,
    },
    "hevc_qsv": {
        "vendor": "intel", "quality": "-global_quality",
        "quality_scale": (0, 51),
        "preset": True, "presets": ("veryfast", "fast", "medium",
                                     "slow", "veryslow"),
        "tunes": None,
    },
    "h264_qsv": {
        "vendor": "intel", "quality": "-global_quality",
        "quality_scale": (0, 51),
        "preset": True, "presets": ("veryfast", "fast", "medium",
                                     "slow", "veryslow"),
        "tunes": None,
    },

    # ---- 软件编码：-crf，preset 体系各家不同 ----
    # 软件 AV1。注意 quality_offset —— 它的刻度不能按比例拉伸，
    # 只搬偏移。见 _quality_value() 的注释。
    # 偏移取 6：社区同画质参照 libsvtav1 crf30-34 ≈ nvenc cq28-30，
    # 我们 av1 的 high 档是 cq28 → 34，正好落在 SVT-AV1 的推荐区间中部。
    "libsvtav1": {
        "vendor": "sw", "quality": "-crf", "quality_scale": (0, 63),
        "quality_offset": 6,
        "preset": True, "presets": tuple(str(i) for i in range(0, 14)),
        "tunes": None,
    },
    "libx265": {
        "vendor": "sw", "quality": "-crf", "quality_scale": (0, 51),
        "preset": True,
        "presets": ("ultrafast", "superfast", "veryfast", "faster", "fast",
                    "medium", "slow", "slower", "veryslow"),
        "tunes": None,
    },
    "libx264": {
        "vendor": "sw", "quality": "-crf", "quality_scale": (0, 51),
        "preset": True,
        "presets": ("ultrafast", "superfast", "veryfast", "faster", "fast",
                    "medium", "slow", "slower", "veryslow"),
        "tunes": None,
    },
}


def encoder_vendor(codec: str) -> str:
    """
    这个编码器属于哪家。认不出来当软件编码处理。

    替代原来 `codec.endswith("_nvenc")` 的二分判断 —— 那个写法把
    "硬件编码"和"NVENC"划了等号，AMD / Intel 的硬件编码器会被误判。
    """
    cap = ENCODER_CAPS.get(codec)
    return cap["vendor"] if cap else "sw"


def is_hardware(codec: str) -> bool:
    """是不是硬件编码器（NVIDIA / AMD / Intel 任一）。"""
    return encoder_vendor(codec) in ("nvidia", "amd", "intel")


# 各硬件编码器实际接受的 -tune 值。规则里统一定义 uhq（最高画质），
# 但 h264_nvenc 只支持到 hq —— 直接传 uhq 会让 ffmpeg 报
# "Undefined constant or missing '(' in 'uhq'"，整条命令失败。
_HW_TUNES = {
    "av1_nvenc": ("hq", "uhq", "ll", "ull", "lossless"),
    "hevc_nvenc": ("hq", "uhq", "ll", "ull", "lossless"),
    "h264_nvenc": ("hq", "ll", "ull", "lossless"),
}


def _tune_for(codec: str, want: str) -> str:
    """
    取这个编码器能接受的 tune。

    规则里写的是 uhq（画质优先）。H.264 没有 uhq 这一档，退到 hq ——
    这是它自己的"最高画质"，不是降级成中档。
    """
    if not want:
        return ""
    allowed = _HW_TUNES.get(codec)
    if allowed is None:
        return want if _supports_tune(codec) else ""
    if want in allowed:
        return want
    # uhq 不在列表里时退到 hq（各编码器都有）
    return "hq" if "hq" in allowed else ""


def _preset_for(codec: str, hw_preset: str) -> str:
    """
    把规则里的速度档（NVENC 的 p1..p7）换算成目标编码器认的取值。

    规则里的 preset 是**以 NVENC 为基准**存的（历史原因：先做了 NVENC）。
    p1 最快、p7 最慢，p4 是均衡档。换算到其他家时保持"同样快慢"的语义：

      NVENC   p1 ---- p4 ---- p7
      AMF     speed -- balanced -- quality
      QSV     veryfast -- medium -- veryslow
      软件     ultrafast -- medium -- veryslow
      SVT-AV1 13（快）---- 8 ---- 4（慢）

    不换算的直接后果是 ffmpeg 报 Invalid preset —— 这条路根本跑不起来。
    """
    cap = ENCODER_CAPS.get(codec)
    if not cap or not cap.get("preset"):
        return ""

    vendor = cap["vendor"]

    # NVENC 自己：原样传
    if vendor == "nvidia":
        return hw_preset

    # 把 p1..p7 归一化成 0..1（0 最快，1 最慢、画质最好）
    lvl = 0.5
    if hw_preset and hw_preset[0] == "p" and hw_preset[1:].isdigit():
        n = int(hw_preset[1:])
        lvl = max(0.0, min(1.0, (n - 1) / 6.0))

    if vendor == "amd":
        # 三档：speed / balanced / quality
        options = cap["presets"]
        idx = round(lvl * (len(options) - 1))
        return options[idx]

    if vendor == "intel":
        # 五档：veryfast / fast / medium / slow / veryslow
        options = cap["presets"]
        idx = round(lvl * (len(options) - 1))
        return options[idx]

    # 软件编码
    if codec == "libsvtav1":
        # SVT-AV1：0 最慢最好，13 最快。和别的家**方向相反**
        return str(round(13 - lvl * 9))     # 13(快) ← 0.5 → 8 ← 1.0 → 4
    return "medium" if 0.25 <= lvl <= 0.75 else (
        "faster" if lvl < 0.25 else "slow")


def _quality_value(codec: str, cq: int) -> str:
    """
    把规则里的 CQ 值映射到目标编码器的取值范围。

    规则里的 cq 是**按 NVENC 的 0-51 标定**的。别的编码器量表不同
    （SVT-AV1 是 0-63），直接传会偏。

    ⚠️ 不能一律线性拉伸（2026-12-13 code review 的 A-7）。
    QUALITY_CQ_TABLE 里的 av1 是 23–51 —— 这是**在 NVENC 上挑的
    「肉眼还能看出差别」的区间**，不是 0–51 的百分比。把它按比例
    拉到 SVT-AV1 的 0–63 会得到 low=52、lowest=63：落在 SVT-AV1
    画质明显崩坏的区间。

    正确做法：只搬运「相对偏移」而不是「相对比例」。
    社区实测同画质参照是
        libsvtav1 crf30-34 ≈ libx264 crf24 ≈ nvenc cq28-30
    即 SVT-AV1 的刻度整体比 NVENC 高 5–8 点。所以对软件 AV1 用
    固定偏移 + 上限夹取，区间形状保持不变。
    """
    cap = ENCODER_CAPS.get(codec)
    if not cap:
        return str(cq)

    # 软件 AV1：偏移映射，不做比例拉伸
    offset = cap.get("quality_offset")
    if offset:
        lo, hi = cap["quality_scale"]
        # cq 本身已是 NVENC 刻度（0-51），加偏移后夹到目标区间
        return str(max(lo, min(hi, int(round(cq + offset)))))

    lo, hi = cap["quality_scale"]
    # 以 NVENC 的 0-51 为基准做线性映射（仅用于区间确实同构的编码器）
    ratio = max(0.0, min(1.0, cq / 51.0))
    return str(round(lo + ratio * (hi - lo)))


def _supports_tune(codec: str) -> bool:
    """检测编码器是否支持 -tune 参数。"""
    if codec in _TUNE_SUPPORT:
        return _TUNE_SUPPORT[codec]
    supported = False
    try:
        res = run([config.FFMPEG, "-hide_banner", "-h", f"encoder={codec}"],
                  timeout=60, check=False)
        supported = "-tune" in res.stdout
    except (OSError, subprocess.TimeoutExpired):
        supported = False
    _TUNE_SUPPORT[codec] = supported
    return supported


def _video_filter(info: MediaInfo, plan: Plan) -> str:
    """
    构造视频滤镜链。

    顺序有讲究：
      1. bwdif     去隔行（mode=send_frame 保证帧数不变）
      2. fps       改帧率（在缩放之前，省掉对将被丢弃帧的缩放开销）
      3. scale     缩放到目标分辨率
      4. setsar=1  统一方形像素
    """
    video = info.video
    if video is None:
        return ""

    parts: List[str] = []

    if video.interlaced:
        # send_frame：每个输入帧输出一个帧，帧数不变
        parts.append("bwdif=mode=send_frame")

    if plan.fps.changed and plan.fps.fps:
        parts.append(f"fps={_fmt_fps(plan.fps.fps)}")

    if plan.resolution.changed:
        parts.append(f"scale={plan.resolution.width}:{plan.resolution.height}")
        parts.append("setsar=1")

    return ",".join(parts)


def _select_subtitle(info: MediaInfo,
                     mode: str = "mov_text") -> Optional[SubtitleStream]:
    """
    选择要保留的字幕流。

    只选**文本**字幕（能转 mov_text）。位图字幕（PGS/VOBSUB）无法转文本，
    在 MP4 里也放不下，只能丢弃 —— 由调用方在报告里标注。
    mode = "drop" 时一律不选（用户选的"不要字幕"）。
    """
    if mode != "mov_text":
        return None
    for sub in info.subtitles:
        if not sub.is_bitmap:
            return sub
    return None


def build_command(
    info: MediaInfo,
    plan: Plan,
    output: str,
    include_subs: bool = True,
    include_cover: bool = True,
    sample: Optional[Tuple[float, float]] = None,
) -> EncodeCommand:
    """
    构造一条 ffmpeg 编码命令。

    sample=(起始秒, 时长秒) 时只编一小段（用于采样预估），
    此时不映射字幕与封面（不影响码率估算，且更快）。
    """
    video = info.video
    if video is None:
        raise ValueError("没有视频流，无法编码")

    # 采样只关心码率：字幕流不受 -t 限制会被整条写入（实测拖慢 10 倍），
    # 封面也无意义，一并关掉
    if sample is not None:
        include_subs = False
        include_cover = False

    # 编码参数全部来自规则（2026-11-29 起编码器也归规则）。
    # 具体用哪个编码器由「格式 + 软硬解偏好」解析而来：
    # 硬件编码快一个数量级，软件编码在同样 CQ 下体积略小。
    rule = plan.rule or presets.default_rule()
    resolved = plan.encoder or rule.encoder or presets.fallback_encoder()
    mode = plan.encoder_mode or getattr(rule, "encoder_mode", "auto")
    codec = resolve_codec(resolved, mode)
    if not codec:
        # 不要静默换一个能用的：那样用户以为设置在生效，实际格式已经变了。
        raise ValueError(
            f"这台机器没有可用的 {resolved.upper()} 编码器"
            f"（编码方式：{mode}）")
    is_hw = is_hardware(codec)
    notes: List[str] = []

    args: List[str] = [
        config.FFMPEG,
        "-hide_banner",
        "-loglevel", "error",
        "-nostdin",
        "-y",
        "-progress", "pipe:1",
        "-nostats",
    ]

    # ---------- 输入 ----------
    if sample is not None:
        start, duration = sample
        # -ss / -t 放在 -i 前 = 输入侧快速跳转（不精确但快，足够估码率）
        #
        # 注意：start 为 0 时**绝不能加 -ss 0** —— 实测发现
        # `-ss 0 -t <文件全长>` 会输出 0 帧（退出码却是 0，很隐蔽）。
        # 不 seek 本来也更快，所以直接省掉。
        if start > 0.05:
            args += ["-ss", f"{start:.3f}"]
        args += ["-t", f"{duration:.3f}", "-i", info.path]
    else:
        args += ["-i", info.path]

    # ---------- 流映射 ----------
    args += ["-map", "0:v:0"]                       # 主视频

    if info.audios:
        args += ["-map", "0:a:0"]                   # 第一条音轨
    else:
        notes.append("源无音轨")

    subtitle = (_select_subtitle(info, plan.subtitle_mode)
                if include_subs else None)
    if subtitle is not None:
        args += ["-map", f"0:s:{subtitle.rel_index}"]
    elif include_subs and info.subtitles:
        notes.append("仅有位图字幕，无法转为 MP4 文本字幕，已丢弃")

    cover = info.cover if (include_cover and info.cover is not None) else None
    if cover is not None:
        args += ["-map", f"0:v:{cover.rel_index}"]  # 封面（输出中的 v:1）

    # ---------- 视频滤镜 ----------
    chain = _video_filter(info, plan)
    if chain:
        # 必须用 -filter:v:0（而非 -vf），否则封面流也会被滤镜处理
        args += ["-filter:v:0", chain]

    # ---------- 视频编码 ----------
    # 查表拼装，不再按"硬件/软件"二分 —— 四家的质量旗子与速度档
    # 各不相同（见 ENCODER_CAPS），二分写法接不下 AMD / Intel。
    args += ["-c:v:0", codec]

    caps = ENCODER_CAPS.get(codec) or {}
    quality_flag = caps.get("quality") or config.CQ_PARAM
    # 有些编码器的质量参数**必须配合码率控制模式**才生效
    # （AMF 的 -qvbr_quality_level 要配 -rc qvbr，单独给不起作用）
    extra_rc = caps.get("extra_rc")
    if extra_rc:
        args += list(extra_rc)
    args += [quality_flag, _quality_value(codec, rule.cq(resolved))]

    preset = _preset_for(codec, rule.preset)
    if preset:
        args += ["-preset", preset]

    # tune 是 NVENC 专属，其余家在表里留空，自然跳过
    if caps.get("tunes") is not None:
        tune = _tune_for(codec, rule.tune)
        if tune:
            args += ["-tune", tune]

    args += ["-fps_mode", "passthrough"]            # 不改时间戳，绝不加 -r

    # ---------- 音频 ----------
    if info.audios:
        first_audio = info.audios[0]
        if plan.copy_audio:
            args += ["-c:a:0", "copy"]
            notes.append("音频直接复制（已是 AAC 且够瘦）")
        else:
            args += ["-c:a:0", config.AUDIO_CODEC, "-b:a:0", plan.audio_bitrate]
            if plan.audio_channels and (first_audio.channels or 0) != plan.audio_channels:
                args += ["-ac", str(plan.audio_channels)]
                notes.append(f"音频 {first_audio.channels}ch 下混成立体声")
            elif first_audio.is_mono:
                notes.append("单声道保持单声道")

    # ---------- 字幕 ----------
    if subtitle is not None:
        args += ["-c:s:0", "mov_text"]
        notes.append(f"字幕 {subtitle.codec} → mov_text")

    # ---------- 封面：原样复制，标记为 attached_pic ----------
    if cover is not None:
        args += ["-c:v:1", "copy", "-disposition:v:1", "attached_pic"]
        notes.append("封面原样保留")

    # ---------- 输出 ----------
    args += [
        "-map_metadata", "0",
        "-movflags", "+faststart",
        "-max_muxing_queue_size", "4096",
        output,
    ]

    return EncodeCommand(args=args, output=output,
                         filter_chain=chain, notes=notes)


# --------------------------------------------------------------------------
# 执行
# --------------------------------------------------------------------------

@dataclass
class EncodeResult:
    ok: bool = False
    output: str = ""
    frames: int = 0
    elapsed: float = 0.0
    speed: float = 0.0        # 相对实时的倍数
    size: int = 0
    error: str = ""
    cancelled: bool = False
    log: str = ""
    returncode: Optional[int] = None


def _drain(stream, sink: List[bytes]) -> None:
    """把子进程的 stderr 读到内存，避免管道缓冲区写满导致进程卡死。"""
    try:
        for chunk in iter(lambda: stream.readline(), b""):
            sink.append(chunk)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except (OSError, ValueError):
            pass


def _parse_progress_line(line: str) -> Optional[Tuple[str, str]]:
    if "=" not in line:
        return None
    key, _, value = line.partition("=")
    return key.strip(), value.strip()


def run_encode(
    cmd: EncodeCommand,
    total_duration: float = 0.0,
    progress_cb: Optional[Callable[[float, Dict[str, float]], None]] = None,
    cancel_evt=None,
) -> EncodeResult:
    """
    执行编码命令。

    progress_cb(完成比例, 状态字典) 会被周期性调用。
    cancel_evt 是 threading.Event；置位后立即终止 ffmpeg
    （调用方负责清理不完整的输出文件）。
    """
    started = time.monotonic()
    result = EncodeResult(output=cmd.output)

    frames = 0
    out_seconds = 0.0
    speed = 0.0

    # stderr 必须由独立线程读走：stdout/stderr 都用管道时，
    # 只读其中一个会让另一个的缓冲区满掉，进程卡死（经典死锁）。
    # 注意不能用临时文件当 stderr —— Windows 下句柄继承会随机报 WinError 32。
    err_chunks: List[bytes] = []
    err_thread: Optional[threading.Thread] = None

    try:
        try:
            proc = subprocess.Popen(
                cmd.args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
        except OSError as exc:
            result.error = f"无法启动 ffmpeg：{exc}"
            result.elapsed = time.monotonic() - started
            return result

        # 登记 PID：底部硬件占用只算本程序自己起的 ffmpeg，不算整机
        procstat.track(proc.pid)

        if proc.stderr is not None:
            err_thread = threading.Thread(
                target=_drain, args=(proc.stderr, err_chunks), daemon=True)
            err_thread.start()

        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                if cancel_evt is not None and cancel_evt.is_set():
                    _kill(proc)
                    result.cancelled = True
                    break

                line = decode_output(raw).strip()
                parsed = _parse_progress_line(line)
                if not parsed:
                    continue
                key, value = parsed

                if key == "frame":
                    try:
                        frames = int(value)
                    except ValueError:
                        pass
                elif key in ("out_time_us", "out_time_ms"):
                    # 注意：两者单位都是微秒（ffmpeg 的历史命名问题）
                    try:
                        out_seconds = int(value) / 1_000_000.0
                    except ValueError:
                        pass
                elif key == "speed":
                    try:
                        speed = float(value.rstrip("x"))
                    except ValueError:
                        pass
                elif key == "progress":
                    if progress_cb and total_duration > 0:
                        frac = min(1.0, max(0.0, out_seconds / total_duration))
                        progress_cb(frac, {
                            "frame": frames,
                            "out_time": out_seconds,
                            "speed": speed,
                            "elapsed": time.monotonic() - started,
                        })

            proc.wait()
        finally:
            if proc.stdout is not None:
                proc.stdout.close()

        if err_thread is not None:
            err_thread.join(timeout=10.0)

        result.frames = frames
        result.speed = speed
        result.elapsed = time.monotonic() - started

        if result.cancelled:
            result.error = "任务已取消"
            return result

        stderr_text = decode_output(b"".join(err_chunks))
        result.log = stderr_text

        if proc.returncode != 0:
            result.returncode = proc.returncode
            tail_lines = stderr_text.strip().splitlines()[-6:]
            tail = "\n".join(tail_lines)
            result.error = f"ffmpeg 退出码 {proc.returncode}" + (f"：{tail}" if tail else "")

            # 崩溃场景必须有现场：退出码翻译 + ffmpeg 最后几行输出。
            # 0xC0000005 这类码是硬崩溃，stderr 常常是空的，
            # 只有退出码能说明问题。
            try:
                from . import logger
                logger.error(
                    "ffmpeg 执行失败",
                    code=proc.returncode,
                    hint=logger.explain_exit_code(proc.returncode),
                    out=_short_path(cmd.output))
                for ln in tail_lines:
                    logger.line("FFERR", "    " + ln.strip()[:400])
            except Exception:
                pass
            return result

        if os.path.isfile(cmd.output):
            result.size = os.path.getsize(cmd.output)
        result.ok = True
        return result

    finally:
        try:
            procstat.untrack(proc.pid)
        except Exception:
            pass
        if err_thread is not None and err_thread.is_alive():
            err_thread.join(timeout=2.0)


def _short_path(text: str, limit: int = 90) -> str:
    """长路径从中间省略，避免一行日志被撑爆。"""
    text = str(text)
    if len(text) <= limit:
        return text
    head = max(20, limit // 3)
    return f"{text[:head]}...{text[-(limit - head - 3):]}"


def _kill(proc: subprocess.Popen) -> None:
    try:
        proc.kill()
    except OSError:
        pass


# --------------------------------------------------------------------------
# 便捷封装：编码到临时文件，成功后改名
# --------------------------------------------------------------------------

def temp_output_path(final_path: str) -> str:
    """最终输出对应的临时文件路径（同目录，隐藏前缀）。"""
    folder = os.path.dirname(final_path)
    name = os.path.basename(final_path)
    return os.path.join(folder, TEMP_PREFIX + name)


def finalize(temp_path: str, final_path: str) -> None:
    """校验通过后，把临时文件改名为最终文件。"""
    if os.path.exists(final_path):
        os.remove(final_path)
    os.replace(temp_path, final_path)


def cleanup(temp_path: str) -> None:
    """删掉不完整的临时输出。"""
    try:
        if os.path.isfile(temp_path):
            os.remove(temp_path)
    except OSError:
        pass


# --------------------------------------------------------------------------
# 重封装 / 复制（用于"跳过"和"失败"的文件）
# --------------------------------------------------------------------------

def remux_to_mp4(src: str, dst: str, cancel_evt=None) -> EncodeResult:
    """
    只换容器不重编码（-c copy）。用于把跳过的 MKV/AVI/WMV 统一成 MP4。
    零画质损失。
    """
    args = [
        config.FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-i", src,
        "-map", "0:v:0?", "-map", "0:a:0?",
        "-c", "copy",
        "-movflags", "+faststart",
        dst,
    ]
    cmd = EncodeCommand(args=args, output=dst)
    return run_encode(cmd, cancel_evt=cancel_evt)


def copy_file(src: str, dst: str) -> EncodeResult:
    """字节级复制（跳过 / 失败的兜底处理）。"""
    import shutil

    result = EncodeResult(output=dst)
    started = time.monotonic()
    try:
        shutil.copy2(src, dst)
        result.size = os.path.getsize(dst)
        result.ok = True
    except OSError as exc:
        result.error = f"复制失败：{exc}"
    result.elapsed = time.monotonic() - started
    return result

# --------------------------------------------------------------------------
# 编码器可用性探测
# --------------------------------------------------------------------------

_PROBE_CACHE: Dict[str, bool] = {}

# 界面上的编码器候选。hw 是硬件编码器名，sw 是软件编码器名。
# 同一个编码格式可能有多种实现：能用硬件就不用软件（快一个数量级）。
# 界面上的编码器候选。hw 是**硬件编码器名列表**（按优先级），sw 是软件兜底。
#
# 硬件为什么是列表：同一编码格式三家都有硬件实现，
# 优先级按"本工具对它的标定成熟度"排 ——
#   NVIDIA NVENC 有完整实测标定（画质、体积、并发），排最前；
#   AMD AMF / Intel QSV **参数体系已接好但画质档尚未实机标定**，排其后；
#   都不可用才退软件编码。
#
# 判断"谁能用"仍然只靠 can_encode 真编一帧 —— 不按型号猜，不按厂家名猜。
# 所以同一份安装包在 N 卡 / A 卡 / I 卡机器上会自动各取所需。
ENCODER_CANDIDATES = (
    ("av1", "AV1",
     ("av1_nvenc", "av1_amf", "av1_qsv"), "libsvtav1"),
    ("hevc", "HEVC (H.265)",
     ("hevc_nvenc", "hevc_amf", "hevc_qsv"), "libx265"),
    ("h264", "H.264 (AVC)",
     ("h264_nvenc", "h264_amf", "h264_qsv"), "libx264"),
)


def _pick_hw(hw_names) -> str:
    """
    从候选里挑第一个真能用的硬件编码器。都不行返回空串。

    顺序即优先级，见 ENCODER_CANDIDATES 的注释。
    """
    for name in hw_names:
        if can_encode(name):
            return name
    return ""


def can_encode(codec_name: str) -> bool:
    """
    这个编码器能不能在这台机器上跑（结果缓存，全程只测一次）。

    不只查 ffmpeg -encoders：那个列表里有名字不代表能跑（比如没装 N 卡时
    av1_nvenc 也列着，但一调就报 "Cannot load nvcuda.dll"）。
    所以真编一帧极小的测试画面，退出码为 0 才算能用。

    测试源用 lavfi 生成，不依赖任何素材文件，速度在百毫秒级。
    """
    if codec_name in _PROBE_CACHE:
        return _PROBE_CACHE[codec_name]

    args = [
        config.FFMPEG, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=320x240:r=30:d=0.1",
        "-c:v", codec_name, "-frames:v", "1",
        "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(args, capture_output=True, timeout=15)
        ok = proc.returncode == 0
        if not ok:
            logger.info(f"编码器 {codec_name} 不可用："
                        f"{ffmpeg.decode_output(proc.stderr)[:120]}")
    except Exception as exc:
        logger.warn(f"编码器探测 {codec_name} 失败：{exc}")
        ok = False

    _PROBE_CACHE[codec_name] = ok
    return ok


def available_encoders() -> List[Dict[str, Any]]:
    """
    界面上能选的编码器清单。

    每个候选给三种状态：
      hw_ok     硬件编码可用（推荐）
      sw_ok     软件编码可用（能用但慢）
      available 至少有一种可用 —— False 时界面必须禁用这一项
    """
    result = []
    for key, label, hw_names, sw_name in ENCODER_CANDIDATES:
        hw_name = _pick_hw(hw_names)
        sw_ok = can_encode(sw_name)
        result.append({
            "key": key,
            "label": label,
            # hw_codec 是**这台机器上实际选中的**硬件编码器，
            # 一个都没有时为空串（界面据此显示"仅软件"）
            "hw_codec": hw_name,
            "hw_vendor": encoder_vendor(hw_name) if hw_name else "",
            "sw_codec": sw_name,
            "hw_ok": bool(hw_name),
            "sw_ok": sw_ok,
            "available": bool(hw_name) or sw_ok,
            "recommended": key == "av1" and bool(hw_name),
        })
    return result


def resolve_codec(encoder: str, mode: str) -> str:
    """
    把「编码格式 + 软硬解偏好」解析成 ffmpeg 的编码器名。

    mode: auto / hw / sw
      auto 优先硬件（快一个数量级），硬件不可用才退软件
      hw   强制硬件，不可用时由调用方报错（不要静默换软件，
           那会让人以为硬件跑通了）
      sw   强制软件（画质/体积可能略好，但慢很多）
    """
    for key, _label, hw_names, sw_name in ENCODER_CANDIDATES:
        if key != encoder:
            continue
        hw_name = _pick_hw(hw_names)
        sw_ok = can_encode(sw_name)
        if mode == "sw":
            return sw_name if sw_ok else (hw_name or "")
        if mode == "hw":
            return hw_name
        # auto
        if hw_name:
            return hw_name
        return sw_name if sw_ok else ""
    return ""

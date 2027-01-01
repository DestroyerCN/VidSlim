# -*- coding: utf-8 -*-
"""
压缩规则（预设）的数据层。

**一条规则 = 一组压缩参数**。不含筛选条件（那部分还没定），
也不含并发/性能/编码器 —— 那些属于"应用配置"（`runtime.py`），
跟某一套压缩方案无关。判断标准：换一份完全不同的素材，这个参数还该是
同一个值吗？是 → 应用配置。

四条设计底线：
  1. **默认规则的参数必须从 `config.py` 生成** —— 不另抄一份数字，
     默认值的唯一来源就是 config.py，不靠人肉同步。
  2. **默认规则不可删，但参数可改且会被记住**；另给"恢复默认参数"。
  3. **上限 1 条默认 + 10 条自定义**。
  4. **画质存"档位"不存 CQ 数字**：实际 CQ 在压缩前按"当前编码器 + 档位"
     查表得到。AV1 的 34 和 HEVC 的 34 完全不是一回事，存数字必然出现
     "换了编码器数字没跟着换、莫名变糊"。

存盘：`<工具目录>\\rules.json`，原子写（先 .tmp 再 os.replace）。
读坏了不崩：改名成 rules.json.bad 留证，重建默认规则并让界面提示一句。
"""

import hashlib
import json
import os
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import config, gpu

SCHEMA_VERSION = 2           # v2：编码器移走 + 画质档位化（v1 的老文件会被迁移）
RULES_FILE_NAME = "rules.json"
DEFAULT_ID = "default"
DEFAULT_NAME = "默认规则"

# 规则名上限：12 个全角字符。
# 中文、全角符号算 1，半角英文数字算 0.5 —— 这样"12 个汉字"和
# "24 个英文字母"占的长度一样，界面上不会一个挤满一行另一个只占半行。
NAME_MAX_WIDTH = 12.0


def name_width(text: str) -> float:
    """名字的显示宽度，一个全角字符记 1。"""
    w = 0.0
    for ch in text or "":
        # 东亚宽字符（含中文、日文假名、全角标点）都算全角
        w += 1.0 if unicodedata.east_asian_width(ch) in ("W", "F") else 0.5
    return w


def clip_name(text: str, limit: float = NAME_MAX_WIDTH) -> str:
    """按全角宽度截断，不把半个字符切两半。"""
    out = []
    w = 0.0
    for ch in (text or ""):
        cw = 1.0 if unicodedata.east_asian_width(ch) in ("W", "F") else 0.5
        if w + cw > limit:
            break
        out.append(ch)
        w += cw
    return "".join(out)
MAX_CUSTOM_RULES = 10        # 自定义上限（默认那条不算在内）

AUDIO_BITRATES = ("96k", "128k", "192k", "256k", "copy")
CHANNEL_MODES = ("stereo", "keep")
SUBTITLE_MODES = ("mov_text", "drop")
# 判定跳过时输出目录里放什么（每条规则各自独立）
SKIP_ACTIONS = ("skip", "copy", "remux")
# 成品放哪：压在源文件夹（默认）还是指定目录下再建 vsOutput
OUTPUT_MODES = ("source", "custom")
# "burn"（烧进画面）暂不开放：它要把字幕先抽成文件再压进画面，
# 等于重编码一次、字幕边缘会糊，而且 libass 在打包版里不一定可用。
# 见到就降级成内封并提示，绝不静默当成已生效。

# 画质档位（2026-12-04 从三档扩到五档）
#   highest = 推荐范围的下限（画质最好、体积最大）
#   high    = 基准 CQ（ENCODER_PROFILES 里的值）
#   medium  = 中间档
#   low     = 偏小体积
#   lowest  = 推荐范围的上限（再往上肉眼可见地崩）
# 五个值全部从 config.QUALITY_CQ_TABLE 取，不在这里写死数字。
QUALITY_TIERS = ("highest", "high", "medium", "low", "lowest")
QUALITY_ALL = QUALITY_TIERS + ("custom",)
# 编码格式（界面顺序即此处顺序）
ENCODERS = ("av1", "hevc", "h264")
ENCODER_LABELS = {
    "av1": "AV1",
    "hevc": "H.265 (HEVC)",
    "h264": "H.264 (AVC)",
}
# 按钮上的短名：空间有限，只写主流叫法。
# 说明句里用 ENCODER_LABELS 的全称，首次出现给足信息。
ENCODER_SHORT_LABELS = {
    "av1": "AV1",
    "hevc": "H.265",
    "h264": "H.264",
}
# 软硬解偏好
ENCODER_MODES = ("auto", "hw", "sw")
ENCODER_MODE_LABELS = {
    "auto": "自动（优先硬件）",
    "hw": "硬件编码（快）",
    "sw": "软件编码（慢，兼容性好）",
}

QUALITY_LABELS = {
    "highest": "最高画质 · 最大体积",
    "high": "高画质 · 大体积",
    "medium": "中画质 · 中体积",
    "low": "低画质 · 小体积",
    "lowest": "最低画质 · 最小体积",
    "custom": "自定义",
}


# 采样方案预设：界面上的分段按钮对应这几组，最后一项是「自定义」。
# 相邻采样点的最小间距（比例）：防止两点贴在一起采到同一段
SAMPLE_MIN_GAP = 0.08

# 预设只决定点数与点位，不含时长：每段时长独立设置，与点数无关。
SAMPLE_PRESETS = (
    ("2 点", 2, [0.15, 0.85]),
    ("3 点", 3, [0.15, 0.5, 0.85]),
    ("4 点", 4, [0.1, 0.37, 0.63, 0.9]),
)


SAMPLE_PRESET_MAP = {key: (c, list(ps)) for key, c, ps in SAMPLE_PRESETS}


def sample_preset_of(rule: "Rule") -> str:
    """当前规则的采样方案处于哪个预设；自定义模式返回 "custom"。

    只认 sample_custom 开关：自定义下恰好摆成 2 点预设的位置，仍算「自定义」，
    否则切回自定义时会被误认成预设、钉死在预设上。
    """
    if bool(rule.sample_custom):
        return "custom"
    clips = int(rule.sample_clips)
    pos = [round(float(p), 4) for p in (rule.sample_positions or [])]
    for key, c, ps in SAMPLE_PRESETS:
        if clips == c and pos == [round(x, 4) for x in ps]:
            return key
    return "custom"


def apply_sample_preset(rule: "Rule", key: str) -> bool:
    """把预设的点数与点位写进规则（不改每段时长）。未知 key 返回 False。"""
    for k, c, ps in SAMPLE_PRESETS:
        if k == key:
            rule.sample_clips = c
            rule.sample_positions = list(ps)
            rule.sample_custom = False
            return True
    return False


def _build_quality_table() -> Dict[str, Dict[str, int]]:
    """
    三档 CQ 查表。

    直接用 config.QUALITY_CQ_TABLE —— 三档间距不相等（AV1 是 28/34/42，
    间隔 6 和 8），用"高档 +6"推会偏，所以明细必须显式写。
    这里只做合法性兜底：缺项时退回 ENCODER_PROFILES 的基准值。
    """
    table: Dict[str, Dict[str, int]] = {}
    for enc, profile in config.ENCODER_PROFILES.items():
        base = int(profile["cq"])
        row = dict(config.QUALITY_CQ_TABLE.get(enc) or {})
        lo, hi = config.CUSTOM_CQ_RANGE[enc]
        # 缺项才走兜底：最高/最低取推荐范围两端，
        # 高/低按中档到端点的中点补（与表里的取法一致）
        mid = int(row.get("medium", base + 6))
        table[enc] = {
            "highest": int(row.get("highest", lo)),
            "high": int(row.get("high", base)),
            "medium": mid,
            "low": int(row.get("low", round((mid + hi) / 2))),
            "lowest": int(row.get("lowest", hi)),
        }
    return table


QUALITY_CQ = _build_quality_table()
CUSTOM_CQ_MIN = {enc: int(rng[0]) for enc, rng in config.CUSTOM_CQ_RANGE.items()}
CUSTOM_CQ_MAX = {enc: int(rng[1]) for enc, rng in config.CUSTOM_CQ_RANGE.items()}

# 短边选项（0 = 保持源分辨率）
SHORT_SIDE_CHOICES = (0, 480, 720, 1080, 1440, 2160)
# 帧率上限（0 = 保持源帧率）
FPS_CHOICES = (0.0, 23.976, 24.0, 25.0, 30.0, 50.0, 60.0)


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def fallback_encoder() -> str:
    """
    没拿到应用配置时的兜底编码器（按显卡猜）。

    正常路径下调用方都会显式传应用配置里的编码器；这里只是让老调用点
    和测试代码不至于崩。
    """
    return "av1" if gpu.detect()["av1"] else "hevc"


# --------------------------------------------------------------------------
# 规则本体
# --------------------------------------------------------------------------

@dataclass
class Rule:
    """一套压缩参数。字段名就是 rules.json 里的键名。"""

    id: str
    name: str
    builtin: bool = False
    updated: str = ""

    # ---- 编码 ----
    # 编码器属于压缩规则：换编码器本质是换输出格式，
    # 和使用者拿这批素材做什么有关，跟机器无关。能不能用由
    # encoder.available_encoders() 探测，不可用的选项界面会禁用。
    encoder: str = "av1"           # av1 / hevc / h264
    # 软硬解偏好。auto 优先硬件（快一个数量级），不可用才退软件。
    encoder_mode: str = "auto"     # auto / hw / sw

    # ---- 画质 ----
    # CQ 不存数字，只存档位 —— 实际数字按"当前编码器 + 档位"查 QUALITY_CQ。
    quality: str = "high"          # high / medium / low / custom
    # 自定义档位下每个编码器各存一份 —— 三种格式的 CQ 体系不同，
    # 共用一个槽会让"在 H.264 上调的值"跑到 HEVC 上去（H.264 曾借用 hevc 槽）。
    custom_cq_av1: int = 34        # 仅 quality == "custom" 时生效；也是保底值
    custom_cq_hevc: int = 28
    custom_cq_h264: int = 23
    preset: str = "p4"             # 固定项：不暴露给界面（见方案 4.6）
    tune: str = "uhq"

    # ---- 分辨率 ----
    short_side: int = 1080         # 0 = 保持源分辨率
    no_upscale: bool = True        # 永远 True，不开放（放大只有坏处）

    # ---- 帧率 ----
    fps_cap: float = 30.0          # 0 = 保持源帧率
    fps_mode: str = "halve"        # 永远 halve，不开放（硬砍会顿挫）

    # ---- 音频 / 字幕 ----
    audio_bitrate: str = "192k"
    audio_channels: str = "stereo"
    subtitle: str = "mov_text"

    # ---- 两道闸门 ----
    skip_factor: float = 1.15      # 压之前：预估省不到 S% 就不压
    min_saving: float = 0.05       # 压之后：真省不到 S% 就丢掉产物
    skip_action: str = "skip"      # 跳过后：skip 不生成 / copy 原样复制 / remux 转 MP4

    # ---- 采样 ----
    # 三个字段绑定成「采样方案」：段数 / 每段时长 / 点位比例。
    # 段数 1~5，时长 5~25 秒，点位互不重叠且按升序存。
    sample_clips: int = 2
    sample_duration: float = 15.0
    sample_positions: List[float] = field(default_factory=lambda: [0.15, 0.85])
    # 判定模式：True = 用户自定义点数与点位，False = 跟随采样预设（2 点 / 4 点）。
    # 切换预设时，自定义的点数/点位暂存在 custom_clips / custom_positions 里
    # （实际生效的采样只看 sample_*）；切回自定义时再恢复。
    sample_custom: bool = False
    custom_clips: int = 0
    custom_positions: List[float] = field(default_factory=list)
    coarse: bool = True

    # ---- 输出位置 ----
    # 压在源文件夹（默认，和改造前一致）还是压到指定目录。
    # 指定目录下会**再建一层 OUTPUT_DIR_NAME**（vsOutput），
    # 不直接把成品摊在用户选的那个目录里 —— 那个目录可能是桌面或下载区。
    # 每条规则各存一份，换规则就换输出位置。
    output_mode: str = "source"    # source / custom
    output_dir: str = ""           # 仅 output_mode == "custom" 时生效

    # ---- 校验与失败 ----
    # 注意：没有"画质打分下限"这个字段。VMAF 目前只记录分数、写进报告，
    # 从没实现过"低于多少分算不合格"（engine._maybe_check_vmaf 的注释写明了
    # 原因：拿有损源当参考，VMAF 会天然低估，低分不代表观感差）。
    # 规则里只放**真的生效**的参数，不放假开关。
    vmaf_every: int = 20           # 每 N 个成功文件抽 1 个打分；0 = 全部打分
    retries: int = 1

    # ---- 派生 ----

    def quality_tier(self) -> str:
        """当前档位（界面按钮高亮用）。存的就是档位，不用再反推。"""
        return self.quality if self.quality in QUALITY_ALL else "high"

    def set_quality_tier(self, tier: str) -> None:
        if tier in QUALITY_ALL:
            self.quality = tier

    def cq(self, encoder: Optional[str] = None) -> int:
        """
        当前档位在指定编码器上对应的 CQ 数字。

        encoder 由调用方从应用配置传进来（压缩前一定已经解析成 av1 / hevc）。
        不传时按显卡兜底，这样老的调用点和测试代码不用全改。
        """
        enc = encoder or self.encoder or fallback_encoder()
        if enc not in QUALITY_CQ:
            enc = "av1"
        if self.quality_tier() == "custom":
            return int(getattr(self, f"custom_cq_{enc}",
                               self.custom_cq_av1))
        return QUALITY_CQ[enc][self.quality_tier()]

    def quality_label(self) -> str:
        """给人看的档位名（自定义时带上实际数字的事由界面拼）。"""
        return QUALITY_LABELS[self.quality_tier()]

    def skip_saving_percent(self) -> int:
        """跳过门槛换算成人看的百分比（省不到这么多就别压）。"""
        if self.skip_factor <= 1.0:
            return 0
        return int(round((1.0 - 1.0 / self.skip_factor) * 100))

    def signature(self, encoder: Optional[str] = None) -> str:
        """
        采样缓存用的"参数指纹"。

        只包含**会影响采样结果**的字段：换了编码器/CQ/分辨率/帧率/音频，
        采样测出来的体积就作废了，必须重采。跳过门槛、最小收益、跳过处理
        只影响判定与落地方式，不影响采样值，所以不算进来。

        放的是**解析出来的 CQ 数字**（不是档位名）—— 这样换编码器、换档位
        都会让数字变，自然触发重采；切回原来的组合数字又变回来，缓存照旧命中。
        """
        enc = encoder or self.encoder or fallback_encoder()
        parts = [
            enc, str(self.cq(enc)),
            # 软硬解产物体积不同（软件编码在同 CQ 下通常更小），必须参与指纹
            self.encoder_mode,
            self.preset, self.tune,
            str(self.short_side), str(self.fps_cap),
            self.audio_bitrate, self.audio_channels, self.subtitle,
            str(self.sample_clips), f"{self.sample_duration:g}",
            ",".join(f"{p:g}" for p in self.sample_positions),
        ]
        digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
        return digest[:12]

    def summary(self, encoder: Optional[str] = None) -> str:
        """一行摘要，给规则列表用（**界面文案，跟随语言**）。"""
        enc = encoder or self.encoder or fallback_encoder()
        label = ENCODER_LABELS.get(enc, enc.upper())
        res = ("保持原分辨率" if not self.short_side
               else f"≤{self.short_side}p")
        fps = "保持原帧率" if not self.fps_cap else f"≤{int(self.fps_cap)}帧"
        tier = self.quality_tier()
        quality = (f"自定义 CQ {self.cq(enc)}" if tier == "custom"
                   else f"{QUALITY_LABELS[tier]}（CQ {self.cq(enc)}）")
        return f"{label} · {quality} · {res} · {fps}"

    def summary_en(self, encoder: Optional[str] = None) -> str:
        """
        英文摘要，**只给日志用**（日志一律英文，不跟界面语言）。

        与 `summary()` 分开而不是加参数：界面那份要保持本地化，
        两者混在一个函数里很容易被后来的人改成"顺便翻一下"。
        """
        enc = encoder or self.encoder or fallback_encoder()
        label = ENCODER_LABELS.get(enc, enc.upper())
        res = "keep resolution" if not self.short_side else f"<={self.short_side}p"
        fps = "keep fps" if not self.fps_cap else f"<={int(self.fps_cap)}fps"
        tier = self.quality_tier()
        quality = (f"custom cq {self.cq(enc)}" if tier == "custom"
                   else f"{tier} (cq {self.cq(enc)})")
        return f"{label} | {quality} | {res} | {fps}"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any],
                  notes: Optional[List[str]] = None) -> "Rule":
        """
        只取认识的字段，缺的用默认值 —— 手改 JSON 漏字段不会炸。

        v1 的老文件没有 `quality`，只有 `cq_av1` / `cq_hevc` 两个数字：
        按 AV1 的值反推档位（34→高、40→中、45→低，其余→自定义并保留原值）。
        改动会追加到 notes 里（界面/日志提示一次），不静默吞掉。
        """
        data = data or {}
        known = {f for f in cls.__dataclass_fields__}
        kwargs = {k: v for k, v in data.items() if k in known}

        # v1 的规则里还带着 encoder 字段，现在它归应用配置了。
        # 只提示非 auto 的（auto 是所有人都没改过的默认值，提示了也没用）。
        if notes is not None and data.get("encoder") not in (None, "auto"):
            notes.append(
                f"编码器 {data['encoder']} 已忽略 —— 2026-10-25 起编码器在"
                f"「运行配置」里统一设置，不再跟随规则")

        if "quality" not in data and "cq_av1" in data:
            legacy = data.get("cq_av1")
            try:
                legacy = int(legacy)
            except (TypeError, ValueError):
                legacy = None
            if legacy is not None:
                # 老版本的 CQ 区间 → 现在五档。
                # 老版只有高/中/低三档（32-36 / 38-42 / 43-46），
                # 按最接近的五档值归位，别让老配置落到"自定义"上。
                _tiers = QUALITY_CQ.get("av1", {})
                if legacy < 32 or legacy > 46:
                    tier = "custom"
                else:
                    tier = min(
                        ("highest", "high", "medium", "low", "lowest"),
                        key=lambda k: abs(_tiers.get(k, 99) - legacy))
                if tier == "custom":
                    # 落在老档位范围之外：当成自定义，把原值留着
                    kwargs.setdefault("custom_cq_av1", legacy)
                    if isinstance(data.get("cq_hevc"), int):
                        kwargs.setdefault("custom_cq_hevc", data["cq_hevc"])
                kwargs["quality"] = tier
                if notes is not None:
                    what = ("自定义（保留原值 %s）" % legacy if tier == "custom"
                            else QUALITY_LABELS[tier])
                    notes.append(f"画质档位：老版本 CQ {legacy} → {what}")

        # 老规则没有 encoder / encoder_mode —— 用默认值即可，这是新增字段
        # 不是用户填错的，不需要提示。但 v1 遗留的顶层 encoder 已经在上面
        # 单独处理过（那是"编码器跟随规则"的老模型）。
        rule = cls(**kwargs)
        rule.builtin = (rule.id == DEFAULT_ID)
        return rule


def default_encoder() -> str:
    """
    本机能用的最佳编码格式，用作新规则的默认值。

    顺序 AV1 → HEVC → H.264，取第一个**真能编**的。
    不能直接写死 "av1"：那是开发机（40 系）的能力，换到 30 系或 A 卡上
    默认值本身就是个不可用的选项，用户一进界面就是满屏红。

    探测结果由 encoder.available_encoders() 缓存，这里不会反复试编。
    """
    try:
        from . import encoder as _enc
        for item in _enc.available_encoders():
            if item["available"]:
                return item["key"]
    except Exception:
        pass
    # 探测失败（比如 ffmpeg 缺失）时退回 AV1 —— 这时整个程序本来就跑不了
    return "av1"


def default_rule() -> Rule:
    """
    默认规则：所有参数从 `config.py` 派生。

    ⚠️ 不许在这里写死数字 —— 否则改标定值要改两个地方，迟早不同步。
    """
    pick = default_encoder()
    av1 = config.ENCODER_PROFILES["av1"]
    hevc = config.ENCODER_PROFILES["hevc"]
    prof = config.ENCODER_PROFILES.get(pick, av1)
    return Rule(
        id=DEFAULT_ID,
        name=DEFAULT_NAME,
        builtin=True,
        updated=_now(),
        # 编码器按本机能力选（见 default_encoder）；CQ 只存档位。
        encoder=pick,
        encoder_mode="auto",
        quality="high",
        custom_cq_av1=int(av1["cq"]),
        custom_cq_hevc=int(hevc["cq"]),
        custom_cq_h264=int(config.ENCODER_PROFILES["h264"]["cq"]),
        preset=str(prof["preset"]),
        tune=str(prof.get("tune") or "uhq"),
        short_side=int(config.TARGET_SHORT_SIDE),
        no_upscale=True,
        fps_cap=float(config.FPS_CAP),
        fps_mode="halve",
        audio_bitrate=str(config.AUDIO_BITRATE),
        audio_channels="stereo",
        subtitle=str(config.SUBTITLE_MODE),
        skip_factor=float(config.SKIP_FACTOR),
        min_saving=float(config.MIN_SAVING_RATIO),
        skip_action=str(config.SKIP_ACTION),
        sample_clips=int(config.SAMPLE_CLIPS),
        sample_duration=float(config.SAMPLE_DURATION),
        sample_positions=[float(p) for p in config.SAMPLE_POSITIONS],
        coarse=True,
        vmaf_every=int(config.VMAF_SAMPLE_EVERY),
        retries=int(config.RETRY_TIMES),
    )


# --------------------------------------------------------------------------
# 校验 / 夹取
# --------------------------------------------------------------------------

def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def sanitize(rule: Rule) -> Tuple[Rule, List[str]]:
    """
    把一条规则夹回合法区间。

    返回 (修好的规则, 改动说明)。说明会显示在界面上 —— 手改 JSON 写错了
    要让人知道自己被改了什么，不能偷偷吞掉。
    """
    notes: List[str] = []

    def note(field_name: str, old: Any, new: Any) -> None:
        notes.append(f"{field_name}：{old} → {new}")

    # 编码器：不认识的退回 AV1。真正的"能不能用"由界面按探测结果禁用，
    # 这里只保证存下来的值合法 —— 换台机器打开时不会因为编码器名字
    # 不认识而整条规则失效。
    if rule.encoder not in ENCODERS:
        note("编码器", rule.encoder, "AV1")
        rule.encoder = "av1"

    if rule.encoder_mode not in ENCODER_MODES:
        note("编码方式", rule.encoder_mode, "自动")
        rule.encoder_mode = "auto"

    if rule.quality not in QUALITY_ALL:
        note("画质档位", rule.quality, "high")
        rule.quality = "high"

    for key, enc in (("custom_cq_av1", "av1"), ("custom_cq_hevc", "hevc"),
                     ("custom_cq_h264", "h264")):
        value = getattr(rule, key)
        try:
            number = int(value)
        except (TypeError, ValueError):
            number = int(config.ENCODER_PROFILES[enc]["cq"])
        fixed = int(_clamp(number, CUSTOM_CQ_MIN[enc], CUSTOM_CQ_MAX[enc]))
        if fixed != number:
            note("自定义 CQ", f"{key}={number}", fixed)
        setattr(rule, key, fixed)

    if rule.short_side not in SHORT_SIDE_CHOICES:
        fixed = min(SHORT_SIDE_CHOICES, key=lambda v: abs(v - rule.short_side))
        note("最大清晰度", rule.short_side, fixed)
        rule.short_side = fixed

    if rule.fps_cap not in FPS_CHOICES:
        fixed = min(FPS_CHOICES, key=lambda v: abs(v - rule.fps_cap))
        note("最高帧率", rule.fps_cap, fixed)
        rule.fps_cap = float(fixed)

    if rule.audio_bitrate not in AUDIO_BITRATES:
        note("音频码率", rule.audio_bitrate, "192k")
        rule.audio_bitrate = "192k"

    if rule.audio_channels not in CHANNEL_MODES:
        note("声道", rule.audio_channels, "stereo")
        rule.audio_channels = "stereo"

    if rule.subtitle not in SUBTITLE_MODES:
        if rule.subtitle == "burn":
            note("字幕", "烧进画面（暂未实现）", "内封")
        else:
            note("字幕", rule.subtitle, "内封")
        rule.subtitle = "mov_text"

    fixed = _clamp(float(rule.skip_factor), 1.0, 1.6)
    if abs(fixed - rule.skip_factor) > 1e-9:
        note("跳过门槛", rule.skip_factor, round(fixed, 2))
        rule.skip_factor = round(fixed, 2)

    fixed = _clamp(float(rule.min_saving), 0.0, 0.3)
    if abs(fixed - rule.min_saving) > 1e-9:
        note("最小收益", rule.min_saving, round(fixed, 3))
        rule.min_saving = round(fixed, 3)

    if rule.skip_action not in SKIP_ACTIONS:
        note("跳过处理", rule.skip_action, config.SKIP_ACTION)
        rule.skip_action = str(config.SKIP_ACTION)

    clips = int(_clamp(int(rule.sample_clips), 1, 5))
    if clips != rule.sample_clips:
        note("采样段数", rule.sample_clips, clips)
        rule.sample_clips = clips

    duration = float(_clamp(float(rule.sample_duration), 5.0, 25.0))
    if abs(duration - rule.sample_duration) > 1e-9:
        note("每段时长", rule.sample_duration, duration)
        rule.sample_duration = duration

    def _sanitize_positions(raw_positions, fill_to: int) -> list:
        """夹取一组点位：clamp 到 [0.02, 0.98]、排序、过近的丢掉（留先出现的）；
        不足 fill_to 个时按 0.02~0.98 均匀铺 fill_to 个（保证互不重叠）。"""
        source = list(raw_positions or [])
        kept = []
        for p in sorted(float(_clamp(float(p), 0.02, 0.98)) for p in source):
            if kept and p - kept[-1] < SAMPLE_MIN_GAP:
                continue
            kept.append(p)
        n = max(1, int(fill_to))
        if len(kept) < n:
            if not source:
                # 手改 JSON 把点位整个删了：铺满 n 个
                if n == 1:
                    kept = [0.5]
                else:
                    span = 0.98 - 0.02
                    kept = [round(0.02 + span * i / (n - 1), 4) for i in range(n)]
            elif not (len(source) > 1 and len(kept) < len(source)):
                # 点位给得不够（没被过近删掉过）：把缺的补进空隙，但不返回来改
                # 已留下的点。补点用固定锚点表（和界面新建点互不影响），过近的跳过。
                need = n - len(kept)
                for anchor in (0.15, 0.5, 0.85, 0.3, 0.7, 0.65, 0.05, 0.95):
                    if need <= 0:
                        break
                    if all(abs(anchor - k) >= SAMPLE_MIN_GAP for k in kept):
                        kept.append(round(anchor, 4))
                        need -= 1
                kept = sorted(kept)
        return kept

    # 采样方案有两份存档：
    #  · 生效份 = sample_clips / sample_positions
    #  · 自定义存档 = custom_clips / custom_positions（只记用户自己摆的点，预设不覆盖）
    # sample_custom=True 时两份同源；False（预设）时各管各的，互不改写。
    raw_clips = int(_clamp(int(rule.sample_clips), 1, 5))
    raw_positions = list(rule.sample_positions or [])
    # 自定义存档的「点数」就是存档里已经摆出来的点数（手改 JSON 时以长度为准）
    _cpos = list(getattr(rule, "custom_positions", None) or [])

    if bool(rule.sample_custom):
        # 自定义模式：点位个数说了算（点位可独立于点数增删），补齐到至少 1 个
        fill = len(_cpos) if _cpos else raw_clips
        if not _cpos and raw_positions:
            # 旧规则（存档为空）首次进自定义：以当前生效点位为起点
            _cpos = list(raw_positions)
            fill = raw_clips
        fixed = _sanitize_positions(_cpos, fill)
        rule.custom_clips = len(fixed)
        rule.custom_positions = list(fixed)
        rule.sample_clips = len(fixed)
        rule.sample_positions = list(fixed)
    elif str(getattr(rule, "sample_preset", "") or "") == "custom":
        # 从预设切回自定义的过渡态：界面已显示「自定义」，点位还是预设那份
        # （还没写回存档）。此时不能拿预设点位按 raw_clips 去算点数，否则
        # 「先改点数再加点」的第一次请求会被拉回去。
        if _cpos:
            fixed = _sanitize_positions(_cpos, len(_cpos))
            rule.custom_positions = list(fixed)
            rule.custom_clips = len(fixed)
        else:
            fixed = _sanitize_positions(raw_positions, raw_clips)
            rule.sample_clips = len(fixed)
            rule.sample_positions = list(fixed)
    else:
        fixed = _sanitize_positions(raw_positions, raw_clips)
        if fixed != list(rule.sample_positions or []):
            note("采样点位置", rule.sample_positions, fixed)
        rule.sample_clips = len(fixed)
        rule.sample_positions = list(fixed)
        if _cpos:
            # 自定义存档不随预设变化：只挡明显写坏的值（越界、顺序、过近），
            # 点数与位置原样保留（切回自定义时再按自定义规则补齐）。
            _cf = []
            for p in sorted(float(_clamp(float(q), 0.02, 0.98)) for q in _cpos):
                if _cf and p - _cf[-1] < SAMPLE_MIN_GAP:
                    continue
                _cf.append(p)
            rule.custom_positions = _cf
            rule.custom_clips = len(_cf)

    every = int(_clamp(int(rule.vmaf_every), 0, 100))
    if every != rule.vmaf_every:
        note("打分频率", rule.vmaf_every, every)
        rule.vmaf_every = every

    retries = int(_clamp(int(rule.retries), 0, 3))
    if retries != rule.retries:
        note("失败重试", rule.retries, retries)
        rule.retries = retries

    # 输出位置。选了 custom 但没指定目录 → 允许，运行时用软件安装目录下的
    # vsOutput 兜底（用户可能就是想先切过去看一眼默认落在哪）。
    # 只有指定了一个**不存在**的目录才退回 source —— 那是真的会压缩失败。
    if rule.output_mode not in OUTPUT_MODES:
        note("输出位置", rule.output_mode, "source")
        rule.output_mode = "source"
    if rule.output_mode == "custom":
        d = (rule.output_dir or "").strip()
        if not d:
            rule.output_dir = ""          # 空 = 用安装目录兜底
        elif not os.path.isdir(d):
            note("输出目录", d, "（不存在，已退回源文件夹）")
            rule.output_mode = "source"
            rule.output_dir = ""
        else:
            rule.output_dir = d
    else:
        rule.output_dir = ""

    # 这两个是"不给选项"的固定项，被手改回来也要按规矩走
    if rule.preset not in ("p1", "p2", "p3", "p4", "p5", "p6", "p7"):
        note("preset", rule.preset, "p4")
        rule.preset = "p4"
    if rule.tune not in ("uhq", "hq"):
        note("tune", rule.tune, "uhq")
        rule.tune = "uhq"
    if not rule.no_upscale:
        note("只降不升", False, True)
        rule.no_upscale = True
    if rule.fps_mode != "halve":
        note("帧率超限策略", rule.fps_mode, "halve")
        rule.fps_mode = "halve"

    if not rule.name.strip():
        note("规则名", "（空）", "未命名规则")
        rule.name = "未命名规则"
    rule.name = clip_name(rule.name.strip())

    return rule, notes


# --------------------------------------------------------------------------
# 存取
# --------------------------------------------------------------------------

def _rules_path(path: Optional[str] = None) -> str:
    return path or os.path.join(config.APP_DIR, RULES_FILE_NAME)


def _write_atomic(path: str, data: Dict[str, Any]) -> None:
    """先写临时文件再替换 —— 和 cache.py 同一套做法。"""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".vidslim_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


class RuleStore:
    """rules.json 的内存视图 + 读写。"""

    def __init__(self, path: Optional[str] = None):
        self.path = _rules_path(path)
        self.rules: List[Rule] = [default_rule()]
        self.active_id: str = DEFAULT_ID
        # 加载时发生了什么（坏文件恢复、字段夹取…），界面启动后提示一次
        self.load_notes: List[str] = []
        # 内存里有未保存的改动。界面是「改 → 保存/取消」的手动保存模型，
        # 这个标记只用于状态展示和退出前提醒，不影响落盘时机。
        self.dirty: bool = False
        self.load()

    # ---- 读 ----

    def load(self) -> None:
        self.dirty = False
        self.load_notes = []
        data: Optional[Dict[str, Any]] = None
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            # 首次运行：磁盘上还没有文件，内存里回到出厂状态。
            # 不能直接 return —— 那样"取消编辑"会把改过的值留在内存里
            # （2026-11-29 踩过：点取消后档位还是改过的那个）。
            self.rules = [default_rule()]
            self.active_id = DEFAULT_ID
            return
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            self._quarantine(exc)
            return

        if not isinstance(data, dict):
            self._quarantine("顶层不是对象")
            return

        rules: List[Rule] = []
        for item in data.get("rules") or []:
            if not isinstance(item, dict):
                continue
            migrated: List[str] = []
            rule, notes = sanitize(Rule.from_dict(item, migrated))
            if notes:
                self.load_notes.append(f"「{rule.name}」{ '；'.join(notes) }")
            if migrated:
                self.load_notes.append(f"「{rule.name}」{ '；'.join(migrated) }")
            rules.append(rule)

        # 默认规则必须存在且排第一：文件被手改删了也要补回来
        default = next((r for r in rules if r.id == DEFAULT_ID), None)
        if default is None:
            default = default_rule()
            self.load_notes.append("规则文件里没有默认规则，已补回出厂版本")
        default.builtin = True
        default.name = default.name or DEFAULT_NAME
        rules = [r for r in rules if r.id != DEFAULT_ID]

        # 自定义规则去重 + 截断到上限
        seen = {DEFAULT_ID}
        kept: List[Rule] = []
        for rule in rules:
            if rule.id in seen:
                continue
            seen.add(rule.id)
            rule.builtin = False
            kept.append(rule)
        if len(kept) > MAX_CUSTOM_RULES:
            self.load_notes.append(
                f"自定义规则超过 {MAX_CUSTOM_RULES} 条，多出的 {len(kept) - MAX_CUSTOM_RULES} 条已忽略")
            kept = kept[:MAX_CUSTOM_RULES]

        self.rules = [default] + kept

        active = str(data.get("active") or DEFAULT_ID)
        self.active_id = active if any(r.id == active for r in self.rules) else DEFAULT_ID

        # 迁移过（老格式 / 夹取过值）就立刻按新格式存回，避免每次启动都重来一遍，
        # 也顺手把文件升级到 v2。写不进去不影响本次使用（内存里已经是对的）。
        if self.load_notes:
            try:
                self.save()
            except Exception:
                pass

    def _quarantine(self, why: Any) -> None:
        """坏文件改名存证，然后重建默认规则。"""
        bad = self.path + ".bad"
        try:
            if os.path.isfile(self.path):
                if os.path.exists(bad):
                    os.remove(bad)
                os.replace(self.path, bad)
            self.load_notes.append(f"规则文件损坏（{why}），已改名存为 {os.path.basename(bad)}，"
                                   f"并恢复默认规则")
        except OSError:
            self.load_notes.append(f"规则文件读不出来（{why}），本次使用默认规则")
        self.rules = [default_rule()]
        self.active_id = DEFAULT_ID

    # ---- 写 ----

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "updated": _now(),
            "active": self.active_id,
            "rules": [r.to_dict() for r in self.rules],
        }

    def save(self) -> bool:
        """写盘。成功返回 True；写不进去返回 False（界面要提示，不能假装成功）。"""
        try:
            _write_atomic(self.path, self.to_dict())
            return True
        except OSError:
            return False

    # ---- 查询 ----

    def get(self, rule_id: str) -> Optional[Rule]:
        return next((r for r in self.rules if r.id == rule_id), None)

    def active(self) -> Rule:
        return self.get(self.active_id) or self.rules[0]

    def set_active(self, rule_id: str) -> bool:
        if not self.get(rule_id):
            return False
        self.active_id = rule_id
        return True

    def custom_count(self) -> int:
        return sum(1 for r in self.rules if not r.builtin)

    # ---- 增删改 ----

    def _new_id(self) -> str:
        stamp = time.strftime("%Y%m%d%H%M%S")
        candidate = f"rule-{stamp}"
        index = 2
        while self.get(candidate):
            candidate = f"rule-{stamp}-{index}"
            index += 1
        return candidate

    def clone(self, source_id: str, name: str = "") -> Optional[Rule]:
        """按现有规则复制一条新的（最常用：在默认基础上改一点）。"""
        if self.custom_count() >= MAX_CUSTOM_RULES:
            return None
        source = self.get(source_id) or self.rules[0]
        rule = Rule.from_dict(source.to_dict())
        rule.id = self._new_id()
        rule.builtin = False
        rule.name = (name or f"{source.name} 副本")[:24]
        rule.updated = _now()
        self.rules.append(rule)
        return rule

    def add_blank(self, name: str = "") -> Optional[Rule]:
        """新建一条（先用默认参数起步，用户自己改）。"""
        if self.custom_count() >= MAX_CUSTOM_RULES:
            return None
        rule = Rule.from_dict(default_rule().to_dict())
        rule.id = self._new_id()
        rule.builtin = False
        rule.name = (name or f"规则 {self.custom_count() + 1}")[:24]
        rule.updated = _now()
        self.rules.append(rule)
        return rule

    def remove(self, rule_id: str) -> Tuple[bool, str]:
        rule = self.get(rule_id)
        if rule is None:
            return False, "规则不存在"
        if rule.builtin:
            return False, "默认规则不能删除"
        self.rules = [r for r in self.rules if r.id != rule_id]
        if self.active_id == rule_id:
            self.active_id = DEFAULT_ID
        return True, ""

    def rename(self, rule_id: str, name: str):
        """
        改名。返回 (成功, 原因代码)。

        原因代码给界面翻译用 —— 以前只返回 True/False，界面统一报
        "默认规则不可改名"，重名和空名字也报这句，用户完全看不懂（踩过）。

        原因代码：
            ""            成功
            "not_found"   规则不存在
            "empty"       名字为空
            "dup"         和别的规则重名
            "builtin"     内置规则不让改名
        """
        rule = self.get(rule_id)
        if rule is None:
            return False, "not_found"
        # 内置规则名要跟着界面语言变，所以不让改 —— 改了以后
        # 界面按 name_key 显示，用户改的名字根本不会出现，等于白改。
        if rule.builtin:
            return False, "builtin"
        clean = clip_name((name or "").strip())
        if not clean:
            return False, "empty"
        # 重名不让存：规则列表里两个同名，用户选不出哪个是哪个
        if any(r.id != rule_id and r.name == clean for r in self.rules):
            return False, "dup"
        rule.name = clean
        rule.updated = _now()
        return True, ""

    def restore_default(self) -> None:
        """把默认规则恢复出厂参数（名字和 id 保留）。"""
        fresh = default_rule()
        rule = self.get(DEFAULT_ID)
        if rule is None:
            self.rules.insert(0, fresh)
        else:
            fresh.name = rule.name
            index = self.rules.index(rule)
            self.rules[index] = fresh

    def restore_rule(self, rule_id: str) -> Optional[Rule]:
        """
        把任意一条规则恢复成"它最初的样子"，保留 id 和名字。

        - 默认规则 → 出厂参数（config 里的值）
        - 自定义规则 → 新建时的模板（也就是 add_blank 用的那份默认参数）

        两者内容其实同源（add_blank 就是从 default_rule 复制），
        区别只在 builtin 标记和名字要保留 —— 所以走同一条路径。
        """
        rule = self.get(rule_id)
        if rule is None:
            return None
        fresh = default_rule()
        fresh.id = rule.id
        fresh.name = rule.name
        fresh.builtin = rule.builtin
        fresh.updated = _now()
        self.rules[self.rules.index(rule)] = fresh
        return fresh

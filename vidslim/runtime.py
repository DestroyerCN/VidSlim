# -*- coding: utf-8 -*-
"""
应用配置的数据层。

**划分标准只有一条**：
    换一份完全不同的素材，这个参数还该是同一个值吗？
    是 → 应用配置（本文件）。不一定 → 压缩配置（presets.py）。

这里放跟**这台机器 / 这个使用者**有关的六件事：

| 字段 | 含义 | 为什么不是压缩配置 |
|---|---|---|
| `language` | 界面语言 | 跟素材无关 |
| `encoder` | 自动 / AV1 / HEVC | 由显卡能硬编什么决定，跟内容无关 |
| `encode_concurrency` | 同时压几个文件 | 显卡扛不扛得住，跟内容无关 |
| `probe_concurrency` | 扫描时同时读几个文件头 | ffprobe 的开销，跟内容无关 |
| `sample_concurrency` | 开工前同时估算几个 | 同上 |
| `priority` | 正常 / 低于正常 | 你同时要不要用电脑 |

设计约定（和 presets.py 一套）：
  - 只有一个方案 —— 没有列表、没有命名、没有新建/删除
  - 存 `<工具目录>\\runtime.json`，原子写（先 .tmp 再 os.replace）
  - 读坏了不崩：改名成 `runtime.json.bad` 留证，回默认值并让界面提示一句
  - **默认值全部从 config.py 读**，不在这里写死数字（否则改了标定值要改两处）
  - 手改 JSON 写了超范围的值 → 夹回边界并在界面提示，不静默吞掉
"""

import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

from . import config, gpu, i18n

SCHEMA_VERSION = 1
RUNTIME_FILE_NAME = "runtime.json"

ENCODERS = ("auto", "av1", "hevc")
PRIORITIES = ("normal", "below_normal")
# 配色方案：深色（默认）/ 浅色 / 跟随系统 / 自定义
# 自定义与前三者**并列** —— 选了自定义，明暗不再由系统或设置决定，
# 而是由自定义背景色的明度决定（见 web/theme.js 的 resolveMode）。
THEMES = ("dark", "light", "system", "custom")
# 界面语言：跟其余设置同一份文件，因为它同属"应用配置"
LANGUAGES = i18n.LANGUAGES

# 界面上的可选项（4 路是实测甜点，8 是上限；见 config.py 的注释）
ENCODE_CHOICES = (1, 2, 3, 4, 5, 6, 8)
PROBE_CHOICES = (4, 8, 12, 16)
SAMPLE_CHOICES = (2, 4, 6, 8)

# 合法区间（手改 JSON 时的夹取范围，比可选项宽 —— 写 7 不算错）
ENCODE_RANGE = (1, 8)
PROBE_RANGE = (1, 16)
SAMPLE_RANGE = (1, 8)


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------
# 配置本体
# --------------------------------------------------------------------------

@dataclass
class RuntimeConfig:
    """一台机器一份的运行条件。字段名就是 runtime.json 里的键名。"""

    # 界面语言：zh-CN / zh-TW / en（重启后生效）
    language: str = "zh-CN"
    encoder: str = "auto"            # auto / av1 / hevc
    encode_concurrency: int = 4
    probe_concurrency: int = 8
    sample_concurrency: int = 4
    priority: str = "normal"         # normal / below_normal
    # 悬浮通知同时显示几条（4~12）。纯界面偏好，换机器也不需要跟着变，
    # 但放在这里是因为目前只有一份应用配置，不再单开一个文件。
    notify_max: int = 6
    # 全部任务完成后自动关机（默认关；每次真正触发后自动复位成 False）
    auto_shutdown: bool = False
    # 打开「完成后关机」时不再弹确认框。
    # 默认 False —— 这是个有副作用的操作，第一次必须让用户看清说明。
    # 开关入口在「应用设置 → 界面 → 通知」，用户可以随时改回来，
    # 不能只存在 localStorage 里（那样勾一次就再也找不到了）。
    shutdown_confirm_skip: bool = False
    # 开机自启动（启动文件夹里的快捷方式）。
    # ⚠️ 这个值**不是权威来源** —— 实际状态以快捷方式文件在不在为准
    #    （用户可能自己在资源管理器里删掉），界面读的是 autostart.is_enabled()。
    #    存在这里只为随配置一起落盘、便于排查。
    autostart: bool = False
    # 启动后自动继续未完成的任务：启动时若队列里有待执行项就自动开始。
    resume_on_start: bool = False
    # 配色方案：dark（默认，现在的深色）/ light / system（跟着系统走）
    theme: str = "dark"
    # 自定义配色：空字符串表示"跟随明暗模式"，填了就覆盖。
    # 只开放两个源色 —— 其余灰阶、提亮层都由它们算出来（见 style.css 开头）。
    custom_bg: str = ""
    custom_accent: str = ""
    # 自定义文字色。空 = 按背景自动选深色或浅色（推荐，不会糊）
    custom_text: str = ""
    updated: str = ""

    # ---- 派生 ----

    def resolved_encoder(self) -> str:
        """
        auto 时按显卡定：支持 AV1 硬件编码就用 AV1，否则 HEVC。
        没有 N 卡也返回 hevc —— 本工具没有软件编码回退，猜错会在编码阶段
        失败，所以宁可保守（见 gpu.py）。
        """
        if self.encoder in ("av1", "hevc"):
            return self.encoder
        return "av1" if gpu.detect()["av1"] else "hevc"

    def codec_name(self) -> str:
        """ffmpeg 用的编码器名（av1_nvenc / hevc_nvenc）。"""
        return config.ENCODER_PROFILES[self.resolved_encoder()]["codec"]

    def encoder_label(self) -> str:
        """给人看的一句话：AV1（自动） / HEVC / AV1。"""
        enc = self.resolved_encoder().upper()
        return f"{enc}（自动）" if self.encoder == "auto" else enc

    def summary(self) -> str:
        """
        一行摘要（**界面文案，跟随语言**）。

        并发写成 `4/8/4`（编码/扫描/采样）而不是三个中文词 ——
        纯数字就不用为它再翻一遍。
        """
        return (f"{self.encoder_label()} · "
                f"{self.encode_concurrency}/{self.probe_concurrency}/"
                f"{self.sample_concurrency}")

    def summary_en(self) -> str:
        """英文摘要，**只给日志用**（日志一律英文，见 logger 头部约定）。"""
        enc = self.resolved_encoder().upper()
        label = f"{enc} (auto)" if self.encoder == "auto" else enc
        return (f"{label} | {self.encode_concurrency}/"
                f"{self.probe_concurrency}/{self.sample_concurrency}")

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        # 「完成后关机」不进配置文件。
        # 它是一次性授权（"这一批压完帮我关机"），不是长期偏好：
        # 存下来就会跨启动残留，用户开着它手动关了程序，下次启动
        # 等于授权被悄悄延续 —— 违背"每次都要用户当下手点"的前提。
        # 所以每次启动都从 False 开始，这里也不往外写。
        d.pop("auto_shutdown", None)
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RuntimeConfig":
        """只取认识的字段，缺的用默认值 —— 手改 JSON 漏字段不会炸。"""
        known = set(cls.__dataclass_fields__)
        kwargs = {k: v for k, v in (data or {}).items() if k in known}
        # 老版本可能把 auto_shutdown 存进过文件，读回来一律当关
        kwargs["auto_shutdown"] = False
        return cls(**kwargs)


def default_config() -> RuntimeConfig:
    """
    首次运行时的运行条件。

    并发数**不写死**：按当前机器的显卡推算（见 gpu.suggest_concurrency）。
    原来的 4/8/4 是在 RTX 4070 Ti + 8 核上标定的，写死给所有用户不合理 ——
    1660 跑 4 路会互相拖慢，4090 跑 4 路又没吃满（用户 2026-12-13 指出）。
    探测并发按 CPU 核数给，编码/采样按显卡代际给。

    推算失败（没有 N 卡 / 探测不到）时退回 config.py 的保守值，
    不会因为读不到硬件就崩。
    """
    try:
        sug = gpu.suggested_defaults()
    except Exception:
        sug = {}
    return RuntimeConfig(
        language=i18n.DEFAULT_LANGUAGE,
        encoder="auto",
        encode_concurrency=int(sug.get("encode", config.CONCURRENCY)),
        probe_concurrency=int(sug.get("probe", config.PROBE_CONCURRENCY)),
        sample_concurrency=int(sug.get("sample", config.SAMPLE_CONCURRENCY)),
        priority="below_normal" if config.NICE_PRIORITY == "below_normal" else "normal",
        updated=_now(),
    )


# --------------------------------------------------------------------------
# 校验 / 夹取
# --------------------------------------------------------------------------

def _clamp_int(value: Any, low: int, high: int, fallback: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(low, min(high, number))


def sanitize(cfg: RuntimeConfig) -> Tuple[RuntimeConfig, List[str]]:
    """
    把配置夹回合法区间。返回 (修好的配置, 改动说明)。

    说明会显示在界面上 —— 手改 JSON 写错了要让人知道被改了什么。
    """
    notes: List[str] = []

    def note(field_name: str, old: Any, new: Any) -> None:
        notes.append(f"{field_name}：{old} → {new}")

    if cfg.language not in LANGUAGES:
        note("语言", cfg.language, i18n.DEFAULT_LANGUAGE)
        cfg.language = i18n.DEFAULT_LANGUAGE

    if cfg.encoder not in ENCODERS:
        note("编码器", cfg.encoder, "auto")
        cfg.encoder = "auto"

    if cfg.priority not in PRIORITIES:
        note("优先级", cfg.priority, "normal")
        cfg.priority = "normal"

    defaults = default_config()
    for field_name, (low, high), fallback in (
            ("encode_concurrency", ENCODE_RANGE, defaults.encode_concurrency),
            ("probe_concurrency", PROBE_RANGE, defaults.probe_concurrency),
            ("sample_concurrency", SAMPLE_RANGE, defaults.sample_concurrency),
            ("notify_max", (4, 12), defaults.notify_max)):
        old = getattr(cfg, field_name)
        fixed = _clamp_int(old, low, high, fallback)
        if fixed != old:
            note(field_name, old, fixed)
            setattr(cfg, field_name, fixed)

    # 配色方案
    if cfg.theme not in THEMES:
        note("配色", cfg.theme, "dark")
        cfg.theme = "dark"

    # 自定义色：只接受 #rrggbb，写错就退回"跟随明暗模式"
    for field_name, label in (("custom_bg", "自定义背景色"),
                              ("custom_accent", "自定义强调色"),
                              ("custom_text", "自定义文字色")):
        raw = getattr(cfg, field_name, "")
        old = raw if isinstance(raw, str) else ""
        fixed = _clean_hex_color(raw)
        if fixed != old:
            note(label, old or "空", fixed or "跟随明暗")
        # 无论合不合法都写回字符串：手改 JSON 写了 null 也要变成 ""
        setattr(cfg, field_name, fixed)

    return cfg, notes


_HEX_RE = None


def _clean_hex_color(value: Any) -> str:
    """
    把用户给的颜色规整成 #rrggbb；不合法返回空串（= 跟随明暗模式）。

    只认 #rrggbb 和 #rgb 两种写法，其他一律拒绝 —— 这个值会直接写进
    CSS 变量，不能让它带进别的东西。
    """
    global _HEX_RE
    if not isinstance(value, str):
        return ""
    if _HEX_RE is None:
        import re
        _HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
    v = value.strip()
    if not _HEX_RE.match(v):
        return ""
    if len(v) == 4:
        v = "#" + "".join(ch * 2 for ch in v[1:])
    return v.lower()


# --------------------------------------------------------------------------
# 存取
# --------------------------------------------------------------------------

def _write_atomic(path: str, data: Dict[str, Any]) -> None:
    """先写临时文件再替换 —— 和 cache.py / presets.py 同一套做法。"""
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


class RuntimeStore:
    """runtime.json 的内存视图 + 读写。"""

    def __init__(self, path: Optional[str] = None):
        self.path = path or os.path.join(config.APP_DIR, RUNTIME_FILE_NAME)
        self.cfg = default_config()
        # 加载时发生了什么（坏文件恢复、字段夹取…），界面启动后提示一次
        self.load_notes: List[str] = []
        self.load()

    # ---- 读 ----

    def load(self) -> None:
        self.load_notes = []
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            # 首次运行：内存里就是默认值，不写盘
            self.cfg = default_config()
            return
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            self._quarantine(exc)
            return

        if not isinstance(data, dict):
            self._quarantine("顶层不是对象")
            return

        cfg, notes = sanitize(RuntimeConfig.from_dict(data))
        if notes:
            self.load_notes.append("运行配置：" + "；".join(notes))
        self.cfg = cfg

        # 手改 JSON 写错被夹取了 → 立刻存回修正后的值，别每次启动都提示一遍
        if notes:
            try:
                self.save()
            except Exception:
                pass

    def _quarantine(self, why: Any) -> None:
        """坏文件改名存证，然后回默认值。"""
        bad = self.path + ".bad"
        try:
            if os.path.isfile(self.path):
                if os.path.exists(bad):
                    os.remove(bad)
                os.replace(self.path, bad)
            self.load_notes.append(
                f"运行配置读不出来（{why}），已改名存为 {os.path.basename(bad)}，"
                f"本次使用默认值")
        except OSError:
            self.load_notes.append(f"运行配置读不出来（{why}），本次使用默认值")
        self.cfg = default_config()

    # ---- 写 ----

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "updated": _now(),
            **self.cfg.to_dict(),
        }

    def save(self) -> bool:
        """写盘。成功 True；写不进去 False（界面要提示，不能假装成功）。"""
        try:
            _write_atomic(self.path, self.to_dict())
            return True
        except OSError:
            return False

    # ---- 改 ----

    def replace(self, cfg: RuntimeConfig) -> None:
        """用一份新配置替换内存里的（还没落盘，要显式 save）。"""
        self.cfg = sanitize(cfg)[0]
        self.cfg.updated = _now()

    def restore_default(self) -> None:
        """恢复默认值（不落盘）。"""
        self.cfg = default_config()

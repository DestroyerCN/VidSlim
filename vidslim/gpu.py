# -*- coding: utf-8 -*-
"""
显卡能力探测（只回答一个问题：能不能硬编 AV1）。

为什么要单独一个模块：每条规则解析都要问一次"能不能硬编 AV1"，
而它要起子进程调 nvidia-smi（几百毫秒），所以结果必须缓存，全程只问一次。

判据（两条，先后降级）：
  1. `compute_cap`（需要较新的 nvidia-smi）—— 8.9 = Ada（40 系），
     12.0 = Blackwell（50 系）；AV1 硬编从 Ada 开始有
  2. 拿不到算力就退回**型号名**匹配：RTX 40xx / 50xx → AV1，其余 → HEVC

⚠️ 无 N 卡 / 无法调用 nvidia-smi 时**不报错**，按 HEVC 处理并在日志中记录一行。
本工具没有软件编码回退，判断错误的代价是编码阶段直接失败，因此采用保守策略。

注意：本模块的 nvidia-smi 查找与 logger.py 中的 `_find_nvidia_smi` 有若干行重复。
未合并的原因是 logger 反向依赖本模块的探测结果，合并会形成循环依赖 ——
以十行重复代码换取清晰的依赖方向，是合理的取舍。
"""

import os
import subprocess
from typing import Any, Dict, Optional

# 已知算力等级（nvidia-smi --query-gpu=compute_cap 的返回）
_CAP_ADA = 8.9          # RTX 40 系（AV1 硬编起点）
_CAP_BLACKWELL = 12.0   # RTX 50 系

# 型号名兜底：这些前缀/关键字说明是 40 系或更新的架构
_AV1_NAME_HINTS = (
    "RTX 40", "RTX 50", "RTX 40 SUPER", "RTX 50 SUPER",
    "L4", "L20", "L40", "RTX 6000 Ada", "RTX 5000 Ada", "RTX 4500 Ada",
    "RTX 4000 Ada", "RTX 2000 Ada",
)

_cache: Optional[Dict[str, Any]] = None


def _find_nvidia_smi() -> Optional[str]:
    """定位 nvidia-smi。优先 System32（64 位进程的真实路径）。"""
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    candidates = [
        os.path.join(root, "System32", "nvidia-smi.exe"),
        os.path.join(root, "Sysnative", "nvidia-smi.exe"),
        r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _query() -> Dict[str, str]:
    """问一次显卡的型号、算力和显存；问不到就返回空字典。

    显存（memory.total）是为了并发推荐里的「<4G 老卡降档」——
    以前那行判断拿到的永远是 vram_mb=0，等于死代码
    （2026-12-13 code review 的 M-1）。放在同一条 nvidia-smi 调用里取，
    不多起子进程。
    """
    exe = _find_nvidia_smi()
    if not exe:
        return {}
    try:
        res = subprocess.run(
            [exe, "--query-gpu=name,compute_cap,memory.total",
             "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = res.stdout.decode("utf-8", "replace").strip()
        if res.returncode != 0 or not text:
            return {}
        line = text.splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        name = parts[0] if parts else ""
        cap = None
        if len(parts) >= 2:
            try:
                cap = float(parts[1])
            except ValueError:
                cap = None
        vram_mb = 0
        if len(parts) >= 3:
            try:
                vram_mb = int(float(parts[2]))
            except ValueError:
                vram_mb = 0
        return ({"name": name, "cap": cap, "vram_mb": vram_mb}
                if name else {})
    except (OSError, subprocess.SubprocessError):
        return {}


def detect(refresh: bool = False) -> Dict[str, Any]:
    """
    返回显卡能力（结果缓存，全程只探测一次）。

    结构：
      name      显卡型号（"NVIDIA GeForce RTX 4070 Ti"），探测不到为空串
      cap       算力等级（8.9），拿不到为 None
      vram_mb   显存大小（MB），拿不到为 0
      av1       能否硬编 AV1
      hevc      能否硬编 HEVC（有 N 卡就算能，具体由 ffmpeg 再验一次）
      h264      能否硬编 H.264（同上，Kepler 起就支持）
      reason    判定依据，写日志用（一两句话）
    """
    global _cache
    if _cache is not None and not refresh:
        return _cache

    raw = _query()
    name = raw.get("name") or ""
    cap: Optional[float] = raw.get("cap")

    if not name:
        _cache = {
            "name": "", "cap": None, "vram_mb": 0,
            "av1": False, "hevc": False, "h264": False,
            "reason": "没检测到 nvidia-smi（没有 N 卡或驱动未装）",
        }
        return _cache

    if cap is not None:
        av1 = cap >= _CAP_ADA
        why = f"算力 {cap:g}" + ("（Ada 及以上，可硬编 AV1）" if av1
                                else "（低于 8.9，只能硬编 HEVC）")
    else:
        upper = name.upper()
        av1 = any(h.upper() in upper for h in _AV1_NAME_HINTS)
        why = "算力读不到，按型号名判断" + ("（40 系或更新）" if av1
                                        else "（早于 40 系）")

    # h264：NVENC 从 Kepler（算力 3.x）起就支持，有 N 卡就算能。
    # 实际能不能用由 ffmpeg 再验一次（见 encoder.py 的可用性探测）。
    _cache = {"name": name, "cap": cap,
              "vram_mb": int(raw.get("vram_mb") or 0),
              "av1": av1, "hevc": True, "h264": True, "reason": why}
    return _cache


def reset_cache() -> None:
    """测试用：清掉缓存，让下一次 detect() 重新探测。"""
    global _cache
    _cache = None


# --------------------------------------------------------------------------
# 并发默认值推算
# --------------------------------------------------------------------------
#
# 2026-12-13 用户指出：设置页把「4 / 8 / 4」标成"推荐"，但这套值是
# **在 RTX 4070 Ti + 8 核机器上标定出来的**，写死给所有用户并不合理 ——
# 1660 跑 4 路会互相拖慢，4090 跑 4 路又没吃满。
#
# 改成按显卡推算。依据：
# · NVENC 是**硬件单元**，一路编码占一个。数量由芯片决定，
#   和显存/CPU 无关 —— 8 路 AV1 的瓶颈永远在编码器，不在别处。
# · 消费级 GeForce 从 2023 年起驱动放宽到 8 路，但**实际并发能力**
#   受芯片 NVENC 数量限制（1~3 个不等），社区实测 4~5 路是稳态上限。
# · 显存：实测 4 路 AV1 占 3.4G，单路 2.0G —— 每路增量约 0.4G，
#   12G 卡完全够，8G 卡跑 6 路也只是 4G 左右。显存不是硬约束。
#
# 所以按"算力代际"给档，并受显存下限保护（<4G 的老卡给 2）。

# 设置页下拉里真正能选的值。
#
# **这张表是权威**：suggest_concurrency() 的返回值必须落在里面，
# 否则界面会出现"推荐了一个选不了的数"（2026-12-13 真踩过：
# 推算给 3，但下拉只有 8/6/4/2，那个 3 在界面上根本不存在）。
# _dev/test_concurrency_suggest.py 会逐项核对两边一致。
#
# 范围依据（2026-12 实际硬件调研，见 CHANGELOG.md 的"并发档位调研"）：
# · 下限 2：1 路等于没有并行，直接不跑更快，没有使用场景
# · 上限 8：GeForce 驱动会话上限已是 12（2025-11 起，驱动 591.44+），
#   但**本项目场景的瓶颈不是会话数**，是磁盘 I/O + 解码 + 编码器三方争抢。
#   作者 4070 Ti（2 个 NVENC）实测 4 路吞吐 29×、5 路反而降到 27×，
#   远低于"N 引擎 × 5 路"的理论饱和点（理论上 2 引擎能到 10 路）。
#   再高的档位在本工具的真实负载下只会有害无益，故封顶 8。
# · 2~8 连续：推算值能精确命中，用户也能微调
CONCURRENCY_CHOICES = {
    "encode": (2, 3, 4, 5, 6, 7, 8),
    "probe": (2, 3, 4, 5, 6, 7, 8, 12),
    "sample": (2, 3, 4, 5, 6, 7, 8),
}

# 各型号的 NVENC 引擎数（NVIDIA 官方 Video Encode Support Matrix, 2026-10 版）。
#
# 为什么需要这张表：**引擎数才是编码吞吐的真实上限**，比"算力等级"准得多。
# 同一个 Ada 世代里，4060 只有 1 个引擎、4090 有 2 个，能力差一倍，
# 光看 compute_cap（都是 8.9）区分不出来。
#
# 会话上限（12 路）对所有 GeForce 相同，不构成差异，所以不建表。
#
# ⚠️ 用**列表**而不是 {引擎数: (型号...)} 的字典：
# 同一个引擎数会在多个系列出现（50 系和 40 系都有 1 引擎的型号），
# 用字典当键会互相覆盖 —— 2026-12-13 就这么错过一次：
# 50 系的 1 引擎条目盖掉了 2 引擎条目，RTX 5080 被判成 1 引擎。
# 元组按"型号名长度降序"排，保证 RTX 4070 TI 不会被 RTX 4070 抢先。
_NVENC_ENGINES = (
    # (型号关键字, 引擎数)
    ("RTX 5090", 3),
    ("RTX 5080", 2), ("RTX 5070 TI", 2),
    ("RTX 5070", 1), ("RTX 5060 TI", 1), ("RTX 5060", 1), ("RTX 5050", 1),
    ("RTX 4090", 2), ("RTX 4080", 2), ("RTX 4070 TI", 2),
    ("RTX 4070", 1), ("RTX 4060 TI", 1), ("RTX 4060", 1), ("RTX 4050", 1),
    # 30 / 20 / GTX 16 系：全部只有 1 个引擎（含 3090 Ti，没有例外）
    ("RTX 3090", 1), ("RTX 3080", 1), ("RTX 3070", 1), ("RTX 3060", 1),
    ("RTX 3050", 1),
    ("RTX 2080", 1), ("RTX 2070", 1), ("RTX 2060", 1),
    ("GTX 1660", 1), ("GTX 1650", 1), ("GTX 1630", 1),
)

# 每引擎能扛几路「本工具这种负载」（1080p 视频转码，含解码 + 磁盘写）
#
# 理论值（社区实测 1080p30 纯编码）：单引擎约 5 路饱和。
# 但本工具是**转码**不是纯编码：还要解码、还要写盘，实测 4070 Ti
# （2 引擎）在 4 路就到顶，5 路下降 —— 相当于每引擎 2 路。
# 取 2 而非 5，采用保守策略：多开一路反而拖慢全部，比少开一路更糟。
_TARGET_ENCODES_PER_ENGINE = 2
_ENGINE_ENCODE_CAP = 8      # 再高对本工具的场景无意义（见 CONCURRENCY_CHOICES 注释）


def nvenc_engines(name: str) -> int:
    """
    按型号名推断 NVENC 引擎数。认不出来时返回 1（最保守）。

    nvidia-smi 不提供这个字段，只能查表。
    按"匹配到的型号名最长"取胜：`RTX 4070 TI` 必须命中 2 引擎那条，
    不能被 `RTX 4070` 的 1 引擎抢先。
    """
    upper = (name or "").upper()
    if not upper:
        return 1
    best_len, best_n = 0, 1
    for key, count in _NVENC_ENGINES:
        if key in upper and len(key) > best_len:
            best_len, best_n = len(key), count
    return best_n


def _nearest(value: int, choices) -> int:
    """取选项集合里离 value 最近的那个（距离相同取小的）。"""
    return min(choices, key=lambda c: (abs(c - value), c))


# 各厂家硬件编码器的并发能力（2026-12 调研数据）
#
# 三家的"引擎"概念不同名但作用相同：
#   NVIDIA  NVENC 引擎    5090=3、4080/4070Ti/5080/5070Ti=2、其余=1
#   AMD     VCN 媒体引擎  RDNA3/4 高端=2（Dual Media Engine）、低端=1
#   Intel   MFX 引擎      Arc B580/B570=2、A380 及以上=2、核显 Xe2=1
#
# 三家的**会话数限制**都不是瓶颈了：NVIDIA GeForce 12 路（2025-11 起，
# 驱动 591.44+）、AMD 驱动不设限、Intel 驱动不设限。
#
# 但本工具的负载是**转码**不是纯编码（还要解码 + 写盘），实测 4070 Ti
# （2 引擎）4 路最优、5 路下降。所以取每引擎 2 路，而不是理论饱和的 5 路。
_VENDOR_ENGINES_DEFAULT = {
    "nvidia": 1,     # 型号查表，见 nvenc_engines()
    "amd": 1,        # 无型号表，按最保守给；高端双引擎走下面的 +1 规则
    "intel": 1,
}

# AMD / Intel 的型号 → 引擎数。只收能确定的高端型号，
# 认不出来的按 1 引擎（保守）。这两家的产品线命名比 NVIDIA 乱得多，
# 不做穷举，只保证"已知的双引擎型号不被低估"。
_OTHER_ENGINES = (
    # AMD RDNA3 / RDNA4 高端：Dual Media Engine
    ("RX 7900", 2), ("RX 7800", 2), ("RX 9070", 2), ("RX 9080", 2),
    # Intel Arc 独显：A380 及以上、B 系列均为双 MFX
    ("ARC A770", 2), ("ARC A750", 2), ("ARC A580", 2), ("ARC A380", 2),
    ("ARC B580", 2), ("ARC B570", 2),
)


def _other_engines(name: str) -> int:
    """AMD / Intel 的编码引擎数，按型号名查表，认不出按 1。"""
    upper = (name or "").upper()
    for key, count in _OTHER_ENGINES:
        if key in upper:
            return count
    return 1


def suggest_concurrency(cap: Optional[float] = None,
                        vram_mb: int = 0,
                        name: str = "",
                        hw_vendor: str = "nvidia",
                        cpu_count: Optional[int] = None) -> Dict[str, int]:
    """
    按硬件推算三个并发的建议值。

    **依据是"哪家的硬件编码器在用"，不是"有没有 N 卡"**：

    nvidia / amd / intel（硬件编码可用）
        并发天花板在**编码引擎数**，不在 CPU。
        编码路数 = 引擎数 × 2（转码负载下的经验值，见模块注释）。
        NVIDIA 有精确的型号表；AMD / Intel 只识别已知的双引擎型号。

    sw（无可用硬件编码，落到 libsvtav1 / libx265 / libx264）
        吃的是 CPU。编码路数按核心数给，且**不追求吃满** ——
        软件编码下开太多路只会让每路都变慢，总吞吐未必提升，
        而 CPU 占满会让整机卡顿。

    cpu_count 只为测试注入，正常调用不传。
    """
    cpu = cpu_count or os.cpu_count() or 4
    vendor = (hw_vendor or "sw").lower()

    if vendor in ("nvidia", "amd", "intel"):
        # 引擎数：NVIDIA 查 nvenc_engines，其余查 _other_engines
        if vendor == "nvidia":
            engines = nvenc_engines(name)
        else:
            engines = _other_engines(name)

        enc = engines * _TARGET_ENCODES_PER_ENGINE
        enc = min(enc, _ENGINE_ENCODE_CAP)

        # 显存回退：<4G 的旧卡不适用，单路 1080p 编码需约 2G
        if vram_mb and vram_mb < 4096:
            enc = min(enc, 2)

        # 采样：真跑 ffmpeg，比探测重得多，跟编码同档
        # 上限 4 是**推算**的克制，不是选项的限制：下拉给到 8，用户可自调。
        sample = max(2, min(enc, 4))
    else:
        # 软件编码：留出余量给系统与播放，不占满核心
        enc = max(2, min(cpu // 3, 4))
        sample = max(2, min(enc, 3))

    # 探测：ffprobe 主要等 I/O，不吃 GPU，按核数给
    probe = 8 if cpu >= 8 else (6 if cpu >= 6 else 4)

    return {
        "encode": _nearest(enc, CONCURRENCY_CHOICES["encode"]),
        "probe": _nearest(probe, CONCURRENCY_CHOICES["probe"]),
        "sample": _nearest(sample, CONCURRENCY_CHOICES["sample"]),
    }


def detect_hw_vendor() -> str:
    """
    这台机器实际能用哪家的硬件编码器。返回 nvidia / amd / intel / sw。

    **用 encoder.can_encode 真编一帧判断**，不是按"装了什么卡"猜：
    装了驱动但编码器跑不起来（缺 nvcuda.dll、驱动太旧、AMF 未注册）
    时实际会走软件编码，这时按 CPU 给才合理。

    优先级和 ENCODER_CANDIDATES 一致 —— 用实际会被选中的那个，
    推算的并发才和真正跑的编码器对得上。
    """
    try:
        from . import encoder
        # 只看 AV1 与 HEVC 就够：任一条能跑就说明该家硬件可用
        for hw in ("av1_nvenc", "hevc_nvenc", "av1_amf", "hevc_amf",
                   "av1_qsv", "hevc_qsv"):
            if encoder.can_encode(hw):
                return encoder.encoder_vendor(hw)
    except Exception:
        pass
    return "sw"


def suggested_defaults() -> Dict[str, int]:
    """
    当前机器该用的并发默认值。带缓存，启动时调一次就够。
    """
    try:
        d = detect()
    except Exception:
        d = {}

    return suggest_concurrency(
        cap=d.get("cap"),
        vram_mb=int(d.get("vram_mb") or 0),
        name=d.get("name") or "",
        hw_vendor=detect_hw_vendor(),
    )

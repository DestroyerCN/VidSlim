# -*- coding: utf-8 -*-
"""
显卡能力探测（只回答一个问题：能不能硬编 AV1）。

为什么要单独一个模块：每条规则解析都要问一次"能不能硬编 AV1"，
而它要起子进程调 nvidia-smi（几百毫秒），所以结果必须缓存，全程只问一次。

判据（两条，先后降级）：
  1. `compute_cap`（需要较新的 nvidia-smi）—— 8.9 = Ada（40 系），
     12.0 = Blackwell（50 系）；AV1 硬编从 Ada 开始有
  2. 拿不到算力就退回**型号名**匹配：RTX 40xx / 50xx → AV1，其余 → HEVC

⚠️ 没有 N 卡 / 调不到 nvidia-smi 时**不报错**，按 HEVC 处理并在日志里留一行。
本工具没有软件编码回退，猜错的代价是编码阶段直接失败，所以宁可保守。

注意：这里的 nvidia-smi 查找和 logger.py 里的 `_find_nvidia_smi` 重复了几行。
不合并是因为 logger 反过来依赖本模块的探测结果，合并会形成环 —— 重复
十行代码换一个干净的依赖方向，值。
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
    """问一次显卡的型号和算力；问不到就返回空字典。"""
    exe = _find_nvidia_smi()
    if not exe:
        return {}
    try:
        res = subprocess.run(
            [exe, "--query-gpu=name,compute_cap",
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
        return {"name": name, "cap": cap} if name else {}
    except (OSError, subprocess.SubprocessError):
        return {}


def detect(refresh: bool = False) -> Dict[str, Any]:
    """
    返回显卡能力（结果缓存，全程只探测一次）。

    结构：
      name      显卡型号（"NVIDIA GeForce RTX 4070 Ti"），探测不到为空串
      cap       算力等级（8.9），拿不到为 None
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
            "name": "", "cap": None, "av1": False, "hevc": False, "h264": False,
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
    _cache = {"name": name, "cap": cap, "av1": av1, "hevc": True,
              "h264": True, "reason": why}
    return _cache


def reset_cache() -> None:
    """测试用：清掉缓存，让下一次 detect() 重新探测。"""
    global _cache
    _cache = None

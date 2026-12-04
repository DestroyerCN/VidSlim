# -*- coding: utf-8 -*-
"""
压缩过程中的硬件指标统计（给报告用）。

记录三项的峰值 / 谷值 / 平均值：
    · NVENC  显卡编码单元负载（%）
    · 写入   本程序 ffmpeg 子进程的写入速率（MB/s）
    · 倍速   已完成部分的总片长 ÷ 总耗时（x）

**口径**：
· 只统计**有效采样点** —— 没有 ffmpeg 在跑（空闲、暂停、批次之间）时不采样，
  所以暂停时间天然被排除，和「压缩用时」的口径一致。
· 首轮写入速率拿不到差值（procstat 需要两次读数），不记为 0，直接跳过 ——
  否则谷值会被一个假 0 拉到底。
· 峰值/谷值只对**同一批次**有意义：批次重新开始时清零（`start()`）。

不在这里做任何格式化：给报告层留下数值，格式由 report.py 统一决定。
"""

import threading
from typing import Dict, List, Optional


class HwStats:
    """三项指标的累积统计。线程安全（采样线程写，界面线程读）。"""

    KEYS = ("enc", "io", "speed")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._values: Dict[str, List[float]] = {k: [] for k in self.KEYS}
        self._samples = 0

    def start(self) -> None:
        """新批次开始：清空上一批的累积。"""
        with self._lock:
            self._values = {k: [] for k in self.KEYS}
            self._samples = 0

    def add(self, enc: Optional[float] = None,
            io: Optional[float] = None,
            speed: Optional[float] = None) -> None:
        """
        记一个采样点。None 表示这次没量到（不计入，也不当 0）。

        三项分别独立累积：某一次只有 NVENC 有值也能用，
        不会因为写入还没算出来就丢掉整条。
        """
        with self._lock:
            for key, value in (("enc", enc), ("io", io), ("speed", speed)):
                if value is None:
                    continue
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    continue
                self._values[key].append(number)
            self._samples += 1

    def summary(self, key: str) -> Optional[Dict[str, float]]:
        """
        单项统计：{min, max, avg, n}。一个有效点都没有时返回 None。

        平均用算术平均（不加权）：采样间隔固定，各点权重相同。
        """
        with self._lock:
            values = list(self._values.get(key) or [])
        if not values:
            return None
        return {
            "min": min(values),
            "max": max(values),
            "avg": sum(values) / len(values),
            "n": float(len(values)),
        }

    @property
    def samples(self) -> int:
        with self._lock:
            return self._samples

    def has_any(self) -> bool:
        with self._lock:
            return any(self._values.values())

    def clear(self) -> None:
        """彻底清空（退出、清数据时用）。"""
        self.start()

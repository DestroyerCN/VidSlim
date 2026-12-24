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

**时间序列**（2026-12-23）：
· 每次采样除了累加数值，还带一个「相对起点的秒数」记进 `_times`；
  报告页的折线图按这个折算成横向进度（0%→100%）。
· 粒度不写死：点数太多时按时间分桶取平均，桶数上限 120（约 4px 一个点）。
  分桶按时长自适应（见 `_bucket_sec`）—— 短任务用细粒度、长任务用粗粒度，
  两类任务的点数大致一致，形状才有可比性。

不在这里做任何格式化：给报告层留下数值，格式由 report.py 统一决定。
"""

import threading
from typing import Dict, List, Optional

# 曲线最多几个点（超过就分桶合并）。120 个点铺在约 500px 宽的图上
# ≈ 4px 一个点，够画出形状，又不会让 SVG 路径过长。
MAX_POINTS = 120


class HwStats:
    """各项指标的累积统计。线程安全（采样线程写，界面线程读）。

    三组数据：
      · 曲线三项（enc / io / speed）—— 报告页折线图用，各自一组点列
      · 显卡硬件三项（dec / temp / power / vram）—— 只在悬停详细小窗里
        显示当前值，**不画曲线**（第四条线会把图挤乱，2026-12-24 定）
      · 统一按「相对起点秒数」记时间，points() 才能折算成进度百分比
    """

    # 折线图的三条线
    KEYS = ("enc", "io", "speed")
    # 详细小窗附带的硬件项（不进曲线，只做统计与当前值）
    HWD_KEYS = ("dec", "temp", "power", "vram")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        all_keys = self.KEYS + self.HWD_KEYS
        self._values: Dict[str, List[float]] = {k: [] for k in all_keys}
        # 与 _values 平行的「相对起点秒数」。每项各自一个列表：
        # 某项这次没采到（None）就不往它的列表里加，保持一一对应。
        self._times: Dict[str, List[float]] = {k: [] for k in all_keys}
        self._samples = 0
        # 基准时刻（第一次采样时的 at）。用 None 而不是 0 —— 第一个采样点
        # 的 at 常常正好是 0.0，拿 0 当"未初始化"的哨兵会让第二次又重设基准，
        # 于是前两个点的进度都是 0（2026-12-23 发现）。
        self._t0: Optional[float] = None

    def start(self) -> None:
        """新批次开始：清空上一批的累积。"""
        with self._lock:
            all_keys = self.KEYS + self.HWD_KEYS
            self._values = {k: [] for k in all_keys}
            self._times = {k: [] for k in all_keys}
            self._samples = 0
            self._t0 = None

    def add(self, enc: Optional[float] = None,
            io: Optional[float] = None,
            speed: Optional[float] = None,
            dec: Optional[float] = None,
            temp: Optional[float] = None,
            power: Optional[float] = None,
            vram: Optional[float] = None,
            at: Optional[float] = None) -> None:
        """
        记一个采样点。None 表示这次没量到（不计入，也不当 0）。

        各项分别独立累积：某一次只有 NVENC 有值也能用，
        不会因为写入还没算出来就丢掉整条。

        at 是「距批次起点的秒数」（单调时钟差）。不给就按上一次的时间
        往后 +5 秒（采样周期）；第一次给 0。
        """
        with self._lock:
            if at is None:
                at = (self._times["enc"][-1] + 5.0
                      if self._times["enc"] else 0.0)
            if self._t0 is None:
                self._t0 = float(at)
            rel = max(0.0, float(at) - self._t0)
            for key, value in (("enc", enc), ("io", io), ("speed", speed),
                               ("dec", dec), ("temp", temp),
                               ("power", power), ("vram", vram)):
                if value is None:
                    continue
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    continue
                self._values[key].append(number)
                self._times[key].append(rel)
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

    def points(self, key: str, n: int = MAX_POINTS) -> Optional[List[List[float]]]:
        """
        折线图用的点列：`[[横向进度 0~100, 值], ...]`。

        横轴是**进度百分比**而不是绝对时间：
          10 小时与 15 分钟的任务都把整条横轴铺满，形状直接可比。
        点数超过 n 时按时间分桶取平均（桶等宽）；返回 None 表示没数据。
        """
        with self._lock:
            vals = list(self._values.get(key) or [])
            ts = list(self._times.get(key) or [])
        if not vals:
            return None
        if len(ts) != len(vals):
            # 理论上不会发生（add 里成对 append）；万一错位就按索引近似，
            # 不能因为一个数据异常把整个报告炸掉。
            ts = [float(i) for i in range(len(vals))]
        span = ts[-1] - ts[0] if len(ts) > 1 else 0.0
        if span <= 0:
            return [[50.0, round(vals[0], 4)]]
        if len(vals) <= n:
            return [[round((t - ts[0]) / span * 100.0, 2), round(v, 4)]
                    for t, v in zip(ts, vals)]
        # 分桶：把 [ts[0], ts[-1]] 等分成 n 段，每段取平均值。
        # 桶内可能为空（那几个 5 秒没采到），跳过而不是补 0。
        buckets: List[List[float]] = [[0.0, 0.0] for _ in range(n)]  # [和, 个数]
        for t, v in zip(ts, vals):
            idx = min(n - 1, int((t - ts[0]) / span * n))
            b = buckets[idx]
            b[0] += v
            b[1] += 1
        out: List[List[float]] = []
        for i, (total, cnt) in enumerate(buckets):
            if cnt <= 0:
                continue
            center = (i + 0.5) / n * 100.0
            out.append([round(center, 2), round(total / cnt, 4)])
        return out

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

# -*- coding: utf-8 -*-
"""
只统计**本程序自己启动的 ffmpeg / ffprobe 子进程**的占用。

为什么要单独做：任务管理器里的"CPU 100%"是整机口径，而这里关心的是
"VidSlim 现在吃了多少"。整机 CPU 里大部分可能是浏览器，看整机数判断
不了压片本身的负载。

做法：子进程启动时把 PID 记进集合（track），结束时注销（untrack）；
采样时对集合里的 PID 逐个问 Windows 要 CPU 时间和内存，加起来。

  CPU   用 GetProcessTimes（内核态 + 用户态的累计 CPU 时间）
        必须两次采样取差值才有意义，因此内部保留上一次的样本；
        刚启动、尚无历史样本的进程，改用「累计 CPU ÷ 已运行秒数」作为回退值，
        使新进程第一轮即可出数、不显示为 0；但仅在存活满 1 秒后才采用该算法
        （启动数十毫秒时累计 CPU 尚未累积，相除结果为 0.0%，该情况不作上报）。
        最后除以逻辑核数归一 —— 与任务管理器对应列的口径一致
        （单进程占满一核 = 100% ÷ 16 核 ≈ 6%）。
  内存   用 GetProcessMemoryInfo 的工作集（WorkingSet），全部累加。

无法获取的项：
  · **GPU 利用率无法按进程获取** —— nvidia-smi 仅提供整机 utilization.gpu。
  · **显存同样无法按进程获取** —— --query-compute-apps 可列出 PID，但 WDDM
    模式下 used_memory 恒为 [N/A]。
    因此 GPU 两项（利用率 / 显存）只能采用整机数值，界面会加以说明。

非 Windows 平台全部返回 None，界面显示 "-"，不影响其他功能。
"""

import os
import threading
import time
from typing import Dict, List, Optional, Set

_lock = threading.Lock()
_pids: Set[int] = set()

# pid -> (累计 CPU 秒, 采样时的墙钟秒)
_last: Dict[int, tuple] = {}

# pid -> ((读字节, 写字节), 采样时的墙钟秒)。与 _last 分开存：
# 它是另一个 API 的另一组数，混在一起容易读错位置。
_last_io: Dict[int, tuple] = {}
_last_io_ts: Dict[int, float] = {}

# 上一轮所有存活进程的**累计写入字节合计** + 时间戳。
# 用于覆盖"两次采样之间进程已全部轮换"的情况：
# 单文件压缩耗时不足 5 秒（一个采样周期）时，PID 每轮都会变化，按 PID 差值无法得出数值。
# 合计值相减仍然成立 —— 进程轮换不影响"该时间段内的总写入量"。
_last_total_write = {"bytes": 0, "ts": 0.0}

# 进程存活满该时长后才采用「累计 CPU ÷ 已运行秒数」作为回退（见 sample 注释）
_MIN_AGE = 1.0

_WINDOWS = os.name == "nt"

if _WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _FILETIME(ctypes.Structure):
        _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]

    class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _psapi = ctypes.WinDLL("psapi", use_last_error=True)

    # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
    _ACCESS = 0x1000 | 0x0400 | 0x0010

    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE,
                                     ctypes.POINTER(_FILETIME),
                                     ctypes.POINTER(_FILETIME),
                                     ctypes.POINTER(_FILETIME),
                                     ctypes.POINTER(_FILETIME)]
    _k32.GetProcessTimes.restype = wintypes.BOOL
    _psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(_PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    _psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    _k32.GetProcessIoCounters.argtypes = [wintypes.HANDLE,
                                          ctypes.POINTER(_IO_COUNTERS)]
    _k32.GetProcessIoCounters.restype = wintypes.BOOL

    # FILETIME 的零点比 Unix 早这么多个 100ns
    _FT_EPOCH = 116444736000000000

    def _ticks(ft: "_FILETIME") -> int:
        return (ft.hi << 32) | ft.lo

    def _unix(ft: "_FILETIME") -> float:
        return (_ticks(ft) - _FT_EPOCH) / 1e7

    def _cores() -> int:
        return os.cpu_count() or 1

    def _one(pid: int) -> Optional[tuple]:
        """
        问一个进程要 (累计 CPU 秒, 已运行秒, 工作集字节, 读写字节)。拿不到
        返回 None（进程刚退出、权限不够都算）。

        IO 四个计数里只有读/写传输量有用；字节数是**累计值**，速率要两次
        采样取差值。
        """
        handle = _k32.OpenProcess(_ACCESS, False, pid)
        if not handle:
            return None
        try:
            born, exit_, kernel, user = (_FILETIME(), _FILETIME(),
                                         _FILETIME(), _FILETIME())
            if not _k32.GetProcessTimes(handle, ctypes.byref(born),
                                        ctypes.byref(exit_),
                                        ctypes.byref(kernel),
                                        ctypes.byref(user)):
                return None
            pmc = _PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
            mem = 0
            if _psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc),
                                           ctypes.sizeof(pmc)):
                mem = pmc.WorkingSetSize
            io_r = io_w = 0
            counters = _IO_COUNTERS()
            if _k32.GetProcessIoCounters(handle, ctypes.byref(counters)):
                io_r = int(counters.ReadTransferCount)
                io_w = int(counters.WriteTransferCount)
            cpu = (_ticks(kernel) + _ticks(user)) / 1e7
            return cpu, time.time() - _unix(born), mem, (io_r, io_w)
        except Exception:
            return None
        finally:
            _k32.CloseHandle(handle)

else:  # 非 Windows：不采集，界面显示 "-"
    _cores = lambda: 1      # noqa: E731
    _one = lambda pid: None  # noqa: E731


# --------------------------------------------------------------------------
# PID 登记
# --------------------------------------------------------------------------

def track(pid: int) -> None:
    """子进程起来了，开始算它的账。"""
    if not pid:
        return
    with _lock:
        _pids.add(int(pid))


def untrack(pid: int) -> None:
    """子进程结束了，别再算它（PID 会被系统回收给别的进程）。"""
    with _lock:
        _pids.discard(int(pid))
        _last.pop(int(pid), None)


def tracked_count() -> int:
    with _lock:
        return len(_pids)


def reset() -> None:
    """清空（测试用）。"""
    with _lock:
        _pids.clear()
        _last.clear()


# --------------------------------------------------------------------------
# 采样
# --------------------------------------------------------------------------

def sample() -> Dict[str, Optional[float]]:
    """
    采一次。返回：

      cpu       子进程 CPU 合计（%，任务管理器口径，可能超过 100）
      mem_mb    子进程内存合计（MB）
      count     实际采到的进程数
      procs     每个进程各自的 CPU%（按 pid 升序），界面想分开显示时用
      io_write  子进程写入速率（MB/s），两次采样取差值；首轮为 None
      io_read   子进程读取速率（MB/s），同上

    没有任何子进程时 cpu=0.0、mem_mb=0.0、count=0 —— 由调用方决定
    是显示 0 还是显示 "-"。**刚起不到 1 秒的进程不计入 count**（还没法量，
    见上面 _MIN_AGE），所以开跑的头一轮 count 可能是 0，界面显示 "-" 是对的。
    内存不受这个限制：工作集随时都是准的，年轻进程的内存照样算进去。
    """
    with _lock:
        pids: List[int] = sorted(_pids)

    if not pids:
        with _lock:
            _last.clear()
            _last_io.clear()
            # 合计也要清：不然空闲之后的第一次采样会把"空闲期间没写"
            # 和"上一批写完了"混成一个跨越大段时间的差值
            _last_total_write["bytes"] = 0
            _last_total_write["ts"] = 0.0
        return {"cpu": 0.0, "mem_mb": 0.0, "count": 0, "procs": [],
                "io_write": None, "io_read": None}

    if not _WINDOWS:
        return {"cpu": None, "mem_mb": None, "count": 0, "procs": [],
                "io_write": None, "io_read": None}

    wall = time.time()
    cores = _cores()
    total_cpu = 0.0
    total_mem = 0
    per: List[float] = []
    alive: Dict[int, tuple] = {}
    # IO 速率只统计**前后两轮均存在的同一批 PID**：进程刚启动或刚结束时，
    # 差值中包含进程生命周期内的累计值，会得到明显偏大的异常峰值。
    io_w_sum = 0
    io_r_sum = 0
    io_dt = 0.0
    io_now: Dict[int, tuple] = {}
    # 本轮所有存活进程的累计写入合计（字节）。给"进程轮换"兜底用，见模块头。
    write_total_now = 0

    for pid in pids:
        got = _one(pid)
        if got is None:
            continue
        cpu, _age, mem, (io_r, io_w) = got
        total_mem += mem
        alive[pid] = (cpu, wall)
        io_now[pid] = ((io_r, io_w), wall)

        prev = _last_io.get(pid)
        if prev is not None:
            prev_bytes, prev_ts = prev
            dt = wall - prev_ts
            if dt > 0.05:
                io_w_sum += max(0, io_w - prev_bytes[1])
                io_r_sum += max(0, io_r - prev_bytes[0])
                io_dt = max(io_dt, dt)
        write_total_now += io_w

        pct = None
        prev = _last.get(pid)
        if prev is not None:
            d_cpu = cpu - prev[0]
            d_wall = wall - prev[1]
            if d_wall > 0.05 and d_cpu >= 0:
                pct = d_cpu / d_wall / cores * 100.0
        if pct is None or pct <= 0.0:
            # 两种"差值法无法得出数值"的情况，均采用「启动至今的平均占用」作为回退：
            #   · 新出现的进程尚无历史样本
            #   · 进程在这 5 秒内刚好结束（差值为 0）
            # 若不作回退，任务轮换时会显示 0%，与实际状态不符。
            #
            # 但**存活时间过短的进程不可回退**：其启动仅数十毫秒，累计 CPU 尚未累积，
            # cpu/age 相除结果为 0.0%，导致开始后 5 秒内界面持续显示"0.0%"，
            # 与实际满载状态不符。该情况本轮**不作上报**（count 也不计入），
            # 界面显示 "-"，下一轮取得差值后正常输出。
            if _age < _MIN_AGE:
                continue
            if _age > 0.2:
                pct = cpu / _age / cores * 100.0
        if pct is None:
            pct = 0.0

        pct = max(0.0, min(999.0, pct))
        per.append(pct)
        total_cpu += pct

    # ---- 写入速率 ----
    # 优先按 pid 差值（最准：只算同一批进程的真实增量）。
    # 但 pid 差值经常拿不到有意义的数：
    #   · 单文件压不到一个采样周期 → PID 每轮都换，一个都匹配不上
    #   · ffmpeg 把数据攒在缓冲区，某一轮恰好没落盘 → 差值是 0
    # 这两种情况都退到"合计字节差值"，它跨进程轮换仍然成立。
    io_rate = None
    if io_dt > 0 and io_w_sum > 0:
        io_rate = io_w_sum / io_dt / 1048576
    if io_rate is None:
        prev_total = _last_total_write
        dt = wall - prev_total["ts"]
        # 要求上一轮确实有进程、且记过非零累计值：
        # 否则首轮会把"从 0 增至较大值"计算为异常峰值
        if prev_total["ts"] > 0 and dt > 0.05 and prev_total["bytes"] > 0:
            delta = write_total_now - prev_total["bytes"]
            # 进程结束时累计值会消失，delta 为负 → 这一轮不报
            if delta >= 0:
                io_rate = delta / dt / 1048576

    with _lock:
        _last.clear()
        _last.update(alive)
        _last_io.clear()
        _last_io.update(io_now)
        _last_io_ts.clear()
        _last_io_ts.update({pid: wall for pid in io_now})
        _last_total_write["bytes"] = write_total_now
        _last_total_write["ts"] = wall if write_total_now else 0.0

    return {
        "cpu": round(total_cpu, 1),
        "mem_mb": round(total_mem / (1024 * 1024), 1),
        "count": len(per),
        "procs": [round(p, 1) for p in per],
        "io_write": round(io_rate, 1) if io_rate is not None else None,
        "io_read": (round(io_r_sum / io_dt / 1048576, 1)
                    if io_dt > 0 else None),
    }

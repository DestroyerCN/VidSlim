# -*- coding: utf-8 -*-
"""
运行日志 & 闪退取证。

无控制台的 GUI 程序闪退时进程直接消失，try/except 来不及跑，stderr 也无处
可去。四条互补手段，缺一条就漏一类崩溃（细节与证据见 CHANGELOG.md 附录 A4.6）：

1. **即时落盘**：每条 write 后立刻 flush —— 缓冲写会丢掉崩溃前最后几 KB。
2. **心跳文件**：每 5 秒写"活着 + 当前在干什么"。下次启动发现心跳还在、
   但没有"正常退出"标记 → 上次闪退，把上一轮日志归档成 crash_NN.log。
   这是唯一能抓住「进程无声消失」的手段。
3. **faulthandler**：接管 SIGSEGV / SIGABRT 等致命信号，崩溃瞬间把所有
   线程的 Python 栈 dump 进日志（NVENC 驱动内部段错误走这条路）。
4. **异常钩子**：sys.excepthook + threading.excepthook + Tk 回调钩子。
   子线程异常默认只打到 stderr，无控制台等于丢失；Tk 回调异常会被 Tk 吞掉。

另外每 5 秒记一条资源脉搏（CPU / 内存 / GPU / 显存 / 温度 / 磁盘余量），
用来判断崩溃是否由资源耗尽引起。不引入 psutil：CPU/内存走 ctypes 调
Windows API，GPU 走 nvidia-smi（独立线程异步取，不阻塞编码）。
"""

from __future__ import annotations

import atexit
import ctypes
import faulthandler
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Dict, List, Optional

from . import config

# --------------------------------------------------------------------------
# 路径与常量
# --------------------------------------------------------------------------

LOG_DIR = os.path.join(config.APP_DIR, "logs")
SESSION_LOG = os.path.join(LOG_DIR, "session.log")
# C 层（以及子线程未捕获异常）的输出重定向到这里，见 VidSlim.py 的 _fix_stdio
STDERR_LOG = os.path.join(LOG_DIR, "stderr.log")
HEARTBEAT_FILE = os.path.join(LOG_DIR, "heartbeat.json")
# 失败详情：一个文件一个 txt，里面是完整的 ffmpeg 报错原文。
# 界面和报告只放得下一行摘要，真要动手查就得有地方看全文。
# 目录名用英文（日志一律英文）：2026-11-27 之前叫「失败详情」，
# 旧目录里的文件仍会被 datafiles 一起统计与清理，不做迁移、不丢数据。
FAILURE_DIR = os.path.join(LOG_DIR, "failures")
FAILURE_DIR_LEGACY = os.path.join(LOG_DIR, "失败详情")

CRASH_MAX = 30          # 闪退归档上限，超过后覆盖最早的
PULSE_INTERVAL = 5.0    # 资源脉搏间隔（秒）
# 空闲时 PULSE 行的最小间隔（秒）。空闲状态下数字几乎不动，5 秒一行纯属
# 噪音：挂 8 小时就是 5760 行，把真正的推送事件全淹了。心跳**不受影响**，
# 仍按 PULSE_INTERVAL 写（闪退判定的"最后存活"要准）。
IDLE_PULSE_INTERVAL = 300.0
SAMPLE_INTERVAL = 3.0   # 资源采样间隔（秒）
STALL_SECONDS = 90.0    # 进度停滞多久记一次警告
MAX_SESSION_BYTES = 12 * 1024 * 1024   # 单会话日志上限，超过后只记事件不记脉搏

# Windows 异常退出码 → 可读说明。ffmpeg 崩溃时 returncode 就是这些值。
# 编码场景里最常见的几个排在前面。
_EXIT_CODE_TEXT = {
    0xC0000005: "0xC0000005 access violation (bad pointer / out-of-bounds)",
    0xC0000409: "0xC0000409 stack buffer overrun (usually heap corruption or a security check)",
    0xC0000374: "0xC0000374 heap corruption",
    0xC0000006: "0xC0000006 in-page error (file read failed; disk or memory)",
    0xC00000FD: "0xC00000FD stack overflow",
    0xC000001D: "0xC000001D illegal instruction (unsupported instruction set)",
    0xC0000094: "0xC0000094 divide by zero",
    0xC00000A3: "0xC00000A3 memory quota exhausted (process out of memory)",
    0xC000012D: "0xC000012D commit limit reached (system memory or page file exhausted)",
    0xC000000D: "0xC000000D invalid parameter",
    0xC0000135: "0xC0000135 required DLL not found",
    0xC00000BA: "0xC00000BA device unavailable (network or external drive disconnected)",
    0xC0000185: "0xC0000185 device not ready (USB or external drive disconnected?)",
    0xE06D7363: "0xE06D7363 uncaught C++ exception",
    0x40010004: "0x40010004 terminated by debugger or console close",
    0xC000013A: "0xC000013A terminated by logoff or shutdown",
    0x00000001: "exit code 1 (generic ffmpeg failure; see stderr)",
    0x00000008: "exit code 8 (ffmpeg out of memory)",
}


def exit_code_reason(code: int) -> str:
    """
    退出码的释义，**去掉自带的前缀**。

    `explain_exit_code()` 返回的是完整句子（"exit code 1 (generic ffmpeg
    failure)" / "0xC0000005 access violation"），里面已经带了码值。
    详情文件里通常是 `Exit code  1  <释义>` 这种排法，再拼一次就变成
    "1（exit code 1 (...)）" 的重复（2026-11-27 在真实日志里看到）。
    这个函数只返回括号里的那部分：调用方自己写码。
    """
    text = explain_exit_code(code) or ""
    if not text:
        return ""
    # 去掉开头 "exit code N" 或 "0xXXXXXXXX"
    import re
    text = re.sub(r"^(exit code\s*-?\d+|0x[0-9A-Fa-f]{8})\s*", "", text)
    # 去掉成对的外层括号
    text = text.strip()
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    return text


def explain_exit_code(code: Optional[int]) -> str:
    """把退出码翻译成可读说明；不认识的返回空串。"""
    if code is None:
        return ""
    return _EXIT_CODE_TEXT.get(code & 0xFFFFFFFF, "")


def rule_name_for_log(rule) -> str:
    """
    规则名给日志用的写法。

    规则名是用户可编辑的，原样记录最忠实；但内置默认规则叫「默认规则」，
    日志一律英文，所以那种情况写 (default)。用户自己起的名字不动 ——
    它本来就是用户数据，不是界面文案。
    """
    try:
        from . import presets
        if rule.name == presets.DEFAULT_NAME:
            return "(default)"
    except Exception:
        pass
    return rule.name


def _short(text: str, limit: int = 90) -> str:
    """长文本从中间省略，避免一行日志被路径撑爆。"""
    text = str(text)
    if len(text) <= limit:
        return text
    head = max(20, limit // 3)
    return f"{text[:head]}...{text[-(limit - head - 3):]}"


def _now() -> str:
    return time.strftime("%H:%M:%S")


def _stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------
# 系统资源采样（Windows 原生 API，无第三方依赖）
# --------------------------------------------------------------------------

if os.name == "nt":
    from ctypes import wintypes

    class _FILETIME(ctypes.Structure):
        _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]

    class _MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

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

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _psapi = ctypes.WinDLL("psapi", use_last_error=True)

    _kernel32.GetSystemTimes.argtypes = [
        ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME)]
    _kernel32.GetSystemTimes.restype = wintypes.BOOL
    _kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]
    _kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
    _psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(_PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    _psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

    def _ft(ft: "_FILETIME") -> int:
        return (ft.hi << 32) | ft.lo

    def _cpu_percent() -> Optional[float]:
        """
        系统级 CPU 占用（所有核合计 0~100）。

        GetSystemTimes 给的是累计值，必须取两次差值才有意义，
        所以中间要睡一小会儿。放在独立采样线程里，不阻塞主流程。
        """
        try:
            idle_a, kern_a, user_a = _FILETIME(), _FILETIME(), _FILETIME()
            if not _kernel32.GetSystemTimes(
                    ctypes.byref(idle_a), ctypes.byref(kern_a), ctypes.byref(user_a)):
                return None
            time.sleep(0.25)
            idle_b, kern_b, user_b = _FILETIME(), _FILETIME(), _FILETIME()
            if not _kernel32.GetSystemTimes(
                    ctypes.byref(idle_b), ctypes.byref(kern_b), ctypes.byref(user_b)):
                return None
            idle = _ft(idle_b) - _ft(idle_a)
            total = (_ft(kern_b) - _ft(kern_a)) + (_ft(user_b) - _ft(user_a))
            if total <= 0:
                return None
            return round((total - idle) / total * 100.0, 1)
        except Exception:
            return None

    def _mem_info() -> Dict[str, Any]:
        try:
            st = _MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if not _kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return {}
            total_gb = st.ullTotalPhys / (1024 ** 3)
            avail_gb = st.ullAvailPhys / (1024 ** 3)
            return {"load": st.dwMemoryLoad, "total_gb": total_gb, "avail_gb": avail_gb}
        except Exception:
            return {}

    def _proc_mem_mb() -> Optional[float]:
        try:
            pmc = _PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
            if not _psapi.GetProcessMemoryInfo(
                    _kernel32.GetCurrentProcess(), ctypes.byref(pmc),
                    ctypes.sizeof(pmc)):
                return None
            return round(pmc.WorkingSetSize / (1024 ** 2), 1)
        except Exception:
            return None

else:  # 非 Windows：直接放弃精确采样，日志仍然可用
    def _cpu_percent() -> Optional[float]:
        return None

    def _mem_info() -> Dict[str, Any]:
        return {}

    def _proc_mem_mb() -> Optional[float]:
        return None


def _shutting_down() -> bool:
    """
    系统是不是真的正在关机/注销（SM_SHUTTINGDOWN = 0x2000）。

    这是**确凿信号**，跟"用户有没有动鼠标"无关：只有系统发完 WM_ENDSESSION、
    关机流程已经不可撤销时才会置位。用来把"被关机带走"和"程序自己崩了"
    分开 —— 前者不用查，后者要查。
    """
    try:
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.GetSystemMetrics.argtypes = [ctypes.c_int]
        u32.GetSystemMetrics.restype = ctypes.c_int
        return bool(u32.GetSystemMetrics(0x2000))       # SM_SHUTTINGDOWN
    except Exception:
        return False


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


_NVIDIA_SMI = _find_nvidia_smi()

# GPU 采样命令：利用率 / 编解码器负载 / 显存 / 温度 / 功耗
# utilization.encoder / decoder 是 NVENC / NVDEC 专用单元的真实占用 ——
# 压缩时看这两个才有意义（utilization.gpu 是 SM 综合值，不反映编码器）。
_GPU_QUERY = ("utilization.gpu,utilization.encoder,utilization.decoder,"
              "memory.used,memory.total,temperature.gpu,power.draw")
_GPU_FIELDS = ("util", "enc", "dec", "mem_used_mb", "mem_total_mb",
               "temp", "power")


def _gpu_sample(timeout: float = 3.0) -> Dict[str, Any]:
    """
    取一次 GPU 状态。nvidia-smi 启动要几百毫秒，所以由独立线程异步调用，
    结果缓存起来给日志用，绝不阻塞编码流程。
    """
    if not _NVIDIA_SMI:
        return {}
    try:
        res = subprocess.run(
            [_NVIDIA_SMI, f"--query-gpu={_GPU_QUERY}",
             "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        line = res.stdout.decode("utf-8", "replace").strip().splitlines()
        if not line:
            return {}
        parts = [p.strip() for p in line[0].split(",")]
        if len(parts) < len(_GPU_FIELDS):
            return {}
        def num(v: str) -> Optional[float]:
            try:
                return float(v)
            except ValueError:
                return None
        return {key: num(value) for key, value in zip(_GPU_FIELDS, parts)}
    except Exception:
        return {}


def _gpu_name(timeout: float = 4.0) -> str:
    """只在启动时查一次，记进会话头。"""
    if not _NVIDIA_SMI:
        return ""
    try:
        res = subprocess.run(
            [_NVIDIA_SMI, "--query-gpu=name", "--format=csv,noheader"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return res.stdout.decode("utf-8", "replace").strip().splitlines()[0].strip()
    except Exception:
        return ""


# --------------------------------------------------------------------------
# 日志主体
# --------------------------------------------------------------------------

class _Logger:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._fh = None
        self._enabled = False
        self._bytes = 0

        self._ctx: Dict[str, Any] = {}
        self._stop = threading.Event()
        self._pulse_thread: Optional[threading.Thread] = None
        self._sample_thread: Optional[threading.Thread] = None

        self._res: Dict[str, Any] = {}
        self._res_lock = threading.Lock()
        self._gpu_label = ""

        self._started_at = 0.0
        self._last_progress_sig = ""
        self._last_progress_at = 0.0
        self._stall_warned = False
        # 上一次真正写出 PULSE 行的时刻与它的"忙/闲"状态（节流用，见 _pulse）
        self._last_pulse_at = 0.0
        self._last_pulse_idle: Optional[bool] = None

        self._prev_sys_hook = None
        self._prev_thread_hook = None
        self._installed = False

        # 收到过系统的关机/注销通知？（Tk 的 WM_SAVE_YOURSELF 回调会置它）
        self._shutdown_noticed = False
        self._shutdown_watch: Optional[threading.Thread] = None

    # ---------------- 生命周期 ----------------

    def init(self, mode: str = "gui") -> Optional[str]:
        """
        启动日志。返回上次闪退归档出的文件名（没有闪退则返回 None）。

        必须在**确认本进程是主实例之后**调用，否则第二个实例会把
        session.log 冲掉。
        """
        # 目录通常已存在，先 isdir 探一下，避免每次启动都走一遍 makedirs。
        # 实测 makedirs(exist_ok=True) 在这台机器上要 1.3 秒（安全软件对
        # AppData 下的目录访问做实时扫描），而 isdir 是个纯查询、几乎零成本。
        if not os.path.isdir(LOG_DIR):
            try:
                os.makedirs(LOG_DIR, exist_ok=True)
            except OSError:
                return None
        boot_mark("log dir ready")

        crash_file = self._detect_and_archive()
        boot_mark("crash scan done")

        try:
            # 每次启动重写覆盖：上一轮若是闪退已经归档，正常退出则无需保留。
            # 用持久句柄 + flush，而不是开开关关——faulthandler 需要这个句柄
            # 在整个进程生命周期内保持有效。
            self._fh = open(SESSION_LOG, "w", encoding="utf-8", errors="replace")
        except OSError:
            # 打不开 = 文件正被上一个实例持有（两个进程短暂重叠时会这样）。
            # 不能放弃：日志会整体静默失效，真崩了没有任何线索。
            # 退而求其次，换一个带 PID 的文件名继续记。
            try:
                alt = SESSION_LOG.replace(".log", f"_{os.getpid()}.log")
                self._fh = open(alt, "w", encoding="utf-8", errors="replace")
            except OSError:
                self._fh = None
                return crash_file

        self._enabled = True
        self._started_at = time.time()
        self._write_header(mode)
        boot_mark("header written")

        # 立刻写一次心跳（干净标记为 false）。
        # 不能等到第一次脉搏（5 秒后）才写 —— 否则进程在启动 5 秒内就崩的话，
        # 心跳文件根本不存在，这次闪退就完全漏掉了。
        self._beat()

        try:
            faulthandler.enable(file=self._fh, all_threads=True)
        except Exception:
            pass

        self._install_hooks()
        atexit.register(self.shutdown, reason="atexit")
        boot_mark("hooks installed")

        self._start_threads()
        boot_mark("threads started")
        if crash_file:
            self.event("last run crashed", file=os.path.basename(crash_file))
        # 把 logger 就绪之前攒下的启动计时点补写进来
        _flush_boot_marks()
        return crash_file

    def _fill_gpu_label(self) -> None:
        """后台查 GPU 名称并补写一行（nvidia-smi 慢，见 _write_header）。"""
        try:
            name = _gpu_name()
            self._gpu_label = name
            if name:
                self.line("INFO", f"GPU={name}")
            else:
                self.line("INFO",
                          "GPU=nvidia-smi not found (GPU stats will not be recorded)")
        except Exception:
            pass

    def shutdown(self, reason: str = "normal exit") -> None:
        """正常退出：打标记 + 停线程 + 关句柄。"""
        if not self._enabled:
            return
        # **先**停再标记：心跳线程周期醒来，若在 shutdown 之后写一次心跳，
        # 会把刚写好的"正常退出"覆盖成"非正常退出"，下次启动就多一份假档案。
        # 先 set _stop，_beat() 的守卫就能把它挡住。
        self._stop.set()
        self._enabled = False
        try:
            self._mark_clean(reason)
            self.line("INFO", f"exit: {reason}  uptime {self._uptime_text()}")
        except Exception:
            pass
        try:
            if self._fh:
                self._fh.flush()
                self._fh.close()
        except Exception:
            pass

    # ---------------- 闪退检测与归档 ----------------

    def _detect_and_archive(self) -> Optional[str]:
        """
        读心跳：存在且没有 clean 标记 → 上次是闪退，把 session.log 归档。

        归档槽位 01~30 循环使用：没满就顺延，满了就覆盖 mtime 最早的。

        **归档动作放到后台线程做。** 里面要跑 `wevtutil` 查 Windows 事件
        日志（拿崩溃模块名和异常代码），实测要 3~4 秒 —— 放在启动路径上
        会直接拖慢"双击到界面出现"，而这只是给下次排查用的材料，
        完全没必要挡在用户面前。

        代价：本次启动期间 session.log 会被暂存到内存（见 _deferred_crash），
        等后台线程写完再删；如果这期间又崩了，上一轮那份还在内存里，
        由 shutdown 兜底补写。
        """
        try:
            with open(HEARTBEAT_FILE, "r", encoding="utf-8") as fh:
                beat = json.load(fh)
        except Exception:
            return None

        if beat.get("clean"):
            return None

        # 判定闪退：把归档交给后台线程。
        # **旧日志必须在开新文件之前同步读走** —— 紧接着 init 会用 "w"
        # 打开 SESSION_LOG（清空），后台线程那时再去读就是空文件了。
        prev_log = b""
        if os.path.isfile(SESSION_LOG):
            try:
                with open(SESSION_LOG, "rb") as fh:
                    prev_log = fh.read()
            except OSError:
                prev_log = b""
        slots = self._crash_slots()
        slot = self._pick_slot(slots)
        crash_path = os.path.join(LOG_DIR, f"crash_{slot:02d}.log")
        try:
            import threading as _th
            _th.Thread(target=self._archive_in_background,
                       args=(crash_path, beat, prev_log), daemon=True,
                       name="crash-archive").start()
        except Exception:
            pass
        return crash_path

    def _archive_in_background(self, crash_path: str, beat: Dict[str, Any],
                               prev_log: bytes) -> None:
        """后台把上一轮日志拼成档案（慢在 wevtutil，见 _detect_and_archive）。"""
        try:
            self._compose_crash_log(crash_path, beat, prev_log)
            # **不要在这里删 SESSION_LOG。** 主线程紧接着会用 "w" 打开它
            # 开始记本轮日志，后台线程这一删会把新一轮的开头抹掉。
            # 旧内容已经进档案了，让 "w" 自然覆盖即可。
        except Exception:
            pass

    def _crash_verdict(self, beat: Dict[str, Any]) -> str:
        """
        给这份档案一句"值不值得查"的判据。

        档案不会有人主动去看，所以必须能**一眼分辨"真闪退"和"不是程序
        自己的锅"**。三种结论，按把握程度排：

          1. 结束前收到过**系统关机/注销通知** → 确凿，被关机带走的
          2. 崩溃时是**空闲** → 可疑，多半是被关机/强杀（也可能是真崩）
          3. 崩溃时**有活没干完**（压缩/扫描中）→ 真闪退，重点看这份

        注意第 1 条的信号来自 Tk 的 WM_SAVE_YOURSELF（系统 WM_ENDSESSION），
        **不是靠"用户有没有动鼠标"猜的** —— 程序本来就常驻托盘、跑批时人
        不在，无交互是常态，拿它当判据只会把真闪退误标成"用户操作"。
        """
        # 关机/注销是**确凿**的（SM_SHUTTINGDOWN 置过位），优先级最高
        if beat.get("shutdown"):
            return ("No normal exit path reached, BUT a system shutdown/logoff\n"
                    "                notification arrived first: most likely closed by\n"
                    "                a normal shutdown, not a crash of the program.")
        stage = (beat.get("stage") or "").strip()
        idle = (not stage) or stage in ("idle", "空闲")
        if idle:
            return ("No normal exit path reached, BUT no task was running at\n"
                    "                the time: likely shutdown/logoff/killed externally.\n"
                    "                Not necessarily a crash (safe to ignore first).")
        return (f"No normal exit path reached: treated as a crash\n"
                f"                (stage at the time: {stage!r}, work left unfinished).")

    def _crash_slots(self) -> Dict[int, float]:
        """已占用的槽位 → mtime。"""
        used: Dict[int, float] = {}
        try:
            for name in os.listdir(LOG_DIR):
                if name.startswith("crash_") and name.endswith(".log"):
                    try:
                        slot = int(name[6:-4])
                    except ValueError:
                        continue
                    try:
                        used[slot] = os.path.getmtime(os.path.join(LOG_DIR, name))
                    except OSError:
                        used[slot] = 0.0
        except OSError:
            pass
        return used

    def _pick_slot(self, used: Dict[int, float]) -> int:
        if len(used) < CRASH_MAX:
            for i in range(1, CRASH_MAX + 1):
                if i not in used:
                    return i
        # 满了：覆盖最早的
        return min(used, key=lambda k: used[k])

    def _compose_crash_log(self, crash_path: str, beat: Dict[str, Any],
                           prev_log: bytes = b"") -> None:
        """
        把上一轮日志 + 心跳 + Windows 事件日志拼成一份闪退档案。

        prev_log 是**上一轮** session.log 的内容，由调用方在覆盖前读好传进来。
        不能在这里直接打开 SESSION_LOG：归档跑在后台线程，那时本轮日志
        已经开始往里写了，读到的会是新一轮的内容。
        """
        with open(crash_path, "w", encoding="utf-8", errors="replace") as out:
            out.write("=" * 78 + "\n")
            out.write(f"VidSlim crash archive  slot crash_{os.path.basename(crash_path)[6:-4]}\n")
            out.write(f"Generated: {_stamp()}\n")
            out.write("=" * 78 + "\n\n")

            out.write("[Last state before exit] (from the heartbeat file)\n")
            # 进程刚启动就崩的话还没来得及写完整心跳，用兜底值补齐
            alive = beat.get("alive") or beat.get("when") or "?"
            out.write(f"  Started       : {beat.get('started') or '?'}\n")
            out.write(f"  Last alive    : {alive}\n")
            out.write(f"  Stage         : {beat.get('stage') or '(no work started yet)'}\n")
            if beat.get("step"):
                out.write(f"  Last step     : {beat.get('step')}\n")
            out.write(f"  File          : {beat.get('file') or '-'}\n")
            out.write(f"  Progress      : {beat.get('done', '?')}/{beat.get('total', '?')}\n")
            out.write(f"  PID           : {beat.get('pid', '?')}\n")
            out.write(f"  Uptime        : {beat.get('uptime') or '?'}\n")
            out.write(f"  Verdict       : {self._crash_verdict(beat)}\n\n")

            win = self._windows_error_events()
            if win:
                out.write("[Windows Application error event]\n")
                out.write(win + "\n\n")
            else:
                out.write("【Windows 应用程序错误日志】\n")
                out.write("  (not found; possibly insufficient permission or wevtutil\n"
                      "   unavailable - does not affect the rest)\n\n")

            out.write("=" * 78 + "\n")
            out.write("[Full log of that run] (newest lines at the end)\n")
            out.write("=" * 78 + "\n\n")
            if prev_log:
                out.write(self._strip_inherited(
                    prev_log.decode("utf-8", "replace")))
            else:
                out.write("(previous session log not found)\n")

    # 新一轮会话开头会带一两行"上次运行是闪退 file=crash_NN.log"。归档时
    # 必须剥掉：否则每份档案都带着上一份的结论，30 份档案串成一条链，
    # 同一个真问题被重复记录 N 次（crash_30 里能看到 crash_29 的影子）。
    _INHERITED_MARKERS = ("last run crashed", "last run terminated abnormally",
                          "上次运行是闪退", "上次运行异常终止")

    def _strip_inherited(self, text: str) -> str:
        """去掉继承自上一轮档案的行（只认会话开头的那几句）。"""
        kept = []
        for line in text.splitlines(True):
            low = line.lower()
            if any(m.lower() in low for m in self._INHERITED_MARKERS):
                continue
            kept.append(line)
        return "".join(kept)

    def _windows_error_events(self) -> str:
        """
        查 Windows 事件日志里的「应用程序错误」（EventID 1000 / 1001）。

        它能给出 Python 层面看不到的东西：异常代码和崩溃模块名，
        比如 nvenc.dll 崩还是 nvcuvid.dll 崩。best-effort，失败就算了。
        """
        # 只看最近 48 小时内（timediff 单位是毫秒），避免翻出陈年旧账
        query = ("*[System[(EventID=1000 or EventID=1001) and "
                 "TimeCreated[timediff(@SystemTime) <= 172800000]]]")
        try:
            res = subprocess.run(
                ["wevtutil", "qe", "Application", "/rd:true", "/c:5", "/f:text",
                 "/q:" + query],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            text = res.stdout.decode("utf-8", "replace").strip()
        except Exception:
            return ""
        if not text:
            return ""

        # /f:text 输出按空行分段，每段一个事件。
        # 关键是要留下「崩溃模块名 + 异常代码」——那两行能直接指出
        # 是 nvenc.dll 崩了还是 Python 本身崩了。
        keys = ("Faulting", "Exception", "错误应用程序", "错误模块",
                "异常代码", "错误进程")
        blocks: List[str] = []
        for block in re.split(r"\n\s*\n", text):
            if not any(k in block for k in keys):
                continue
            lines = [ln.rstrip() for ln in block.strip().splitlines() if ln.strip()]
            # 去掉 XML 噪音行，只留人能读的
            lines = [ln for ln in lines
                     if not ln.lstrip().startswith("<")
                     and not ln.lstrip().startswith("<?xml")]
            if lines:
                blocks.append("\n".join("  " + ln for ln in lines[:14]))
        if not blocks:
            return ""
        return ("  (only events containing a faulting module / exception code)\n"
                + "\n\n".join(blocks[:2]))

    # ---------------- 上下文 ----------------

    def notice_shutdown(self) -> None:
        """
        系统"询问能不能关机"了（Tk 把 WM_QUERYENDSESSION 转成 WM_SAVE_YOURSELF）。

        **这里先什么都不写** —— 用户完全可能在关机确认框上点"取消"，
        实测 Tk 对"取消"也照样回调，直接落笔会把后来的真闪退误标成关机。
        真正动手在 `_watch_shutdown_flag()`：等 SM_SHUTTINGDOWN 置位
        （那是系统发完 WM_ENDSESSION 才置的，等于"真的在关了"）才记。
        """
        if self._shutdown_watch is not None and self._shutdown_watch.is_alive():
            return                      # 已经在等了，别重复起线程
        try:
            self.event("system asked to shut down (recording only after it is certain)")
        except Exception:
            pass
        self._shutdown_watch = threading.Thread(
            target=self._watch_shutdown_flag, name="shutdown-watch", daemon=True)
        self._shutdown_watch.start()

    def _watch_shutdown_flag(self) -> None:
        """
        轮询 SM_SHUTTINGDOWN，确认"这次是真的在关机"才落笔 + 写心跳。

        必须立刻写心跳：定时脉搏还在最多 5 秒之后，而系统从 WM_ENDSESSION
        到杀进程只给 WaitToKillAppTimeout（这台机器 10 秒），抢早不抢晚。

        一直没置位 = 用户取消了关机 → 什么都不写，**零误标**。
        """
        deadline = time.time() + 300        # 够覆盖"用户拖了很久才确认"
        while time.time() < deadline and not self._stop.is_set():
            try:
                if _shutting_down():
                    self._shutdown_noticed = True
                    try:
                        self.event("confirmed system shutdown/logoff (this exit is not a crash)")
                    except Exception:
                        pass
                    self._beat()
                    return
            except Exception:
                return
            time.sleep(0.4)

    def set_context(self, **fields: Any) -> None:
        """更新"当前在干什么"。由界面刷新循环调用，心跳和脉搏都依赖它。"""
        with self._lock:
            self._ctx.update(fields)

    def _ctx_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._ctx)

    # ---------------- 写入 ----------------

    def line(self, level: str, text: str, sync: bool = False) -> None:
        """写一行。sync=True 时额外 fsync（用于崩溃前的最后几行）。"""
        if not self._enabled or self._fh is None:
            return
        try:
            with self._lock:
                if self._bytes > MAX_SESSION_BYTES and level == "PULSE":
                    return
                row = f"[{_stamp()}] [{level:<5}] {text}\n"
                self._fh.write(row)
                self._fh.flush()
                if sync:
                    try:
                        os.fsync(self._fh.fileno())
                    except OSError:
                        pass
                self._bytes += len(row)
        except Exception:
            pass

    def event(self, text: str, **fields: Any) -> None:
        """业务事件。附加字段以 key=value 形式拼在后面。"""
        extra = " ".join(f"{k}={v}" for k, v in fields.items() if v not in (None, ""))
        self.line("EVENT", f"{text}　{extra}".rstrip())

    def warn(self, text: str, **fields: Any) -> None:
        extra = " ".join(f"{k}={v}" for k, v in fields.items() if v not in (None, ""))
        self.line("WARN", f"{text}　{extra}".rstrip())

    def error(self, text: str, **fields: Any) -> None:
        extra = " ".join(f"{k}={v}" for k, v in fields.items() if v not in (None, ""))
        self.line("ERROR", f"{text}　{extra}".rstrip(), sync=True)

    def exception(self, exc: BaseException, where: str = "") -> None:
        """记完整 traceback。子线程异常走这里，否则会静默丢失。"""
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self.line("TRACE", f"{where}　{type(exc).__name__}: {exc}", sync=True)
        for row in tb.rstrip().splitlines():
            self.line("TRACE", "    " + row, sync=True)

    # ---------------- 头部 ----------------

    def _write_header(self, mode: str) -> None:
        frozen = getattr(sys, "frozen", False)
        try:
            import platform
            os_text = f"{platform.platform()}  CPU cores: {os.cpu_count()}"
        except Exception:
            os_text = f"CPU cores: {os.cpu_count()}"

        self.line("INFO", "=" * 60)
        self.line("INFO", f"VidSlim startup  mode={mode}  pid={os.getpid()}")
        self.line("INFO", f"time={_stamp()}  python={sys.version.split()[0]}  "
                          f"run={'frozen exe' if frozen else 'source'}")
        self.line("INFO", f"app dir={config.APP_DIR}")
        self.line("INFO", f"argv={' '.join(sys.argv[1:]) or '(none, GUI)'}")
        self.line("INFO", f"os={os_text}")

        mem = _mem_info()
        if mem:
            self.line("INFO", f"RAM={mem['total_gb']:.1f} GB (avail {mem['avail_gb']:.1f} GB)")

        # GPU 名称放到后台线程查：nvidia-smi 要起子进程，实测 ~1 秒，
        # 而它只是会话头里的一行材料，没必要挡在"双击到界面出现"的路上。
        try:
            import threading as _th
            _th.Thread(target=self._fill_gpu_label, daemon=True,
                       name="gpu-name").start()
        except Exception:
            pass

        try:
            self.line("INFO", f"ffmpeg={config.FFMPEG}")
            # 版本号一定要记。用户自带的 ffmpeg 版本可能是别的构建，
            # 而硬件编码的参数名在版本间改过（AMF 的 -qp 就是这样没的）。
            # 事后排查「参数无效」时，第一件事就是看这里对不对得上
            # 开发用的 gyan full build（2026-12-13）。
            try:
                import subprocess
                _r = subprocess.run([config.FFMPEG, "-version"],
                                    capture_output=True, text=True, timeout=20)
                _v = (_r.stdout.splitlines() or [""])[0].strip()
                if _v:
                    self.line("INFO", f"ffmpeg_version={_v}")
            except Exception as _e:
                self.line("WARN", f"ffmpeg 版本读取失败：{_e}")
        except Exception:
            pass

        # 写"当前规则 + 当前应用配置"而不是写死的默认参数 —— 用户改了 CQ
        # 或换了编码器之后，日志头要能对得上，否则事后查"这批怎么压这么糊"
        # 会看错依据。
        try:
            from . import presets, runtime    # 延迟导入：避免启动早期的循环
            rule = presets.RuleStore().active()
            run = runtime.RuntimeStore().cfg
            enc = run.resolved_encoder()
            self.line("INFO", f"profile={rule_name_for_log(rule)}  {rule.summary_en(enc)}")
            self.line("INFO", f"runtime={run.summary_en()}")
        except Exception:
            enc = config.ENCODER_PROFILES.get(config.ACTIVE_ENCODER, {})
            self.line("INFO", f"encode={enc.get('codec','?')} cq={enc.get('cq','?')} "
                              f"preset={enc.get('preset','?')}　"
                              f"concurrency={config.CONCURRENCY}")
        self.line("INFO", "=" * 60)

    # ---------------- 心跳 ----------------

    def _mark_clean(self, reason: str) -> None:
        try:
            with open(HEARTBEAT_FILE, "w", encoding="utf-8") as fh:
                json.dump({
                    "clean": True, "reason": reason, "when": _stamp(),
                    "pid": os.getpid(),
                }, fh, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def _beat(self) -> None:
        # 已经走到退出流程就别再写心跳了 —— 会把"正常退出"覆盖成"非正常"，
        # 下次启动白归档一份假闪退档案。
        if not self._enabled or self._stop.is_set():
            return
        ctx = self._ctx_snapshot()
        try:
            payload = {
                "clean": False,
                "pid": os.getpid(),
                "started": time.strftime(
                    "%Y-%m-%d %H:%M:%S", time.localtime(self._started_at)),
                "alive": _stamp(),
                "uptime": self._uptime_text(),
                "stage": ctx.get("stage", ""),
                # step 是比 stage 更细的"当前这一步"（探测/核对成品/采样…），
                # 由引擎在阶段切换时写入。崩溃取证时它比 stage 有用得多：
                # stage 只能说"在扫描"，step 能说"采样第 7/15 个"。
                "step": ctx.get("step", ""),
                "file": ctx.get("file", ""),
                "done": ctx.get("done", 0),
                "total": ctx.get("total", 0),
                # 结束前收到过系统关机/注销通知 → 这次"非正常结束"多半是关机
                "shutdown": self._shutdown_noticed,
            }
            tmp = HEARTBEAT_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, HEARTBEAT_FILE)
        except OSError:
            pass

    def _uptime_text(self) -> str:
        if not self._started_at:
            return "—"
        secs = int(time.time() - self._started_at)
        h, m, s = secs // 3600, secs % 3600 // 60, secs % 60
        return f"{h}:{m:02d}:{s:02d}" if h else f"{m}分{s:02d}秒"

    # ---------------- 后台线程 ----------------

    def _start_threads(self) -> None:
        self._stop.clear()
        # 资源采样单独一个线程：nvidia-smi 要几百毫秒，绝不能卡住编码流程
        self._sample_thread = threading.Thread(
            target=self._sampler_loop, name="vidslim-res", daemon=True)
        self._sample_thread.start()
        self._pulse_thread = threading.Thread(
            target=self._pulse_loop, name="vidslim-pulse", daemon=True)
        self._pulse_thread.start()

    # ---------------- 资源采样线程 ----------------

    def _sampler_loop(self) -> None:
        while not self._stop.wait(SAMPLE_INTERVAL):
            try:
                cpu = _cpu_percent()
                mem = _mem_info()
                proc = _proc_mem_mb()
                gpu = _gpu_sample()
                with self._res_lock:
                    self._res = {"cpu": cpu, "mem": mem, "proc_mb": proc, "gpu": gpu}
            except Exception:
                pass

    def _res_snapshot(self) -> Dict[str, Any]:
        with self._res_lock:
            return dict(self._res)

    # ---------------- 脉搏线程 ----------------

    def _pulse_loop(self) -> None:
        while not self._stop.wait(PULSE_INTERVAL):
            try:
                self._pulse()
            except Exception:
                pass

    def _pulse(self) -> None:
        ctx = self._ctx_snapshot()
        res = self._res_snapshot()

        bits: List[str] = []
        cpu = res.get("cpu")
        bits.append(f"cpu={cpu}%" if cpu is not None else "cpu=?")

        mem = res.get("mem") or {}
        if mem:
            bits.append(f"mem={mem.get('load')}%"
                        f"({mem.get('avail_gb', 0):.1f}/{mem.get('total_gb', 0):.1f}GB)")

        proc = res.get("proc_mb")
        bits.append(f"self={proc}MB" if proc is not None else "self=?")

        gpu = res.get("gpu") or {}
        if gpu:
            g = []
            if gpu.get("util") is not None:
                g.append(f"sm={gpu['util']:.0f}%")
            if gpu.get("enc") is not None or gpu.get("dec") is not None:
                enc = gpu.get("enc")
                dec = gpu.get("dec")
                g.append("nv=" + "/".join(
                    f"{v:.0f}%" if v is not None else "-"
                    for v in (enc, dec)))
            if gpu.get("mem_used_mb") is not None:
                g.append(f"vram={gpu['mem_used_mb']:.0f}/{gpu['mem_total_mb']:.0f}MB")
            if gpu.get("temp") is not None:
                g.append(f"{gpu['temp']:.0f}°C")
            if gpu.get("power") is not None:
                g.append(f"{gpu['power']:.0f}W")
            bits.append("GPU=" + " ".join(g))

        stage = ctx.get("stage", "")
        if stage:
            bits.append(f"stage={stage}")
        if ctx.get("active"):
            bits.append(f"active={ctx['active']}")
        if ctx.get("total"):
            bits.append(f"done={ctx.get('done', 0)}/{ctx['total']}")
        if ctx.get("file"):
            bits.append(f"file={_short(ctx['file'], 60)}")

        # 节流只管**日志行**：心跳与卡死检测必须每 5 秒照跑，见 _should_log_pulse
        if self._should_log_pulse(ctx):
            self.line("PULSE", "　".join(bits))
        self._beat()
        self._check_stall(ctx)

    # 表示"没在干活"的阶段值。界面喂过来的是 `idle`（固定标识，见
    # gui._feed_logger）；`空闲`/`閒置`/`Idle` 是旧版 i18n 文案，留着兼容
    # 一份还没被覆盖的旧心跳。
    _IDLE_STAGES = ("", "idle", "空闲", "閒置")

    def _is_idle_stage(self, stage: str) -> bool:
        """这个阶段值是不是"没在干活"。节流与卡死检测共用同一套判据。"""
        return (stage or "").strip().lower() in tuple(
            s.lower() for s in self._IDLE_STAGES)

    def _should_log_pulse(self, ctx: Dict[str, Any]) -> bool:
        """
        这一轮要不要写 PULSE 行。

        三条规则：
          · 状态**变了**（空闲 ↔ 处理中）立刻写 —— 前后各一条，事件的边界才看得见
          · 正在干活：每次照写（这时数字在动，正是要看的时候）
          · 空闲：最多 IDLE_PULSE_INTERVAL 写一条，否则纯噪音

        ⚠️ "空闲"不能只看 `not stage`：界面一直会喂 `stage="idle"`，
        stage 永不为空，那样判永远不成立、节流等于没写。
        """
        stage = (ctx.get("stage") or "").strip()
        idle = self._is_idle_stage(stage) and not ctx.get("active")
        now = time.time()
        if self._last_pulse_idle is None or idle != self._last_pulse_idle:
            self._last_pulse_idle = idle
            self._last_pulse_at = now
            return True
        if not idle:
            self._last_pulse_at = now
            return True
        if now - self._last_pulse_at >= IDLE_PULSE_INTERVAL:
            self._last_pulse_at = now
            return True
        return False

    def _check_stall(self, ctx: Dict[str, Any]) -> None:
        """
        进度长时间不动 = 卡死（不是闪退，但同样需要定位）。

        ⚠️ **空闲必须直接跳过**：界面一直会喂 `stage="idle"`，旧写法
        `if not stage: return` 在 stage 恒定非空后形同虚设，结果空闲挂机
        90 秒就报一次"卡死"（2026-11-27 在真实日志里抓到的假警告）。
        空闲本来就不该有进度，无进度是正常状态。
        """
        stage = (ctx.get("stage") or "").strip()
        if not stage:
            return
        if self._is_idle_stage(stage) and not ctx.get("active"):
            # 空闲不参与卡死判定；顺带把签名复位，下次开工重新计时
            self._last_progress_sig = ""
            self._stall_warned = False
            return
        sig = f"{stage}|{ctx.get('done', 0)}|{ctx.get('file', '')}"
        now = time.time()
        if sig != self._last_progress_sig:
            self._last_progress_sig = sig
            self._last_progress_at = now
            self._stall_warned = False
            return
        if self._stall_warned:
            return
        if now - self._last_progress_at > STALL_SECONDS:
            self._stall_warned = True
            self.warn(
                f"no progress for {int(now - self._last_progress_at)}s",
                stage=stage, file=_short(ctx.get("file", ""), 60),
                done=ctx.get("done", 0), total=ctx.get("total", 0))

    # ---------------- 异常钩子 ----------------

    def _install_hooks(self) -> None:
        if self._installed:
            return
        self._installed = True

        self._prev_sys_hook = sys.excepthook

        def sys_hook(etype, exc, tb):
            if issubclass(etype, KeyboardInterrupt):
                self.line("INFO", "interrupted by user (Ctrl+C)")
            else:
                self.exception(exc, where="主线程未捕获异常")
                self.line("FATAL", "process exiting on an uncaught exception", sync=True)
            if self._prev_sys_hook:
                try:
                    self._prev_sys_hook(etype, exc, tb)
                except Exception:
                    pass

        sys.excepthook = sys_hook

        if hasattr(threading, "excepthook"):
            self._prev_thread_hook = threading.excepthook

            def thread_hook(args):
                # 工作线程（扫描 / 编码 / 采样）的异常默认只打到 stderr，
                # 无控制台时等于静默丢失 —— 这是最容易被漏掉的一类。
                if args.exc_type is not None and issubclass(
                        args.exc_type, SystemExit):
                    return
                where = f"thread {getattr(args.thread, 'name', '?')!r} uncaught exception"
                try:
                    if args.exc_value is not None:
                        self.exception(args.exc_value, where=where)
                    else:
                        self.error(where)
                except Exception:
                    pass
                if self._prev_thread_hook:
                    try:
                        self._prev_thread_hook(args)
                    except Exception:
                        pass

            threading.excepthook = thread_hook

    def install_tk_handler(self, root) -> None:
        """Tk 回调异常默认被 Tk 吞掉（只在控制台打印），必须显式接管。"""
        try:
            def tk_hook(exc, val, tb):
                self.exception(val, where="Tk callback exception (swallowed by Tk)")
            root.report_callback_exception = tk_hook
        except Exception:
            pass


# --------------------------------------------------------------------------
# 模块级单例
# --------------------------------------------------------------------------

_log = _Logger()


def info(text: str) -> None:
    """
    普通信息日志。

    以前没这个函数，encoder / bridge / web_app 里却在调它 —— 一旦走到
    那几行就抛 AttributeError，把调用者整个流程打断（踩过：
    enable_resize 抛异常，连带托盘和缩放都没起来）。

    实现上复用 event：日志里统一是 [EVENT] 行，够用且不会漏写。
    """
    try:
        _log.event(str(text))
    except Exception:
        pass


def res_snapshot() -> Dict[str, Any]:
    """
    最近一次资源采样（采样线程 3 秒一轮，这里只是读缓存，不阻塞）。

    gpu 里是整机数据 —— 按进程拆不开（见 procstat 的说明），
    界面显示时会注明是整机。
    """
    try:
        return _log._res_snapshot()
    except Exception:
        return {}


def init(mode: str = "gui") -> Optional[str]:
    return _log.init(mode)


# ---------------------------------------------------------------- 启动计时
#
# 用来量"双击快捷方式到界面出现"这一段花在哪。
# 起点取**进程创建时刻**（GetProcessTimes 读内核记录），不是 Python 起来的
# 那一刻 —— 解释器初始化和 import 也要花时间，从 Python 起算会把它们漏掉。
_boot_t0 = None
_boot_pending = []      # logger 还没初始化时的计时点，等 init 之后补写


def boot_mark(label: str) -> None:
    """
    记一个启动阶段耗时（毫秒，相对进程创建）。

    只在启动路径上调，正常运行时不要用。写进日志 INFO 行，格式：
        [boot] <label>  <ms>ms

    logger 初始化之前的计时点先存在内存里 —— 早期阶段（解释器启动、
    import）恰恰是最花时间的部分，不能因为日志还没开就丢掉。
    """
    global _boot_t0
    try:
        import time as _t
        if _boot_t0 is None:
            _boot_t0 = _proc_create_time()
            # 拿不到进程创建时间就退回"第一次调用的时刻"，差值仅供参考
            if _boot_t0 is None:
                _boot_t0 = _t.perf_counter()
        ms = int((_t.perf_counter() - _boot_t0) * 1000)
        _boot_pending.append((label, ms))
        _flush_boot_marks()
    except Exception:
        pass


def _flush_boot_marks() -> None:
    """把攒着的计时点写进日志；logger 没就绪时什么也不做。"""
    global _boot_pending
    if not _boot_pending:
        return
    try:
        # _log 定义在本模块末尾（1133 行附近），启动早期还不存在 ——
        # 用 globals() 探一下，别直接引用（否则 NameError 被外层吞掉，
        # 计时点会静默丢失）
        lg = globals().get("_log")
        if lg is None or not getattr(lg, "_fh", None):
            return
        for label, ms in _boot_pending:
            try:
                lg.event(f"[boot] {label}  {ms}ms")
            except Exception:
                pass
        _boot_pending = []
    except Exception:
        pass


def _proc_create_time():
    """
    本进程的创建时刻，转成 perf_counter 的同一时间基。

    用 GetProcessTimes 拿内核记录的创建时间（100ns 单位，FILETIME），
    再和当前时刻相减得到"已经跑了多久"，最后反推成 perf_counter 的基准点。
    这样算出来的耗时才包含 Python 解释器启动那一段。
    """
    try:
        import ctypes
        import ctypes.wintypes as wt
        import time as _t

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wt.DWORD),
                        ("dwHighDateTime", wt.DWORD)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wt.HANDLE
        k32.GetProcessTimes.argtypes = [wt.HANDLE] + \
            [ctypes.POINTER(FILETIME)] * 4
        k32.GetProcessTimes.restype = wt.BOOL

        c = FILETIME(); e = FILETIME(); k = FILETIME(); u = FILETIME()
        if not k32.GetProcessTimes(k32.GetCurrentProcess(),
                                   ctypes.byref(c), ctypes.byref(e),
                                   ctypes.byref(k), ctypes.byref(u)):
            return None
        created = (c.dwHighDateTime << 32) | c.dwLowDateTime   # 100ns since 1601
        # 换算成"距今多少秒"：需要当前系统时间做同口径的 FILETIME
        now_ft = int((_t.time() + 11644473600) * 10_000_000)
        age = (now_ft - created) / 10_000_000
        if age < 0 or age > 600:      # 明显不合理就放弃
            return None
        return _t.perf_counter() - age
    except Exception:
        return None


def shutdown(reason: str = "normal exit") -> None:
    _log.shutdown(reason)


def event(text: str, **fields: Any) -> None:
    _log.event(text, **fields)


def warn(text: str, **fields: Any) -> None:
    _log.warn(text, **fields)


def error(text: str, **fields: Any) -> None:
    _log.error(text, **fields)


def exception(exc: BaseException, where: str = "") -> None:
    _log.exception(exc, where=where)


def set_context(**fields: Any) -> None:
    _log.set_context(**fields)


def install_tk_handler(root) -> None:
    _log.install_tk_handler(root)


def notice_shutdown() -> None:
    """
    界面层收到"系统要关机/注销了"时调这个。

    Tk 会把 Windows 的 WM_ENDSESSION 转成 WM_SAVE_YOURSELF 协议回调，
    这是**系统明确告知**，不是靠"用户有没有动鼠标"猜的。

    **这里不打 clean 标记** —— 用户可能取消关机，程序还得接着跑，
    真崩了照样要留档案。只记一笔"结束前收到过关机通知"，
    让 crash 档案能分辨"被系统关机带走"和"真是自己崩了"。
    """
    _log.notice_shutdown()


def short(text: str, limit: int = 90) -> str:
    """长文本从中间省略（给调用方做日志截断用）。"""
    return _short(text, limit)


def log_dir() -> str:
    return LOG_DIR


def _safe_stem(text: str) -> str:
    """把文件名里不能用作文件名的字符换掉（Windows 非法字符 + 空格收尾）。"""
    bad = '<>:"/\\|?*'
    out = "".join("_" if ch in bad else ch for ch in str(text)).strip()
    # Windows 文件名末尾不能是点或空格
    return out.rstrip(". ") or "unnamed"


def save_failure_detail(src_path: str, text: str) -> str:
    """
    给一个失败文件单独存一份详情，返回文件路径（写不进去返回空串）。

    同名文件可能分散在不同文件夹里，所以名字后面带一段路径哈希区分；
    同一个文件再失败会覆盖上一份 —— 保留最新一次就够用。
    """
    import hashlib

    stem = _safe_stem(os.path.splitext(os.path.basename(src_path))[0])
    tag = hashlib.sha1(os.path.abspath(src_path).encode("utf-8", "replace")).hexdigest()[:6]
    try:
        os.makedirs(FAILURE_DIR, exist_ok=True)
    except OSError:
        return ""
    path = os.path.join(FAILURE_DIR, f"{stem}_{tag}.txt")
    try:
        with open(path, "w", encoding="utf-8", errors="replace") as fh:
            fh.write(text)
        return path
    except OSError:
        return ""


def crash_logs() -> List[str]:
    """已有闪退档案（按槽位排序）。"""
    try:
        names = [n for n in os.listdir(LOG_DIR)
                 if n.startswith("crash_") and n.endswith(".log")]
        return sorted(names)
    except OSError:
        return []

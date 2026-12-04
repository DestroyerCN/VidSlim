# -*- coding: utf-8 -*-
"""
防休眠：处理期间阻止系统进入睡眠 / 休眠。

用 Windows 官方接口 SetThreadExecutionState，特点：
  - 不改电源计划、不需要管理员权限、不留任何系统改动
  - 状态按**进程**维护：程序崩溃或被强杀时 Windows 会自动清除
  - 正常退出时显式恢复（双保险）

注意：设置与恢复必须在**同一个线程**里做（该状态按线程维护），
所以都由 tkinter 主线程调用。

拦不住的情况：Windows 里手动设置的"定时睡眠"（例如 10 分钟后自动睡眠）。
程序拦得住空闲休眠，拦不住定时触发的。
"""

import ctypes
import os
import sys

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
ES_AWAYMODE_REQUIRED = 0x00000040

_active = False


def _is_windows() -> bool:
    return os.name == "nt"


def prevent_sleep(keep_display: bool = False) -> bool:
    """
    开始阻止睡眠。返回是否成功。

    keep_display=True 时连屏幕都保持常亮（默认关闭 —— 你可能正想关屏省电）。
    """
    global _active
    if not _is_windows():
        return False

    flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    if keep_display:
        flags |= ES_DISPLAY_REQUIRED

    try:
        result = ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except (AttributeError, OSError):
        return False

    if result == 0:
        return False

    _active = True
    return True


def allow_sleep() -> None:
    """恢复正常电源管理。"""
    global _active
    if not _is_windows() or not _active:
        return
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    except (AttributeError, OSError):
        pass
    _active = False


def is_active() -> bool:
    return _active


def set_process_priority_below_normal() -> bool:
    """
    把当前进程优先级降到"低于正常"。

    方案里定的是"正常"（你不打游戏、只看 B站，可以给高占用），
    所以这个函数默认不启用，留着备选 —— 真发现卡顿了改一行配置就行。
    """
    if not _is_windows():
        return False
    try:
        BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        return bool(ctypes.windll.kernel32.SetPriorityClass(
            handle, BELOW_NORMAL_PRIORITY_CLASS))
    except (AttributeError, OSError):
        return False


def hidden_subprocess_flags() -> int:
    """子进程抑制控制台窗口（打包成无窗口 exe 后必需）。"""
    if not _is_windows():
        return 0
    import subprocess
    return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def apply_nice_priority() -> None:
    """按配置调整进程优先级。"""
    from . import config
    if config.NICE_PRIORITY == "below_normal":
        set_process_priority_below_normal()

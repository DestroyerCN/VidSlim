# -*- coding: utf-8 -*-
"""
窗口位置与大小的记忆。

存在 `window.json` 里，和 `runtime.json` 平级但**分开**：那个是用户可调
的配置（设置页能改），这个纯粹是程序自己记的运行时状态，混在一起会让
"恢复默认配置"顺带丢掉窗口大小。

读的时候要判断"还能不能用"：换显示器、改分辨率、缩放比例变化，都会让
上次的坐标落在屏幕外。判据在 `resolve()` 里，宁可回到居中也不能把窗口
开到一个看不见的地方。
"""

import json
import os
from typing import Any, Dict, Optional, Tuple

from . import config, logger

FILE_NAME = "window.json"


def _path() -> str:
    return os.path.join(config.APP_DIR, FILE_NAME)


def _screen_work_area(hwnd: int = 0) -> Optional[Tuple[int, int, int, int]]:
    """
    hwnd 所在那块屏幕的**工作区**（不含任务栏），返回 (l, t, r, b)。

    hwnd 为 0 时用主屏。窗口上次在副屏、这次副屏没接，就靠这个判断出
    "它已经不在任何一块屏幕上了"。
    """
    try:
        import ctypes
        import ctypes.wintypes as wt

        u32 = ctypes.windll.user32
        MONITOR_DEFAULTTONEAREST = 2
        if hwnd:
            mon = u32.MonitorFromWindow(ctypes.c_void_p(hwnd),
                                        MONITOR_DEFAULTTONEAREST)
        else:
            mon = u32.MonitorFromWindow(None, MONITOR_DEFAULTTONEAREST)
        if not mon:
            return None

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD),
                        ("rcMonitor", wt.RECT),
                        ("rcWork", wt.RECT),
                        ("dwFlags", wt.DWORD)]

        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not u32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi)):
            return None
        w = mi.rcWork
        return (w.left, w.top, w.right, w.bottom)
    except Exception:
        return None


def _visible_area_on_screen(x: int, y: int, w: int, h: int) -> int:
    """
    这块矩形和"所有屏幕工作区"的重叠面积（像素）。

    用逐个屏幕累加而不是只比主屏：窗口跨两块屏时只比主屏会误判成
    "大部分在外面"。
    """
    try:
        import ctypes
        import ctypes.wintypes as wt

        u32 = ctypes.windll.user32
        MONITORENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.c_int, wt.HMONITOR, wt.HDC,
            ctypes.POINTER(wt.RECT), wt.LPARAM)

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD),
                        ("rcMonitor", wt.RECT),
                        ("rcWork", wt.RECT),
                        ("dwFlags", wt.DWORD)]

        total = 0
        rects = []

        def _cb(hmon, hdc, lprc, data):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if u32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcWork
                rects.append((r.left, r.top, r.right, r.bottom))
            return 1

        u32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
        for (l, t, r, b) in rects:
            x1 = max(x, l)
            y1 = max(y, t)
            x2 = min(x + w, r)
            y2 = min(y + h, b)
            if x2 > x1 and y2 > y1:
                total += (x2 - x1) * (y2 - y1)
        return total
    except Exception:
        return 0


def load() -> Optional[Dict[str, int]]:
    """读上次的窗口几何。文件不在 / 坏了 / 字段不全都返回 None。"""
    try:
        with open(_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return None
    try:
        out = {}
        for key in ("x", "y", "w", "h"):
            v = data.get(key)
            if not isinstance(v, int):
                return None
            out[key] = v
        return out
    except Exception:
        return None


def resolve(saved: Optional[Dict[str, int]]) -> Optional[Tuple[int, int, int, int]]:
    """
    判断上次的几何还能不能用，能用就返回 (x, y, w, h)，否则 None。

    判据（任何一条不满足就回退居中）：
      1. 宽高不小于窗口最小尺寸
      2. 宽高不超过所有屏幕拼起来的边界（下面用面积比近似）
      3. 可见面积至少占窗口的 30%
         —— 换显示器是最常见的情况，上次在副屏、这次副屏没接，
            窗口就整个落在看不见的地方
      4. 标题栏所在的那一条要有可见部分（不然拖都拖不回来）
    """
    if not saved:
        return None
    x, y, w, h = saved["x"], saved["y"], saved["w"], saved["h"]
    if w < config.MIN_WINDOW_W or h < config.MIN_WINDOW_H:
        return None
    # 离谱的大值直接不要（比如分辨率从 4K 掉到 1080p）
    if w > 20000 or h > 20000:
        return None

    visible = _visible_area_on_screen(x, y, w, h)
    if visible <= 0:
        return None
    if visible < w * h * 0.3:
        return None
    # 标题栏（顶部 40px 那条）至少要有 60px 宽露在屏幕里，
    # 否则用户抓不到它，窗口就再也动不了了
    bar_visible = _visible_area_on_screen(x, y, w, min(40, h))
    if bar_visible < min(w, 60) * min(40, h) * 0.5:
        return None
    return (x, y, w, h)


def save(x: int, y: int, w: int, h: int) -> bool:
    """写盘。失败只记日志，不抛 —— 记不住窗口大小不值得打断退出流程。"""
    try:
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"x": int(x), "y": int(y),
                       "w": int(w), "h": int(h)}, fh, indent=1)
        os.replace(tmp, _path())
        return True
    except Exception:
        try:
            logger.warn("保存窗口几何失败")
        except Exception:
            pass
        return False


def centered_default() -> Tuple[int, int, int, int]:
    """没记住 / 记的不合用时的默认位置：主屏居中。"""
    w, h = config.WEB_WINDOW_W, config.WEB_WINDOW_H
    area = _screen_work_area()
    if not area:
        return (100, 100, w, h)
    l, t, r, b = area
    sw, sh = r - l, b - t
    x = l + max(0, (sw - w) // 2)
    y = t + max(0, (sh - h) // 2)
    return (x, y, w, h)

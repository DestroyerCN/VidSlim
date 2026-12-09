# -*- coding: utf-8 -*-
"""
无边框窗口的「细边框」处理。

背景
----
pywebview 的 frameless 会把 FormBorderStyle 设成 None，Windows 随之去掉
WS_THICKFRAME —— 窗口既没有边框、也不能拖边缩放。原来 vidslim 靠
`web_app.enable_resize()` 手动把 WS_THICKFRAME 加回去，副作用是 Windows
按系统度量（SM_CXSIZEFRAME 4 + SM_CXPADDEDBORDER 4）在窗口四周留出
**8px 非客户区**，并在 WM_NCPAINT 里刷成系统深灰 (32,32,32)。
深色主题下看不出来，换成彩色主题就是四周一圈明显的黑带。

试过但无效的方案（2026-12-09 实测，别再走一遍）
----------------------------------------------
- DwmSetWindowAttribute(DWMWA_BORDER_COLOR)：hr=0 但像素不变。
  它只作用于 DWM 的 accent border，管不到 WS_THICKFRAME 的非客户区。
- DWMWA_COLOR_NONE / DwmExtendFrameIntoClientArea(±1)：同样无效。
- DWMWA_NCRENDERING_POLICY=DWMNCRP_DISABLED：**能改变像素**（深灰变白），
  但白得更难看，且不受控。
- FillRect 直接刷非客户区 DC：刷完被系统重绘覆盖。

采用方案
--------
子类化窗口过程，在 WM_NCCALCSIZE 里把客户区矩形（rgrc[0]）**各向内收 1px**，
返回 WVR_REDRAW。系统仍把这一圈当非客户区做命中测试（拖边缩放可用），
但厚度从 8px 降到 1px，视觉上基本消失。

关键约束（踩过，务必保持）
--------------------------
1. **必须在 UI 线程调用**。SetWindowSubclass 跨线程会返回 False。
   所以挂接放在 window.events.before_show 里 —— 那个回调在 UI 线程执行，
   且此时 window.native 已经可用（是 WinForms.Form 实例，能拿 Handle）。
2. **回调对象必须保住 Python 引用**，否则被 GC 回收后窗口一碰就崩。
3. **用私有的 ctypes.WinDLL 实例**，不要用 ctypes.windll：
   后者改的是整个进程共享的函数表，会破坏 SetWindowPos 等无关调用。
"""
import ctypes
import ctypes.wintypes as wt
import logging

logger = logging.getLogger("vidslim")

WM_NCCALCSIZE = 0x0083
WM_GETMINMAXINFO = 0x0024

GWL_STYLE = -16
WS_THICKFRAME = 0x00040000
WS_MAXIMIZEBOX = 0x00010000

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

WVR_REDRAW = 0x0300

# 收多少像素。
#
# **必须保持 0。** 曾经设成 1（想让系统保留 1px 缩放热区），实测有两个后果：
#   1. 每次「最大化 -> 还原」窗口缩小 2px，反复几次越用越小。
#      原因是 WinForms 的 Form.SizeFromClientSize 按默认边框度量反算窗口尺寸，
#      我们改过 rgrc 之后它对不上，误差每次累积。
#   2. 那个 1px 热区其实也保不住 —— WebView2 承载在子窗口里，
#      会替整个客户区应答命中测试，父窗口收不到边缘的位置查询。
#
# 设成 0 之后：非客户区 0x0、尺寸零漂移、四周不再有深灰带。
# 视觉上边缘那一道浅线是 background_color 与页面色的过渡，不是系统边框。
BORDER_PX = 0

# 挂在窗口过程上的回调。必须住在这里保住引用，见上文约束 2。
_subclass_proc = None
_hooked = {}


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long), ("top", ctypes.c_long),
        ("right", ctypes.c_long), ("bottom", ctypes.c_long),
    ]


class _NCCALCSIZEPARAMS(ctypes.Structure):
    _fields_ = [("rgrc", _RECT * 3), ("lppos", ctypes.c_void_p)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MINMAXINFO(ctypes.Structure):
    _fields_ = [
        ("ptReserved", _POINT), ("ptMaxSize", _POINT),
        ("ptMaxPosition", _POINT), ("ptMinTrackSize", _POINT),
        ("ptMaxTrackSize", _POINT),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD), ("rcMonitor", _RECT),
        ("rcWork", _RECT), ("dwFlags", wt.DWORD),
    ]


def _libs():
    """私有 DLL 实例，别用 ctypes.windll（见模块注释约束 3）。"""
    return ctypes.WinDLL("comctl32"), ctypes.WinDLL("user32")


def is_supported() -> bool:
    """只在 Windows 上有意义；其他平台直接跳过。"""
    import sys
    return sys.platform == "win32"


def _make_proc():
    comctl32, user32 = _libs()

    comctl32.DefSubclassProc.restype = ctypes.c_void_p
    comctl32.DefSubclassProc.argtypes = [
        ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]

    SUBCLASSPROC = ctypes.WINFUNCTYPE(
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t)

    @SUBCLASSPROC
    def proc(hwnd, msg, wparam, lparam, _uid, _ref):
        try:
            if msg == WM_NCCALCSIZE and wparam:
                # 各向内收 BORDER_PX，系统仍把这圈当非客户区做命中测试
                params = ctypes.cast(
                    lparam, ctypes.POINTER(_NCCALCSIZEPARAMS)).contents
                r = params.rgrc[0]
                r.left += BORDER_PX
                r.top += BORDER_PX
                r.right -= BORDER_PX
                r.bottom -= BORDER_PX
                params.rgrc[0] = r
                # **必须返回 0，不能返回 WVR_REDRAW(0x0300)**。
                # WVR_REDRAW 会让系统「重绘整个窗口」，但 WebView2 是子窗口，
                # 不跟着重排 —— 结果是最大化/还原后内容只画在原尺寸那小块里，
                # 其余区域空白，而且从托盘重新打开也不恢复（踩过，严重）。
                # 返回 0 的语义是「保留旧客户区、与左上角对齐」，子窗口正常缩放。
                return 0

            if msg == WM_GETMINMAXINFO:
                # 不夹的话最大化会按系统边框厚度算：实测 3440x1392 的工作区
                # 出来 3456x1408 @(-8,-8)，四周各切 8px 并压住任务栏。
                monitor = user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)
                mi = _MONITORINFO()
                mi.cbSize = ctypes.sizeof(_MONITORINFO)
                if user32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
                    mmi = ctypes.cast(
                        lparam, ctypes.POINTER(_MINMAXINFO)).contents
                    w = mi.rcWork.right - mi.rcWork.left
                    h = mi.rcWork.bottom - mi.rcWork.top
                    mmi.ptMaxSize.x = w
                    mmi.ptMaxSize.y = h
                    mmi.ptMaxPosition.x = mi.rcWork.left - mi.rcMonitor.left
                    mmi.ptMaxPosition.y = mi.rcWork.top - mi.rcMonitor.top
                    # **不要设 ptMaxTrackSize**。它是"拖拽能拉到多大"的上限，
                    # 等于工作区的话，SW_RESTORE 会按这个约束重算尺寸，
                    # 每次还原都比原来小 2px（正好两个 1px 收边），越用越小。
                    return 0
        except Exception:
            logger.warn("frameless proc failed: "
                        + __import__("traceback").format_exc(limit=2))
        return comctl32.DefSubclassProc(hwnd, msg, wparam, lparam)

    return proc


def attach(window) -> bool:
    """
    给窗口挂上「收 1px」的窗口过程。在 window.events.before_show 里调。

    失败不影响功能：退回原来 8px 的样子，只是不好看。
    """
    global _subclass_proc

    if not is_supported():
        return False
    if _hooked.get("hwnd"):
        return True       # 已经挂过，别重复挂

    try:
        form = getattr(window, "native", None)
        if form is None:
            logger.warn("frameless: window.native 不可用，跳过细边框")
            return False
        hwnd = int(form.Handle.ToInt64())

        comctl32, user32 = _libs()

        # 先确保有 WS_THICKFRAME（frameless 会把它去掉，没有就不能拖边缩放）
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        need = WS_THICKFRAME | WS_MAXIMIZEBOX
        if (style & need) != need:
            user32.SetWindowLongW(hwnd, GWL_STYLE, style | need)
            user32.SetWindowPos(
                hwnd, None, 0, 0, 0, 0,
                SWP_FRAMECHANGED | SWP_NOSIZE | SWP_NOMOVE
                | SWP_NOZORDER | SWP_NOACTIVATE)

        # 顺序要求：先挂过程、再改样式。反过来的话，改样式触发的第一次
        # WM_NCCALCSIZE 还发给旧过程，会先把 8px 边框画出来。
        if _subclass_proc is None:
            _subclass_proc = _make_proc()

        ok = comctl32.SetWindowSubclass(
            ctypes.c_void_p(hwnd),
            ctypes.cast(_subclass_proc, ctypes.c_void_p),
            0x56494453, 0)          # 子类化 ID："VIDS"
        if not ok:
            logger.warn("frameless: SetWindowSubclass 失败（非 UI 线程？）")
            return False

        _hooked["hwnd"] = hwnd
        user32.SetWindowPos(
            hwnd, None, 0, 0, 0, 0,
            SWP_FRAMECHANGED | SWP_NOSIZE | SWP_NOMOVE
            | SWP_NOZORDER | SWP_NOACTIVATE)
        logger.info("无边框窗口已收边：8px -> %dpx", BORDER_PX)
        return True
    except Exception:
        import traceback
        logger.warn("frameless attach failed: "
                    + traceback.format_exc(limit=3))
        return False

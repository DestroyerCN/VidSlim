# -*- coding: utf-8 -*-
"""
启动**打包好的 exe**，截它窗口的底部，确认新底行真的在成品里。

为什么还要这一步：源码态截图证明的是"代码写对了"，而 PyInstaller 打完包
之后仍有翻车的余地（旧产物没换掉、_internal 里的 .pyc 是上一版、PE 改动
把什么东西弄坏了）。所以最后必须让**用户真正会双击的那个 exe**跑起来，
看它自己画的底行 —— 这一步过了才算交付。

用法：_dev/venv313/Scripts/python.exe _dev/shot_exe_bottom.py
"""

import ctypes
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from PIL import ImageGrab  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(ROOT, "VidSlim.exe")
SHOTS = os.path.join(ROOT, "_dev", "_shots")
os.makedirs(SHOTS, exist_ok=True)      # 截图存档归档后目录会被搬空，重跑时自动建回来

u32 = ctypes.WinDLL("user32", use_last_error=True)
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                 ctypes.c_void_p)
u32.EnumWindows.argtypes = [WNDENUMPROC, ctypes.c_void_p]
u32.EnumWindows.restype = ctypes.c_bool
u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p,
                                         ctypes.POINTER(ctypes.c_ulong)]
u32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
u32.GetWindowTextW.restype = ctypes.c_int
u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_long * 4)]
u32.GetWindowRect.restype = ctypes.c_bool


def find_window(pid: int):
    """按 PID 找出那个可见的顶层窗口，返回 (hwnd, title, (l, t, r, b))。"""
    found = []

    @WNDENUMPROC
    def cb(hwnd, _lparam):
        p = ctypes.c_ulong()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value != pid or not u32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(hwnd, buf, 256)
        rect = (ctypes.c_long * 4)()
        u32.GetWindowRect(hwnd, ctypes.byref(rect))
        found.append((hwnd, buf.value, (rect[0], rect[1], rect[2], rect[3])))
        return True

    u32.EnumWindows(cb, None)
    # 只有一个主窗口；宽度最大的那个就是（Tk 还会建一个隐藏的）
    if not found:
        return None
    return max(found, key=lambda f: f[2][2] - f[2][0])


def main() -> int:
    if not os.path.exists(EXE):
        print(f"找不到 {EXE}")
        return 1

    proc = subprocess.Popen([EXE], cwd=ROOT)
    print(f"已启动 exe（pid {proc.pid}），等窗口出现…")

    win = None
    deadline = time.time() + 60
    while time.time() < deadline:
        if proc.poll() is not None:
            print(f"✗ 进程提前退出，返回码 {proc.returncode}")
            return 1
        win = find_window(proc.pid)
        if win and win[2][2] - win[2][0] > 400:
            break
        time.sleep(0.5)

    if not win:
        print("✗ 60 秒内没等到主窗口")
        proc.terminate()
        return 1

    hwnd, title, (l, t, r, b) = win
    w, h = r - l, b - t
    print(f"窗口标题 {title!r}　位置 {l},{t}　尺寸 {w}×{h}")
    time.sleep(2.0)                     # 等它把首帧画完

    # 必须**按窗口句柄**抓，不能用屏幕坐标：屏幕上别的东西（任务管理器）
    # 压在它上面时，按坐标抓到的是压在上面那个窗口 —— 踩过，截回来一张
    # 任务管理器的进程列表。window= 走 PrintWindow，窗口被挡住也照样出图。
    path = os.path.join(SHOTS, "exe_bottom_idle.png")
    img = ImageGrab.grab(window=hwnd)
    img.crop((0, img.height - 120, img.width, img.height)).save(path)
    print(f"  截图（空闲态）：{path}　整窗 {img.width}×{img.height}")

    # 点一下「添加路径」左边的空白处没意义，直接看空闲态就够 ——
    # 关键验证的是"成品里有没有那条硬件条"，运行态源码态已经截过。
    #
    # 关窗就是隐藏到托盘（× 的行为），所以还得强杀；强杀之后**必须立刻**
    # 把心跳标成正常退出，否则下次启动会归档一个假的 crash_NN.log。
    # （2026-09-27 起闪退不弹窗了，不再有假警报，但假档案照样占槽位。）
    u32.PostMessageW(hwnd, 0x0010, None, None)          # WM_CLOSE：隐藏到托盘
    time.sleep(0.5)
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    hb = os.path.join(ROOT, "logs", "heartbeat.json")
    if os.path.exists(hb):
        try:
            with open(hb, "w", encoding="utf-8") as fh:
                fh.write('{"clean": true, "ts": 0, "note": "截图脚本收尾"}\n')
        except OSError:
            pass
    print(f"进程已退出（返回码 {proc.returncode}），心跳已标为正常退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())

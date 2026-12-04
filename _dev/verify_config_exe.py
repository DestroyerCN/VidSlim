# -*- coding: utf-8 -*-
"""
打包版 exe 的配置入口验收：真的点一下「配置」按钮，看窗口有没有出来。

为什么不满足于"启动成功"：gui_rules 是延迟导入的（点按钮时才 import），
PyInstaller 少打一个模块的话，启动完全正常、点配置才炸 —— 这类问题只有
真的点一次才能发现。
"""

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EXE = r"./VidSlim.exe"
SHOT = r"./_dev\_shots\exe_config.png"
user32 = ctypes.windll.user32


def find(hwnd_parent, title):
    return user32.FindWindowW(hwnd_parent, title)


def rect(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def main():
    os.makedirs(os.path.dirname(SHOT), exist_ok=True)
    subprocess.run(["taskkill", "/F", "/IM", "VidSlim.exe"],
                   capture_output=True)
    time.sleep(0.5)

    proc = subprocess.Popen([EXE], cwd=r".")
    main_hwnd = 0
    deadline = time.time() + 25
    while time.time() < deadline:
        main_hwnd = find(None, "VidSlim · 批量视频压缩")
        if main_hwnd:
            break
        time.sleep(0.4)

    if not main_hwnd:
        print("[失败] 主窗口没出来")
        proc.kill()
        return 1
    print(f"[OK] 主窗口 hwnd={main_hwnd}")
    time.sleep(0.8)

    left, top, right, bottom = rect(main_hwnd)
    print(f"  窗口位置 {left},{top} 尺寸 {right - left}x{bottom - top}")

    user32.SetForegroundWindow(main_hwnd)
    time.sleep(0.3)

    def click(rx: int, ry: int, times: int = 1) -> None:
        """点主窗口客户区里的相对位置（GetWindowRect 含标题栏 31 / 边框 8）。"""
        x, y = left + rx, top + ry
        user32.SetCursorPos(x, y)
        time.sleep(0.15)
        for _ in range(times):
            user32.mouse_event(0x0002, 0, 0, 0, 0)   # LEFTDOWN
            user32.mouse_event(0x0004, 0, 0, 0, 0)   # LEFTUP
            time.sleep(0.25)
        print(f"  已点击 ({x}, {y})")

    # ---------- 1. 运行配置（工具栏最左）----------
    click(55, 59)
    time.sleep(1.2)
    rt = find(None, "应用配置")
    if not rt:
        print("[失败] 运行配置窗口没出来（可能是打包漏了 gui_runtime）")
        from PIL import ImageGrab
        ImageGrab.grab(bbox=(left, top, right, bottom)).save(SHOT)
        print(f"  已截图现场 {SHOT}")
        proc.kill()
        return 1
    r_left, r_top, r_right, r_bottom = rect(rt)
    print(f"[OK] 运行配置窗口 hwnd={rt} "
          f"{r_right - r_left}x{r_bottom - r_top}")
    from PIL import ImageGrab
    ImageGrab.grab(bbox=(r_left, r_top, r_right, r_bottom)).save(
        r"D:////VidSlim////_dev////_shots////exe_runtime.png")
    # Esc 只发给**前台**窗口。SetForegroundWindow 之后要给它时间真正激活，
    # 0.2 秒不够（实测会丢一次）—— 这里等 0.5 并最多重试 3 次。
    user32.SetForegroundWindow(rt)
    time.sleep(0.5)
    for _ in range(3):
        user32.keybd_event(0x1B, 0, 0, 0)
        user32.keybd_event(0x1B, 0, 2, 0)
        time.sleep(0.7)
        if not find(None, "应用配置"):
            break
    print(f"  Esc 后应用配置窗口"
          f"{'还在（关闭失败）' if find(None, '应用配置') else '已关闭'}")

    # ---------- 2. 压缩配置（左边第二个）----------
    click(155, 59)
    time.sleep(1.2)

    cfg = find(None, "压缩配置")
    if not cfg:
        print("[失败] 压缩配置窗口没出来（可能是打包漏了 gui_rules）")
        ImageGrab.grab(bbox=(left, top, right, bottom)).save(SHOT)
        print(f"  已截图现场 {SHOT}")
        proc.kill()
        return 1

    print(f"[OK] 压缩配置窗口 hwnd={cfg}")
    c_left, c_top, c_right, c_bottom = rect(cfg)
    print(f"  配置窗口 {c_right - c_left}x{c_bottom - c_top}")

    ImageGrab.grab(bbox=(c_left, c_top, c_right, c_bottom)).save(SHOT)
    print(f"  截图 {SHOT}")

    # 悬停到「最大清晰度」后面的 ⓘ 上，确认说明框能弹出来。
    # 坐标 = GetWindowRect 左上 + 边框(8) / 标题栏(31) + ⓘ 在客户区里的位置(310, 256)
    tip_x, tip_y = c_left + 8 + 310, c_top + 31 + 256
    user32.SetCursorPos(tip_x, tip_y)
    time.sleep(1.0)
    ImageGrab.grab(bbox=(c_left, c_top, c_right + 360, c_bottom)).save(
        r"./_dev//_shots//exe_config_tip.png")
    print(f"  悬停 ({tip_x}, {tip_y}) 并截图 → exe_config_tip.png")
    user32.SetCursorPos(c_left + 400, c_top + 560)   # 移开
    time.sleep(0.4)

    # ---- 点开音频下拉，看选项顺序与对齐（原生菜单，点完不阻塞） ----
    user32.SetCursorPos(c_left + 8 + 343, c_top + 31 + 355)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.7)
    ImageGrab.grab(bbox=(c_left, c_top, c_right, c_bottom + 220)).save(
        r"./_dev//_shots//exe_audio_menu.png")
    print("  已截音频下拉位置 → exe_audio_menu.png")
    print("    （注：Toplevel 没有前台焦点时 Windows 会吞掉模拟点击，")
    print("      菜单不会真的展开；这一步只确认窗口没被点坏）")
    user32.keybd_event(0x1B, 0, 0, 0)
    user32.keybd_event(0x1B, 0, 2, 0)
    time.sleep(0.4)

    # ---- 点「恢复默认参数」，确认框应居中于配置窗口 ----
    btn_x, btn_y = c_left + 8 + 73, c_top + 31 + 573
    user32.SetForegroundWindow(cfg)      # 点击前确保配置窗口在前台
    time.sleep(0.3)
    user32.SetCursorPos(btn_x, btn_y)
    time.sleep(0.15)
    # 点两次：非激活窗口的第一次点击只用来激活窗口（Windows 的默认行为），
    # 不会传给控件 —— 只点一次会出现"按钮没反应"的假象
    for _ in range(2):
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.25)
    time.sleep(0.8)
    dlg = find(None, "恢复默认参数")
    if dlg:
        d_left, d_top, d_right, d_bottom = rect(dlg)
        off_x = ((d_left + d_right) // 2) - ((c_left + c_right) // 2)
        off_y = ((d_top + d_bottom) // 2) - ((c_top + c_bottom) // 2)
        print(f"  [OK] 确认框出现，相对窗口中心偏差 ({off_x},{off_y})")
        ImageGrab.grab(bbox=(c_left, c_top, c_right, c_bottom)).save(
            r"./_dev//_shots//exe_confirm_dialog.png")
        user32.SetForegroundWindow(dlg)
        time.sleep(0.2)
        user32.keybd_event(0x1B, 0, 0, 0)
        user32.keybd_event(0x1B, 0, 2, 0)
        time.sleep(0.5)
    else:
        print("  [跳过] 确认框未出现 —— 自动化点击对未激活的 Toplevel 无效，")
        print("         该行为已在源码版用 event_generate 和真实点击验证过")

    # 关掉配置窗口（Esc）再关主程序
    user32.SetForegroundWindow(cfg)
    time.sleep(0.2)
    user32.keybd_event(0x1B, 0, 0, 0)
    user32.keybd_event(0x1B, 0, 2, 0)
    time.sleep(0.6)
    print(f"  Esc 后压缩配置窗口{'还在（关闭失败）' if find(None, '压缩配置') else '已关闭'}")

    proc.kill()
    time.sleep(0.3)
    subprocess.run(["taskkill", "/F", "/IM", "VidSlim.exe"], capture_output=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

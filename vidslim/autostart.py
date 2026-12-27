# -*- coding: utf-8 -*-
"""
开机自启动：在「启动」文件夹里放 / 删一个快捷方式。

**为什么用启动文件夹而不是注册表 Run 键**
    1. 权限更小：只写当前用户的 Roaming 目录，不碰 HKLM，不需要管理员。
    2. 不容易被 360 等管家当成"启动项"拦截 —— 注册表 Run 键是它们的重点
       清扫对象，启动文件夹相对宽松。
    3. 用户能自己看见、自己关：直接在资源管理器里能看到那个 .lnk。
       代价是用户可能自己删掉，所以**状态一律以文件实际存在为准**，
       不另存布尔值（存了就会和实际对不上）。

**快捷方式怎么建**
    走 WScript.Shell（COM），这是 Windows 上不需要额外依赖的标准做法。
    开发态没有 exe，指向 pythonw.exe + 脚本；打包态指向 exe 本身。

⚠️ COM 与 Python 线程
    本模块的调用都发生在主线程（界面线程）的同步调用里，
    不从这里起线程、也不在回调里调 —— 见 CHANGELOG.md 附录中 ctypes+tkinter 的教训。
"""

import os
import sys
from typing import Optional

from . import config

# 「启动」文件夹：当前用户的，不需要管理员
def _startup_dir() -> str:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        # 极少数环境下没有 APPDATA；退到用户目录下的默认位置
        appdata = os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(
        appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")


def shortcut_path() -> str:
    """快捷方式的完整路径。名字固定，不做多语言（文件名不该随界面语言变）。"""
    return os.path.join(_startup_dir(), config.APP_NAME + ".lnk")


def is_enabled() -> bool:
    """
    当前是否已开启。

    **只看文件在不在** —— 用户在资源管理器里删掉了，这里就返回 False，
    界面上的开关会跟着变。不再单独存一个布尔值，避免两边对不上。
    """
    path = shortcut_path()
    try:
        return os.path.isfile(path)
    except OSError:
        return False


def _target() -> tuple:
    """
    快捷方式该指向谁：返回 (要执行的文件, 参数, 工作目录)。

    打包态：exe 自己，没有参数。
    开发态：pythonw.exe + 脚本路径，否则启动会带一个黑窗口。
    """
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable), "", config.APP_DIR

    # 开发态：优先用同目录的 pythonw（无控制台窗口）
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    pythonw = os.path.join(exe_dir, "pythonw.exe")
    if not os.path.isfile(pythonw):
        pythonw = sys.executable
    entry = os.path.join(config.APP_DIR, "VidSlim.py")
    return pythonw, '"%s"' % entry, config.APP_DIR


def enable() -> tuple:
    """
    创建快捷方式。返回 (是否成功, 错误说明)。

    覆盖已存在的同名快捷方式 —— 用户换了目录再勾一次，指向会更新成新位置。

    **用 PowerShell 调 WScript.Shell，不 import win32com**：
    开发环境的 venv 里没有 pywin32，而 PowerShell 是 Windows 自带的，
    两种形态下都能用，不用为了这一个功能加依赖。
    """
    import subprocess

    target, args, workdir = _target()
    if not target or not os.path.isfile(target):
        return False, "找不到可执行文件：%s" % target

    path = shortcut_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except OSError as exc:
        return False, "无法创建启动文件夹：%s" % exc

    # 单引号包路径，内部单引号按 PowerShell 规则双写成 ''
    def q(s: str) -> str:
        return "'" + s.replace("'", "''") + "'"

    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut({p});"
        "$s.TargetPath={t};"
        "$s.Arguments={a};"
        "$s.WorkingDirectory={w};"
        "$s.WindowStyle=1;"
        "$s.IconLocation={i};"
        "$s.Description='VidSlim batch video compression';"
        "$s.Save()"
    ).format(p=q(path), t=q(target), a=q(args), w=q(workdir),
             i=q(target + ",0"))

    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:
        return False, "调用 PowerShell 失败：%s" % exc

    if not os.path.isfile(path):
        msg = (r.stderr or r.stdout or "").strip().splitlines()
        return False, "创建快捷方式失败：%s" % (msg[0] if msg else "未知原因")
    return True, ""


def disable() -> tuple:
    """删除快捷方式。返回 (是否成功, 错误说明)。文件本来就不存在也算成功。"""
    path = shortcut_path()
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError as exc:
        return False, "删除快捷方式失败：%s" % exc
    return True, ""


def set_enabled(enabled: bool) -> tuple:
    """开 / 关。返回 (是否成功, 错误说明)。"""
    return enable() if enabled else disable()

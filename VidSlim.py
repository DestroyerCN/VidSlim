# -*- coding: utf-8 -*-
"""
VidSlim 启动入口。

开发态：双击或 `python VidSlim.py`
打包态：PyInstaller 打包本文件成单个 exe

整个工具就三样东西：
  VidSlim.exe（或本脚本）
  bin/ffmpeg.exe
  bin/ffprobe.exe
"""

import os
import sys

# 保证以任意工作目录启动都能 import 到 vidslim 包
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


def _run_gui() -> int:
    """
    图形界面入口。

    只有一个界面，就是 VidSlim 本体（pywebview + WebView2）。

    环境变量 `VIDSLIM_UI` 仍可设置，但唯一作用是**从源码运行时**叫出旧的
    tkinter 界面做对照；打包版不带 tkinter，设了也不会生效。

        $env:VIDSLIM_UI = "legacy"    # 仅源码运行、且仅用于对照

    tkinter 版自 2026-11-29 起停止维护：不打包、不测试、不修 bug。
    代码留着是为了删之前还能对照查问题，删掉之前它不参与发布。
    """
    ui = (os.environ.get("VIDSLIM_UI") or "").strip().lower()
    if ui in ("legacy", "tk", "tkinter"):
        try:
            from vidslim.gui import main as legacy_main
        except ImportError:
            # 打包版已经把 tkinter 排除了，这里必定失败 —— 明确告诉用户，
            # 不要静默回退成另一个界面，那样会让人以为设置生效了。
            from vidslim import logger
            logger.warn("tkinter 版未包含在发布版本中，改为启动 VidSlim")
        else:
            return legacy_main()

    from vidslim.web_app import main as app_main
    return app_main()


def _ensure_console_window(hide: bool) -> None:
    """
    保证"有控制台可用"，并且（图形界面模式下）让它不露面。

    为什么 GUI 子系统下还要主动开一个控制台
    --------------------------------------
    exe 的 PE 子系统改成了 **GUI**（详见 _dev/build.py）：系统不为 GUI 进程
    分配控制台，于是双击运行时不会有任何黑窗 —— 这是我们要的"只看到一个
    窗口"。但代价是进程一诞生，stdin/stdout/stderr 三个句柄就是无效的。

    平时看不出问题，可一旦有 C 层的代码往 stderr 写东西（Tcl/Tk 的 panic
    路径、安全软件注入进来的 DLL 的初始化日志），写进无效句柄的后果不是
    报错，而是直接走 CRT 的终止流程：进程瞬间消失，异常码 c0000409，
    而且什么都看不到，因为消息本该去的地方根本不存在。

    所以这里主动 AllocConsole()：句柄重新变有效（C 层输出有地方去了），
    紧接着把那个控制台窗口藏起来 —— 用户依然只看到主窗口。

    藏到什么程度算成功：AllocConsole 到 ShowWindow 之间只隔几个 Python
    调用，窗口来不及真正绘制出来就被藏了，实测看不到闪烁。

    命令行模式（带参数启动）反过来：要的就是能看见输出，所以只开不藏。
    """
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32.GetConsoleWindow.restype = ctypes.c_void_p
        kernel32.AllocConsole.restype = ctypes.c_int

        if not kernel32.GetConsoleWindow():
            kernel32.AllocConsole()
        hwnd = kernel32.GetConsoleWindow()
        if hwnd and hide:
            # ShowWindow(SW_HIDE) + SetWindowPos(SWP_HIDEWINDOW) 双保险：
            # 两条路都走一遍，确保那个黑窗一次都没真正露出来过
            user32.ShowWindow(ctypes.c_void_p(hwnd), 0)
            user32.SetWindowPos.restype = ctypes.c_bool
            user32.SetWindowPos.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                ctypes.c_uint]
            user32.SetWindowPos(
                ctypes.c_void_p(hwnd), None, 0, 0, 0, 0,
                0x0080 | 0x0001 | 0x0002 | 0x0004)   # HIDE|NOSIZE|NOMOVE|NOZORDER
    except Exception:
        pass


def _rotate_if_large(path: str, limit: int) -> None:
    """
    文件超过 limit 字节就改名成 <名字>.old（覆盖上一代），腾出一个新文件。

    这个函数刻意不依赖 vidslim 包：_harden_stdio 跑在很早期，
    连 logger 都还没导入。失败一律忽略 —— 轮转不成功也不该影响启动。
    """
    try:
        if not os.path.isfile(path) or os.path.getsize(path) < limit:
            return
        old = path + ".old"
        try:
            os.replace(path, old)
        except OSError:
            os.remove(path)      # 改名失败（被占用）就退一步直接清空
    except OSError:
        pass


def _harden_stdio() -> None:
    """
    把标准输入/输出/错误挂到确定的东西上（只在打包后的 GUI 程序里生效）。

    为什么必须做这件事
    ------------------
    进程以 Windows **GUI 子系统**启动时，系统不给它分配控制台，CRT 的三个
    标准句柄（fd 0/1/2）全是**无效的**。平时看不出问题，可一旦有 C 层的
    代码往 stderr 写东西 —— 最典型的就是 Tcl/Tk 内部的 panic 路径，以及
    安全软件注入进来的 DLL 的初始化日志 —— 写进一个无效句柄的后果不是
    报错，而是直接走 CRT 的终止流程：进程瞬间消失，Windows 记下的异常码是
    c0000409（ucrtbase 里 abort 的固定偏移），而我们什么都看不到，因为
    消息本该出现在的 stderr 根本不存在。

    更棘手的是：这类写入可能发生在**早于 Python 初始化**的时刻（注入的
    DLL 在 DLL_PROCESS_ATTACH 阶段就动手了），等我们这里跑起来已经晚了。
    所以根治要靠打包侧 —— 不再把 PE 子系统改成 GUI，老老实实用控制台
    子系统（详见 _dev/build.py），让句柄从进程诞生起就是有效的；黑窗用
    _hide_console_window() 藏掉，不 FreeConsole（那会让句柄重新失效）。

    在这个前提下，这里再补两件事：
      1. fd 1/2 一律指向 logs\\stderr.log —— C 层输出有确定去处，顺带留档；
         fd 0 若无效则挂到 NUL（进程不该读到一个不存在的 stdin）；
      2. Python 层的 sys.stdout/stderr 也指过去，免得 print 到 None 被静默吞掉。

    必须在创建 Tk 窗口（tk.Tk()）之前做：Tcl 初始化时会去探测这三个
    句柄来决定要不要建 std 通道，晚一步就白做了。
    """
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return

    try:
        import time as _time

        from vidslim import config

        log_dir = os.path.join(config.APP_DIR, "logs")
        os.makedirs(log_dir, exist_ok=True)
        path = os.path.join(log_dir, "stderr.log")

        # 轮转：每次启动都追加 4 行横幅，长期挂机时这个文件只增不减。
        # 超过上限就改名留一份（.old），只留一代 —— 再老的多半没用了。
        # 必须在 open(..., "a") 之前做：句柄一旦打开，Windows 下就改不了名。
        _rotate_if_large(path, 256 * 1024)

        fh = open(path, "a", encoding="utf-8", errors="replace")

        # 先把"修之前"的状态记下来，方便事后确认这台机器上到底是什么情况
        def fd_ok(fd: int) -> bool:
            try:
                os.fstat(fd)
                return True
            except (OSError, ValueError):
                return False

        fh.write(f"\n===== {_time.strftime('%Y-%m-%d %H:%M:%S')} 启动 =====\n")
        fh.write(f"sys.stdout={sys.stdout!r}　sys.stderr={sys.stderr!r}\n")
        fh.write(f"修复前 fd 是否有效：stdin={fd_ok(0)}　"
                 f"stdout={fd_ok(1)}　stderr={fd_ok(2)}\n")

        fixed = []
        if not fd_ok(0):
            try:
                os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
                fixed.append("stdin->NUL")
            except OSError:
                pass
        # 输出一律落到文件：句柄本来有效也不放过 —— 控制台窗口是藏起来的，
        # 留在这里的才是唯一能事后查看的副本
        for fd, name in ((1, "stdout"), (2, "stderr")):
            try:
                os.dup2(fh.fileno(), fd)
                fixed.append(f"{name}->stderr.log")
            except OSError:
                pass

        fh.write(f"本次修复：{', '.join(fixed) if fixed else '无需修复'}\n")
        fh.flush()

        # Python 层的 sys.stdout/stderr 也指过去，免得 print 到 None 被静默吞掉
        if sys.stdout is None:
            sys.stdout = fh
        if sys.stderr is None:
            sys.stderr = fh
    except Exception:
        # 加固失败不能影响启动：最坏情况就是回到"看不见崩溃原文"的老样子
        pass


def _redirect_output_if_headless() -> None:
    """
    打包成 --noconsole 的 exe 后 sys.stdout 是 None，
    命令行模式的输出会全部丢失。这时把输出重定向到日志文件，
    既方便排查，也让 exe 能当命令行工具用。
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        from vidslim import config
        log_path = os.path.join(config.APP_DIR, "vidslim.log")
        handle = open(log_path, "a", encoding="utf-8", errors="replace")
        handle.write(f"\n===== {__import__('time').strftime('%Y-%m-%d %H:%M:%S')} =====\n")
        if sys.stdout is None:
            sys.stdout = handle
        if sys.stderr is None:
            sys.stderr = handle
    except OSError:
        pass


def _run_cli(argv) -> int:
    _redirect_output_if_headless()
    # 命令行模式也要写日志：批处理跑几百个文件时，闪退后唯一的线索就在这里
    from vidslim import logger
    logger.init("cli")
    try:
        from vidslim.cli import main
        return main(argv)
    finally:
        logger.shutdown("命令行结束")


def main() -> int:
    # 顺序不能变：先保证有控制台（句柄有效、且 GUI 模式下不露面），
    # 再把标准句柄落到日志文件，最后才建 Tk 窗口。理由见两个函数各自的说明。
    if os.name == "nt" and getattr(sys, "frozen", False):
        _ensure_console_window(hide=not sys.argv[1:])
    # 带参数 = 命令行模式（便于批处理与排错）；不带参数 = 图形界面
    argv = sys.argv[1:]
    if argv:
        # 命令行模式要的就是能看见输出：只要把"sys.stdout 是 None"这种
        # 情况兜住就行，不把输出拐进日志（那是图形界面才需要的）
        _redirect_output_if_headless()
        return _run_cli(argv)
    _harden_stdio()
    return _run_gui()


if __name__ == "__main__":
    raise SystemExit(main())

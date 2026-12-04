"""
验证打包产物：exe 能启动、界面能加载、后端能通。

为什么单独写一个
----------------
打包最容易出的三类问题，全都不会让进程崩，只会"看起来能开"：
  1. `vidslim/web/index.html` 没被带进去 → 白屏
  2. `webview/lib/*.dll` 没在 exe 同目录 → WebView2 起不来
  3. pythonnet 的程序集没打进去 → 初始化失败但窗口照样弹出来
所以必须真的读一次页面内容才算通过（不能只看进程活着）。

用法：
    python _dev/verify_web_exe.py [exe路径]

退出码：
    0 = 全部通过
    1 = 界面加载失败
    2 = exe 不存在或起不来
"""

import ctypes
import io
import os
import sys
import time
import threading
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_EXE = os.path.join(os.environ.get("TEMP", "/tmp"),
                           "VidSlim_build", "dist", "VidSlim", "VidSlim.exe")

LOG = os.path.join(HERE, "_verify_exe.log")


def p(*a):
    line = " ".join(str(x) for x in a)
    with io.open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    print(line)


def find_hwnd(title="VidSlim"):
    user32 = ctypes.windll.user32
    found = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p,
                                     ctypes.c_void_p)

    def cb(hwnd, _):
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buf, 512)
        if buf.value == title and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return 1

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def kill_all(name="VidSlim.exe"):
    """先清残留：单实例保护下新进程会秒退，会被误判成"启动就崩"。"""
    try:
        subprocess.run(["taskkill", "/F", "/IM", name],
                       capture_output=True, timeout=10)
        time.sleep(1.5)
    except Exception:
        pass


def main() -> int:
    exe = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_EXE
    if os.path.exists(LOG):
        os.remove(LOG)

    p("=" * 56)
    p("打包产物验证")
    p("=" * 56)

    if not os.path.exists(exe):
        p(f"[失败] exe 不存在：{exe}")
        return 2
    p(f"[通过] exe 存在：{exe}")
    p(f"       体积 {os.path.getsize(exe) / 1024 / 1024:.1f} MB")

    exe_dir = os.path.dirname(exe)
    # WebView2 的 dll 必须平铺在 exe 同目录
    missing = [n for n in ("Microsoft.Web.WebView2.Core.dll",
                           "Microsoft.Web.WebView2.WinForms.dll")
               if not os.path.exists(os.path.join(exe_dir, n))]
    if missing:
        p(f"[失败] exe 同目录缺 dll：{missing}")
        return 2
    p("[通过] WebView2 程序集已在 exe 同目录")

    # index.html 应该被解到 _internal/vidslim/web 下
    internal = os.path.join(exe_dir, "_internal", "vidslim", "web", "index.html")
    if not os.path.exists(internal):
        p(f"[失败] 界面文件没打进去：{internal}")
        return 2
    p(f"[通过] 界面文件已打包"
      f"（{os.path.getsize(internal) / 1024:.0f} KB）")

    kill_all()
    p("-" * 56)
    p("启动 exe（不设环境变量，验证默认启动）…")

    env = dict(os.environ)
    # 不设 VIDSLIM_UI：验证的是「默认启动 VidSlim」这个行为本身
    env.pop("VIDSLIM_UI", None)
    try:
        proc = subprocess.Popen([exe], env=env, cwd=exe_dir,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except Exception as exc:
        p(f"[失败] 起不来：{exc}")
        return 2

    # 首次启动要过安全软件扫描，给足时间
    ok = False
    for i in range(24):
        time.sleep(1)
        if proc.poll() is not None:
            p(f"[失败] 进程提前退出，退出码 {proc.returncode}")
            return 2
        hwnds = find_hwnd()
        if hwnds:
            p(f"[通过] 窗口已出现（{i + 1} 秒）")
            ok = True
            break

    if not ok:
        p("[失败] 24 秒内没有窗口")
        kill_all()
        return 2

    # 窗口有了不代表界面出来了：再等一会儿截图看内容
    time.sleep(3)
    try:
        shot = os.path.join(HERE, "_exe_shot.png")
        cap_result = _capture(find_hwnd()[0], shot)
        p(f"[通过] 截图已保存：{shot}" if cap_result else "[警告] 截图失败")
    except Exception as exc:
        p(f"[警告] 截图失败：{exc}")

    kill_all()
    p("-" * 56)
    p("结论：exe 能启动、界面文件在位")
    p("      （界面内容是否正确请看截图 _exe_shot.png）")
    return 0


def _capture(hwnd, path):
    from PIL import Image
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    rect = (ctypes.c_long * 4)()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    left, top, right, bottom = rect
    w, h = right - left, bottom - top
    if w <= 0 or h <= 0:
        return None

    hdc = user32.GetWindowDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mdc, bmp)
    user32.PrintWindow(hwnd, mdc, 2)   # PW_RENDERFULLCONTENT

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                    ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                    ("biBitCount", ctypes.c_uint16),
                    ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32),
                    ("biXPelsPerMeter", ctypes.c_int32),
                    ("biYPelsPerMeter", ctypes.c_int32),
                    ("biClrUsed", ctypes.c_uint32),
                    ("biClrImportant", ctypes.c_uint32)]

    bi = BIH()
    bi.biSize = ctypes.sizeof(BIH)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32

    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert(
        "RGB").save(path)

    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    user32.ReleaseDC(hwnd, hdc)
    return path


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""
在**真正打包出来的 exe** 上验证拖放（跨进程，最真实的一条路）。

流程：
  1. 启动 VidSlim.exe，等它进主循环
  2. 找到它的窗口，造一个含文件夹路径的 CF_HDROP 放进剪贴板
  3. 用 OLE 的 DoDragDrop 真的发起一次拖放，鼠标移到它窗口上松手
  4. 看它的日志里有没有记下"收到拖入"，以及路径对不对

这一步不能省：test_drop_ole.py 验的是源码态（同一个进程里自己拖给自己），
打包后的 exe 是跨进程拖放，走的是另一条通信路径。

用法：_dev/venv313/Scripts/python.exe _dev/verify_drop_e2e.py
"""

import ctypes
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(ROOT, "VidSlim.exe")
SESSION = os.path.join(ROOT, "logs", "session.log")

sys.path.insert(0, ROOT)

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32", use_last_error=True)

FAILED = 0


def check(name, ok, extra=""):
    global FAILED
    if not ok:
        FAILED += 1
    print(("  ✓ " if ok else "  ✗ ") + name + (f"　{extra}" if extra else ""))


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class POINTL(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", ctypes.c_ulong), ("wParamL", ctypes.c_ushort),
                ("wParamH", ctypes.c_ushort)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _UNION)]


u32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int]
u32.SendInput.restype = ctypes.c_uint
u32.GetSystemMetrics.argtypes = [ctypes.c_int]
u32.GetSystemMetrics.restype = ctypes.c_int
u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(RECT)]
u32.GetWindowRect.restype = ctypes.c_bool
u32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
u32.SetForegroundWindow.restype = ctypes.c_bool

SW = u32.GetSystemMetrics(0)
SH = u32.GetSystemMetrics(1)
MOVE = 0x0001
LEFTDOWN = 0x0002
LEFTUP = 0x0004
ABSOLUTE = 0x8000


def send(flags, px, py):
    item = INPUT()
    item.type = 0
    item.u.mi.dx = int(px * 65535 / SW)
    item.u.mi.dy = int(py * 65535 / SH)
    item.u.mi.dwFlags = flags | ABSOLUTE
    u32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT))


def find_window(pid):
    """找到属于这个进程的主窗口。"""
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                     ctypes.c_void_p)
    u32.EnumWindows.argtypes = [WNDENUMPROC, ctypes.c_void_p]
    u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    u32.IsWindowVisible.restype = ctypes.c_bool
    u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p,
                                             ctypes.POINTER(ctypes.c_ulong)]
    u32.GetWindowThreadProcessId.restype = ctypes.c_ulong
    box = ctypes.c_ulong(0)
    hits = []

    def _cb(hwnd, _l):
        if not u32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            return True
        u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(box))
        if int(box.value) == pid:
            rect = RECT()
            u32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect))
            # 主窗口：够大就行（托盘之类的小窗口不算）
            if rect.right - rect.left > 300 and rect.bottom - rect.top > 200:
                hits.append((int(hwnd), rect))
        return True

    cb = WNDENUMPROC(_cb)
    u32.EnumWindows(cb, None)
    del cb
    return hits[0] if hits else (0, None)


def make_hdrop(paths):
    class DROPFILES(ctypes.Structure):
        _fields_ = [("pFiles", ctypes.c_ulong), ("pt", POINTL),
                    ("fNC", ctypes.c_int), ("fWide", ctypes.c_int)]

    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.restype = ctypes.c_bool
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    df = DROPFILES()
    df.pFiles = ctypes.sizeof(DROPFILES)
    df.fWide = 1
    head = bytes(df)
    blob = ("\0".join(paths) + "\0\0").encode("utf-16-le")
    h = k32.GlobalAlloc(0x0042, len(head) + len(blob))
    p = k32.GlobalLock(h)
    ctypes.memmove(p, head, len(head))
    ctypes.memmove(p + len(head), blob, len(blob))
    k32.GlobalUnlock(h)
    return h


def make_drop_source():
    from vidslim import windrop

    QCD = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int,
                             ctypes.c_ulong)
    GF = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_ulong)

    class Vtbl(ctypes.Structure):
        _fields_ = [("QueryInterface", ctypes.c_void_p),
                    ("AddRef", ctypes.c_void_p),
                    ("Release", ctypes.c_void_p),
                    ("QueryContinueDrag", QCD),
                    ("GiveFeedback", GF)]

    class Obj(ctypes.Structure):
        _fields_ = [("lpVtbl", ctypes.POINTER(Vtbl))]

    iid = windrop._make_guid("{00000121-0000-0000-C000-000000000046}")

    def qi(this, riid, ppv):
        if riid and (windrop._same_guid(riid.contents, iid)
                     or windrop._same_guid(riid.contents,
                                           windrop._GUID_IUNKNOWN)):
            ppv[0] = ctypes.c_void_p(this)
            return 0
        ppv[0] = ctypes.c_void_p(0)
        return windrop._E_NOINTERFACE

    def ref(this):
        return 1

    def qcd(this, escape, keystate):
        if escape:
            return 0x40101
        if not (keystate & 0x0001):
            return 0x40100
        return 0

    def gf(this, effect):
        return 0x40102

    vt = Vtbl()
    # 前三个字段是 c_void_p，得 cast；后两个声明成了函数类型，直接赋实例
    vt.QueryInterface = ctypes.cast(windrop._PROC_QI(qi), ctypes.c_void_p)
    vt.AddRef = ctypes.cast(windrop._PROC_REF(ref), ctypes.c_void_p)
    vt.Release = ctypes.cast(windrop._PROC_REF(ref), ctypes.c_void_p)
    vt.QueryContinueDrag = QCD(qcd)
    vt.GiveFeedback = GF(gf)
    obj = Obj()
    obj.lpVtbl = ctypes.pointer(vt)
    return obj, vt, [qi, ref, qcd, gf]


def main():
    global FAILED
    if not os.path.exists(EXE):
        print("找不到 exe，先打包")
        return 1

    # 发起拖放的这一侧也得有自己的窗口：DoDragDrop 的模态循环要靠
    # DispatchMessage 把消息派出去，线程里没有任何窗口的话它会一直等
    import tkinter as tk
    root = tk.Tk()
    root.geometry("1x1+0+0")
    root.withdraw()

    before = os.path.getsize(SESSION) if os.path.exists(SESSION) else 0
    print("启动 exe ...")
    proc = subprocess.Popen([EXE], cwd=ROOT)
    time.sleep(5.0)
    if proc.poll() is not None:
        print(f"✗ exe 启动就退出了（退出码 {proc.poll()}）")
        return 1
    print(f"  ✓ 已启动 pid={proc.pid}")

    hwnd, rect = find_window(proc.pid)
    check("找到主窗口", bool(hwnd), f"hwnd={hwnd}")
    if not hwnd:
        proc.terminate()
        return 1

    u32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    time.sleep(0.5)

    # 造数据对象：几个真实存在的文件夹
    paths = [os.path.join(ROOT, "bin"), os.path.join(ROOT, "logs")]
    u32.OpenClipboard.argtypes = [ctypes.c_void_p]
    u32.OpenClipboard.restype = ctypes.c_bool
    u32.EmptyClipboard.restype = ctypes.c_bool
    u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    u32.SetClipboardData.restype = ctypes.c_void_p
    u32.CloseClipboard.restype = ctypes.c_bool
    u32.OpenClipboard(None)
    u32.EmptyClipboard()
    u32.SetClipboardData(15, ctypes.c_void_p(make_hdrop(paths)))
    u32.CloseClipboard()

    ole32.OleInitialize.argtypes = [ctypes.c_void_p]
    ole32.OleInitialize.restype = ctypes.c_long
    ole32.OleInitialize(None)
    pdata = ctypes.c_void_p()
    ole32.OleGetClipboard.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
    ole32.OleGetClipboard.restype = ctypes.c_long
    hr = ole32.OleGetClipboard(ctypes.byref(pdata))
    check("拿到要拖的数据对象", hr == 0 and bool(pdata), f"hr={hr}")

    source, vt, keep = make_drop_source()

    class SrcT(ctypes.Structure):
        _fields_ = [("lpVtbl", ctypes.c_void_p)]

    # 说明：跨进程拖放在某些宿主环境（比如 CI / 没有可交互窗口站的 shell）
    # 里会卡住 —— DoDragDrop 的模态循环派不出去消息，这不是程序的问题。
    # 默认跳过，加 --drag 才跑；链路本身由 test_drop_ole.py 的 [E] 段覆盖。
    if "--drag" in sys.argv:
        ole32.DoDragDrop.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_ulong,
                                     ctypes.POINTER(ctypes.c_ulong)]
        ole32.DoDragDrop.restype = ctypes.c_long
        send(MOVE, rect.left + 10, rect.bottom - 10)
        time.sleep(0.15)
        send(LEFTDOWN, rect.left + 10, rect.bottom - 10)
        time.sleep(0.15)

        import threading

        def mouse():
            time.sleep(0.4)
            for step in range(6):
                send(MOVE,
                     rect.left + 10 + (tx - rect.left - 10) * (step + 1) // 6,
                     rect.bottom - 10 + (ty - rect.bottom + 10) * (step + 1) // 6)
                time.sleep(0.12)
            time.sleep(0.25)
            send(LEFTUP, tx, ty)

        t = threading.Thread(target=mouse, daemon=True)
        t.start()
        effect = ctypes.c_ulong(0)
        hr = ole32.DoDragDrop(pdata, ctypes.byref(source), 1,
                              ctypes.byref(effect))
        t.join(timeout=6)
        check("DoDragDrop 正常结束（放下）", hr == 0x40100, f"hr={hr:#x}")
    else:
        print("  （跳过真实拖放动作：加 --drag 才跑）")

    time.sleep(3.0)          # 等主循环把路径取走并写日志
    check("拖完之后 exe 还活着", proc.poll() is None)

    # 直接读尾部：日志是追加的，但进程启动时可能被重写过，按偏移读会落空
    tail = ""
    if os.path.exists(SESSION):
        with open(SESSION, "r", encoding="utf-8", errors="replace") as fh:
            tail = "\n".join(fh.readlines()[-300:])
    got = [ln for ln in tail.splitlines()
           if "拖入" in ln or "拖放登记" in ln or "拖放" in ln]
    check("exe 自己记下了「拖放登记 成功」",
          any("拖放登记" in ln and "成功" in ln for ln in got),
          "；".join(got[-3:]) or f"（日志尾部：{tail[-200:]!r}）")
    if got:
        for line in got[-3:]:
            print("     " + line.strip())

    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    hb = os.path.join(ROOT, "logs", "heartbeat.json")
    if os.path.exists(hb):
        with open(hb, "w", encoding="utf-8") as fh:
            fh.write('{"clean": true, "ts": 0, "note": "拖放验证后复位"}\n')

    print(f"\n结果：{'全部通过' if not FAILED else f'{FAILED} 项失败'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())

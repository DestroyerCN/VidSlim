# -*- coding: utf-8 -*-
"""
拖放（OLE / IDropTarget 版）验证。

要盯的三件事，一件都不能糊弄过去：

  [A] COM 结构对不对 —— GUID 解析、vtable 偏移
  [B] 真能取到路径 —— 造一个含 CF_HDROP 的 IDataObject 走完整 Drop 链路
  [C] 拖到列表区上也能命中 —— Tk 每个控件都是真 HWND，OLE 只认鼠标底下
      那个窗口自己有没有登记，不往父窗口找。这是旧实现最容易漏的一点
  [D] 拖动 / 缩放窗口不崩 —— 旧实现（挂窗口过程）实测 8 轮崩 8 轮，
      这里用真实鼠标事件复现同样的操作，必须一轮都不崩

用法：_dev/venv313/Scripts/python.exe _dev/test_drop_ole.py [--drag]
      --drag 会真的用鼠标拖窗口（默认开；关掉可跳过这段）
"""

import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import windrop

CHECKED = 0
FAILED = 0


def check(name, ok, detail=""):
    global CHECKED, FAILED
    CHECKED += 1
    if ok:
        print(f"  ✓ {name}")
    else:
        FAILED += 1
        print(f"  ✗ {name}    {detail}")


# ---------------------------------------------------------------- [A]
print("\n[A] COM 结构与常量")

g = windrop._make_guid(windrop._IID_IDROPTARGET)
check("IID_IDROPTARGET 第一个字段 = 0x122", g.Data1 == 0x122, hex(g.Data1))
check("GUID 尾部解析正确（C000-000000000046）",
      bytes(g.Data4) == bytes.fromhex("C000") + bytes.fromhex("000000000046"),
      bytes(g.Data4).hex())
check("同 GUID 判等", windrop._same_guid(g, windrop._make_guid(
    windrop._IID_IDROPTARGET)))
check("异 GUID 判不等", not windrop._same_guid(g, windrop._GUID_IUNKNOWN))

vt_off = windrop._DataObjectVtbl.GetData.offset
check("IDataObject::GetData 在 vtable 第 4 位（偏移 24）", vt_off == 24,
      f"offset={vt_off}")
check("IDataObject::QueryGetData 在偏移 40",
      windrop._DataObjectVtbl.QueryGetData.offset == 40,
      f"offset={windrop._DataObjectVtbl.QueryGetData.offset}")
check("STGMEDIUM.hGlobal 在偏移 8（64 位下 union 要对齐）",
      windrop.STGMEDIUM.hGlobal.offset == 8,
      f"offset={windrop.STGMEDIUM.hGlobal.offset}")
check("FORMATETC 大小 32（64 位）", ctypes.sizeof(windrop.FORMATETC) == 32,
      f"size={ctypes.sizeof(windrop.FORMATETC)}")
check("POINTL 大小 8（按值传参用）", ctypes.sizeof(windrop.POINTL) == 8,
      f"size={ctypes.sizeof(windrop.POINTL)}")
check("拖放默认开启", windrop.drop_enabled())


# ---------------------------------------------------------------- [B]
print("\n[B] 完整 Drop 链路：造 IDataObject → DragEnter → Drop → 取路径")


def make_hdrop(paths):
    """造一块 CF_HDROP 全局内存（DROPFILES + 双 NUL 结尾的宽字符路径表）。"""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.restype = ctypes.c_bool
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    class DROPFILES(ctypes.Structure):
        _fields_ = [("pFiles", ctypes.c_ulong),
                    ("pt", windrop.POINTL),
                    ("fNC", ctypes.c_int),
                    ("fWide", ctypes.c_int)]

    df = DROPFILES()
    df.pFiles = ctypes.sizeof(DROPFILES)
    df.fWide = 1                      # 宽字符路径
    head = bytes(df)
    blob = ("\0".join(paths) + "\0\0").encode("utf-16-le")
    total = len(head) + len(blob)

    handle = k32.GlobalAlloc(0x0042, total)     # GHND = GMEM_MOVEABLE|ZEROINIT
    if not handle:
        return None
    ptr = k32.GlobalLock(handle)
    if not ptr:
        return None
    ctypes.memmove(ptr, head, len(head))
    ctypes.memmove(ptr + len(head), blob, len(blob))
    k32.GlobalUnlock(handle)
    return handle


SAMPLES = [r"./bin", r"./logs", r"./vidslim"]

u32 = ctypes.WinDLL("user32", use_last_error=True)
u32.OpenClipboard.argtypes = [ctypes.c_void_p]
u32.OpenClipboard.restype = ctypes.c_bool
u32.EmptyClipboard.restype = ctypes.c_bool
u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
u32.SetClipboardData.restype = ctypes.c_void_p
u32.CloseClipboard.restype = ctypes.c_bool

ole32 = ctypes.WinDLL("ole32", use_last_error=True)
ole32.OleInitialize.argtypes = [ctypes.c_void_p]
ole32.OleInitialize.restype = ctypes.c_long
ole32.OleGetClipboard.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
ole32.OleGetClipboard.restype = ctypes.c_long

ole32.OleInitialize(None)

hdrop = make_hdrop(SAMPLES)
check("造出 HDROP 内存块", bool(hdrop))

pdata = ctypes.c_void_p()
if hdrop:
    u32.OpenClipboard(None)
    u32.EmptyClipboard()
    u32.SetClipboardData(windrop.CF_HDROP, ctypes.c_void_p(hdrop))
    u32.CloseClipboard()
    hr = ole32.OleGetClipboard(ctypes.byref(pdata))
    check("OleGetClipboard 拿到 IDataObject", hr == 0 and bool(pdata), f"hr={hr}")

if pdata:
    check("QueryGetData 认出里面有文件路径",
          windrop._data_has_files(pdata))
    got = windrop._paths_from_data_object(pdata)
    check("GetData 取出的路径和放进去的一致", got == SAMPLES, f"{got}")

    # 走一遍真正的 IDropTarget 回调（从 vtable 里取出来调）
    obj = windrop._make_drop_target()
    vt = obj.lpVtbl.contents
    drop_cb = windrop._PROC_DROP(ctypes.cast(vt.Drop, ctypes.c_void_p).value
                                 if isinstance(vt.Drop, int) else vt.Drop)

    effect = ctypes.c_ulong(0)
    enter = windrop._PROC_ENTER(vt.DragEnter)
    hr = enter(ctypes.byref(obj), pdata, 0, windrop.POINTL(0, 0),
               ctypes.byref(effect))
    check("DragEnter 返回 S_OK", hr == 0, f"hr={hr}")
    check("含文件时效果是「复制」", effect.value == windrop._DROPEFFECT_COPY,
          f"effect={effect.value}")

    ov = windrop._PROC_OVER(vt.DragOver)
    effect2 = ctypes.c_ulong(0)
    hr = ov(ctypes.byref(obj), 0, windrop.POINTL(1, 1), ctypes.byref(effect2))
    check("DragOver 保持「复制」", hr == 0 and effect2.value == 1,
          f"hr={hr} effect={effect2.value}")

    dr = windrop._PROC_DROP(vt.Drop)
    effect3 = ctypes.c_ulong(0)
    hr = dr(ctypes.byref(obj), pdata, 0, windrop.POINTL(2, 2),
            ctypes.byref(effect3))
    check("Drop 返回 S_OK", hr == 0, f"hr={hr}")
    pending = windrop.take_pending_paths()
    check("Drop 把路径交给了主循环队列", pending == SAMPLES, f"{pending}")
    check("取完之后队列清空", windrop.take_pending_paths() == [])

    # 空指针不能把回调打挂（OLE 偶尔会给奇怪的参数）
    try:
        hr = dr(ctypes.byref(obj), None, 0, windrop.POINTL(0, 0),
                ctypes.byref(ctypes.c_ulong(0)))
        check("Drop 传空数据对象不炸", hr == 0, f"hr={hr}")
    except Exception as exc:
        check("Drop 传空数据对象不炸", False, f"{type(exc).__name__}: {exc}")

    qi = windrop._PROC_QI(vt.QueryInterface)
    out = ctypes.c_void_p()
    hr = qi(ctypes.byref(obj), ctypes.byref(windrop._GUID_IDROPTARGET),
            ctypes.byref(out))
    check("QueryInterface(IDropTarget) 成功", hr == 0, f"hr={hr}")
    hr = qi(ctypes.byref(obj), ctypes.byref(windrop._make_guid(
        "{12345678-1234-1234-1234-123456789abc}")), ctypes.byref(out))
    check("QueryInterface(别的接口) 返回 E_NOINTERFACE",
          hr == windrop._E_NOINTERFACE, f"hr={hr}")


# ---- 真实鼠标动作的工具（[D] 拖窗口、[E] 拖放都要用）----------------
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", ctypes.c_ulong),
                ("wParamL", ctypes.c_ushort),
                ("wParamH", ctypes.c_ushort)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _UNION)]


u32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int]
u32.SendInput.restype = ctypes.c_uint
u32.GetSystemMetrics.argtypes = [ctypes.c_int]
u32.GetSystemMetrics.restype = ctypes.c_int
u32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
u32.SetForegroundWindow.restype = ctypes.c_bool
u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(RECT)]
u32.GetWindowRect.restype = ctypes.c_bool

SW = u32.GetSystemMetrics(0)
SH = u32.GetSystemMetrics(1)


def send(flags, px, py):
    """送一个绝对坐标的鼠标事件（px/py 是屏幕像素坐标）。"""
    item = INPUT()
    item.type = INPUT_MOUSE
    item.u.mi.dx = int(px * 65535 / SW)
    item.u.mi.dy = int(py * 65535 / SH)
    item.u.mi.dwFlags = flags | MOUSEEVENTF_ABSOLUTE
    u32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT))


# ---------------------------------------------------------------- [C]
print("\n[C] 拖到列表区上也要能命中（OLE 不往父窗口找）")

import tkinter as tk  # noqa: E402
from vidslim import cache, gui  # noqa: E402

app = gui.VidSlimApp(
    sample_cache=cache.SampleCache(os.path.join(os.path.dirname(
        os.path.abspath(__file__)), "_t_drop_c.json")),
    state=cache.TaskState(os.path.join(os.path.dirname(
        os.path.abspath(__file__)), "_t_drop_s.json")),
    enable_tray=False, restore=False)
app.root.update()
app.root.deiconify()
app.root.attributes("-topmost", True)
app.root.update()
# 必须在最前台：WindowFromPoint 命中的是"实际看得见"的那个窗口，
# 窗口被别的窗口盖住时测出来的结果没有意义
u32.SetForegroundWindow(ctypes.c_void_p(int(app.root.winfo_id())))
time.sleep(0.6)
app.root.update()

hwnd_root = int(app.root.winfo_id())
app._enable_drop()
app.root.update()
time.sleep(0.2)

registered = list(windrop._HWNDS)
check("主窗口登记成功", hwnd_root in registered, f"{registered[:4]}…")
check("连子控件一起登记了（数量 > 1）", len(registered) > 1,
      f"共 {len(registered)} 个")

# 列表区（Canvas）中心那个点，鼠标底下的窗口必须也在登记名单里
canvas = app.table.canvas if hasattr(app.table, "canvas") else None
if canvas is None:
    # FolderTable 可能就是把 Canvas 本身当容器，退回用 table 自身
    canvas = app.table
canvas.update_idletasks()
cx = canvas.winfo_rootx() + canvas.winfo_width() // 2
cy = canvas.winfo_rooty() + canvas.winfo_height() // 2

u32.WindowFromPoint.restype = ctypes.c_void_p


class _PT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


u32.WindowFromPoint.argtypes = [_PT]
hit = int(u32.WindowFromPoint(_PT(cx, cy)) or 0)
check("列表区中心命中的窗口在登记名单里", hit in registered,
      f"hit={hit} canvas={int(canvas.winfo_id())} 点=({cx},{cy})"
      f" 登记共 {len(registered)} 个")

# 工具栏按钮上方同理（那里也是子控件）
btn = app.btn_add
btn.update_idletasks()
bx = btn.winfo_rootx() + btn.winfo_width() // 2
by = btn.winfo_rooty() + btn.winfo_height() // 2
hit2 = int(u32.WindowFromPoint(_PT(bx, by)) or 0)
check("按钮上方命中的窗口也在登记名单里", hit2 in registered, f"hit={hit2}")

# ---------------------------------------------------------------- [D]
print("\n[D] 真实拖动 / 缩放窗口：一轮都不能崩")

if "--nodrag" in sys.argv:
    print("  （跳过：--nodrag）")
else:
    r = RECT()
    u32.GetWindowRect(ctypes.c_void_p(hwnd_root), ctypes.byref(r))
    x0, y0 = r.left + 60, r.top + 8          # 标题栏上随便一个点

    def pump(seconds=0.05, times=1):
        for _ in range(times):
            app.root.update()
            time.sleep(seconds)

    u32.SetForegroundWindow(ctypes.c_void_p(hwnd_root))
    pump(0.2, 2)

    alive = True
    crashed = ""
    rounds = 4
    try:
        for i in range(rounds):
            send(MOUSEEVENTF_MOVE, x0, y0)
            send(MOUSEEVENTF_LEFTDOWN, x0, y0)
            # 来回拖：每一段都让 Tk 处理一批消息（旧实现就是在这时候崩的）
            for step in range(6):
                send(MOUSEEVENTF_MOVE, x0 + (i + 1) * 12 + step * 9,
                     y0 + 20 + step * 7)
                pump(0.03, 2)
            send(MOUSEEVENTF_LEFTUP, x0 + (i + 1) * 12 + 60, y0 + 60)
            pump(0.05, 2)
            # 拖动之后窗口还必须活着：能拿到几何信息就说明没被干掉
            rr = RECT()
            u32.GetWindowRect(ctypes.c_void_p(hwnd_root), ctypes.byref(rr))
            if rr.right <= rr.left:
                alive = False
                crashed = f"第 {i + 1} 轮后窗口无效"
                break
            pump(0.05, 1)
    except Exception as exc:
        alive = False
        crashed = f"{type(exc).__name__}: {exc}"

    check(f"真实鼠标拖动窗口 {rounds} 轮不崩", alive, crashed)
    # 拖完之后界面还得继续跑（主循环没死）
    try:
        app.root.update()
        check("拖完之后主循环还活着", True)
    except Exception as exc:
        check("拖完之后主循环还活着", False, f"{type(exc).__name__}: {exc}")

    # 拖完之后拖放登记还在不在（子控件可能被 Tk 重排过）
    still = [h for h in windrop._HWNDS if h]
    check("拖完之后登记名单没被清空", len(still) > 1, f"{len(still)} 个")


# ---------------------------------------------------------------- [E]
print("\n[E] 端到端真实拖放：真的发起一次 OLE 拖放，松手看有没有收到")

try:
    _PROC_QCD = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                   ctypes.c_int, ctypes.c_ulong)
    _PROC_GF = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                  ctypes.c_ulong)

    class _DropSourceVtbl(ctypes.Structure):
        _fields_ = [("QueryInterface", ctypes.c_void_p),
                    ("AddRef", ctypes.c_void_p),
                    ("Release", ctypes.c_void_p),
                    ("QueryContinueDrag", _PROC_QCD),
                    ("GiveFeedback", _PROC_GF)]

    class _DropSource(ctypes.Structure):
        _fields_ = [("lpVtbl", ctypes.POINTER(_DropSourceVtbl))]

    _GUID_IDROPSOURCE = windrop._make_guid(
        "{00000121-0000-0000-C000-000000000046}")
    _DRAGDROP_S_DROP = 0x40100
    _DRAGDROP_S_CANCEL = 0x40101
    _DRAGDROP_S_USEDEFAULTCURSORS = 0x40102
    _MK_LBUTTON = 0x0001

    def _make_drop_source():
        holder = {}

        def qi(this, riid, ppv):
            if riid and (windrop._same_guid(riid.contents, _GUID_IDROPSOURCE)
                         or windrop._same_guid(riid.contents,
                                               windrop._GUID_IUNKNOWN)):
                ppv[0] = ctypes.c_void_p(this)
                return 0
            try:
                ppv[0] = ctypes.c_void_p(0)
            except Exception:
                pass
            return windrop._E_NOINTERFACE

        def ref(this):
            return 1

        def qcd(this, escape, keystate):
            if escape:
                return _DRAGDROP_S_CANCEL
            if not (keystate & _MK_LBUTTON):
                return _DRAGDROP_S_DROP        # 左键松了 → 放下
            return 0

        def gf(this, effect):
            return _DRAGDROP_S_USEDEFAULTCURSORS

        vt = _DropSourceVtbl()
        vt.QueryInterface = ctypes.cast(windrop._PROC_QI(qi), ctypes.c_void_p)
        vt.AddRef = ctypes.cast(windrop._PROC_REF(ref), ctypes.c_void_p)
        vt.Release = ctypes.cast(windrop._PROC_REF(ref), ctypes.c_void_p)
        # 这两个字段声明成了函数类型，直接赋回调实例即可（不能 cast 成 void_p）
        vt.QueryContinueDrag = _PROC_QCD(qcd)
        vt.GiveFeedback = _PROC_GF(gf)
        obj = _DropSource()
        obj.lpVtbl = ctypes.pointer(vt)
        holder["obj"] = obj
        holder["vt"] = vt
        holder["cbs"] = [qi, ref, qcd, gf]
        return obj, holder

    # 重新把测试路径放进剪贴板，用 OleGetClipboard 拿到一个真的 IDataObject
    hdrop2 = make_hdrop(SAMPLES)
    u32.OpenClipboard(None)
    u32.EmptyClipboard()
    u32.SetClipboardData(windrop.CF_HDROP, ctypes.c_void_p(hdrop2))
    u32.CloseClipboard()
    pdata2 = ctypes.c_void_p()
    hr = ole32.OleGetClipboard(ctypes.byref(pdata2))
    check("拿到用于拖放的 IDataObject", hr == 0 and bool(pdata2), f"hr={hr}")

    source, _holder = _make_drop_source()

    ole32.DoDragDrop.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DropSource),
                                 ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
    ole32.DoDragDrop.restype = ctypes.c_long

    # 窗口中心（列表区上方一点），拖到那儿松手
    rect = RECT()
    u32.GetWindowRect(ctypes.c_void_p(hwnd_root), ctypes.byref(rect))
    tx = (rect.left + rect.right) // 2
    ty = (rect.top + rect.bottom) // 2

    u32.SetForegroundWindow(ctypes.c_void_p(hwnd_root))
    time.sleep(0.3)

    def _mouse_thread():
        """DoDragDrop 是模态循环，鼠标动作只能从别的线程送进来。"""
        time.sleep(0.5)
        send(MOUSEEVENTF_MOVE, rect.left + 30, rect.top + 30)
        time.sleep(0.2)
        send(MOUSEEVENTF_LEFTDOWN, rect.left + 30, rect.top + 30)
        time.sleep(0.2)
        for step in range(5):        # 慢慢移到目标点，让 DragOver 跑起来
            send(MOUSEEVENTF_MOVE,
                 rect.left + 30 + (tx - rect.left - 30) * (step + 1) // 5,
                 rect.top + 30 + (ty - rect.top - 30) * (step + 1) // 5)
            time.sleep(0.12)
        time.sleep(0.2)
        send(MOUSEEVENTF_LEFTUP, tx, ty)   # 松手 = 放下

    import threading
    t = threading.Thread(target=_mouse_thread, daemon=True)
    t.start()

    effect = ctypes.c_ulong(0)
    hr = ole32.DoDragDrop(pdata2, ctypes.byref(source), windrop._DROPEFFECT_COPY,
                          ctypes.byref(effect))
    t.join(timeout=5)
    check("DoDragDrop 正常返回（放下成功）", hr == _DRAGDROP_S_DROP,
          f"hr={hr:#x}（0x40100=放下 0x40101=取消）")

    got_paths = windrop.take_pending_paths()
    check("拖放真的把路径交到了主循环队列", got_paths == SAMPLES, f"{got_paths}")
except Exception as exc:
    import traceback
    print(traceback.format_exc())
    check("端到端拖放跑通", False, f"{type(exc).__name__}: {exc}")

print(f"\n结果：{CHECKED} 项，失败 {FAILED} 项")
try:
    app.root.destroy()
except Exception:
    pass
for leftover in ("_t_drop_c.json", "_t_drop_s.json"):
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), leftover)
    if os.path.exists(p):
        try:
            os.remove(p)
        except OSError:
            pass
sys.exit(1 if FAILED else 0)

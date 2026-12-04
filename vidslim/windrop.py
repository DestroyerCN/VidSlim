# -*- coding: utf-8 -*-
"""
Windows 拖放取路径（纯 ctypes，不引第三方库）。

tkinter 原生的文件夹选择框只能选**一个**，而实际用法常常是「在资源管理器
里框选多个文件夹 → 一次性全加进来」。这是 Windows 原生能力，tkinter 没
暴露，所以自己搭：RegisterDragDrop 登记窗口 + 实现一个 IDropTarget。
只用 ctypes 调系统 API，打包不需要额外依赖。

拖放**不走子类化窗口过程**：Python 回调挂在窗口过程链上会被同线程重入，
用户一拖动窗口就崩（结论与证据见 `开发记录.md` 第 5 节）。这里用 OLE
拖放，窗口过程链完全不碰。

COM 回调的三条规矩：
  1. 回调里**绝不碰 Tk** —— 只取路径入队，处理交给 take_pending_paths()
  2. 回调对象必须常驻模块级变量 —— 被 GC 回收后 OLE 一调用就是野指针
  3. 非 Windows 平台退化成"什么都不做"，导入不能炸
"""

import ctypes
import os
import threading
from typing import List

IS_WINDOWS = os.name == "nt"

# CF_HDROP：OLE 拖放取路径时用的数据格式（DragQueryFileW 认它）
CF_HDROP = 15

# DragQueryFile 的 iFile 取这个值时返回文件总数
_DRAG_QUERY_COUNT = 0xFFFFFFFF

# OLE 常量
_S_OK = 0
_S_FALSE = 1
_E_NOINTERFACE = -2147467262          # 0x80004002
_E_ALREADYREGISTERED = -2147221247    # 0x80040101 DRAGDROP_E_ALREADYREGISTERED
_DROPEFFECT_NONE = 0
_DROPEFFECT_COPY = 1
_DVASPECT_CONTENT = 1
_TYMED_HGLOBAL = 1

_IID_IUNKNOWN = "{00000000-0000-0000-C000-000000000046}"
_IID_IDROPTARGET = "{00000122-0000-0000-C000-000000000046}"


def normalize_dirs(paths: List[str]) -> List[str]:
    """去掉重复和明显无效项，保留顺序（界面按用户选择顺序展示）。"""
    seen = set()
    out: List[str] = []
    for item in paths or []:
        item = (item or "").strip().strip('"').strip()
        if not item:
            continue  # 空行不能当成"当前目录"
        try:
            path = os.path.abspath(item)
        except (OSError, ValueError):
            continue
        key = path.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


if not IS_WINDOWS:

    def enable_file_drop(hwnd: int) -> bool:
        return False

    def drop_enabled() -> bool:
        return False

    def suspend_drop() -> None:
        return None

    def resume_drop() -> None:
        return None

    def ensure_attached() -> None:
        return None

    def take_pending_paths() -> List[str]:
        """见下方同名函数的说明。"""
        return []

    def revoke_drop() -> None:
        return None

else:
    # 从 OLE 的回调里会调到这些库里的函数（DragQueryFileW、ReleaseStgMedium…）。
    # 用 PyDLL（**不释放 GIL**）：回调被系统调用时已经持有 GIL，
    # 少一次"释放再获取"的来回就少一分搅动线程状态的风险。
    _user32 = ctypes.PyDLL("user32", use_last_error=True)
    _shell32 = ctypes.PyDLL("shell32", use_last_error=True)
    _kernel32 = ctypes.PyDLL("kernel32", use_last_error=True)
    _ole32 = ctypes.PyDLL("ole32", use_last_error=True)

    # 窗口过程（现在是 OLE）攒下的路径，等主循环来取（见 take_pending_paths）
    _PENDING_LOCK = threading.Lock()
    _PENDING: List[List[str]] = []

    # ------------------------------------------------------------------
    # COM 用到的结构体 / 接口定义
    # ------------------------------------------------------------------

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_ulong),
                    ("Data2", ctypes.c_ushort),
                    ("Data3", ctypes.c_ushort),
                    ("Data4", ctypes.c_ubyte * 8)]

    def _make_guid(text: str) -> "GUID":
        g = GUID()
        parts = text.strip("{}").split("-")
        g.Data1 = int(parts[0], 16)
        g.Data2 = int(parts[1], 16)
        g.Data3 = int(parts[2], 16)
        blob = bytes.fromhex(parts[3]) + bytes.fromhex(parts[4])
        for i in range(8):
            g.Data4[i] = blob[i]
        return g

    _GUID_IUNKNOWN = _make_guid(_IID_IUNKNOWN)
    _GUID_IDROPTARGET = _make_guid(_IID_IDROPTARGET)

    def _same_guid(a: "GUID", b: "GUID") -> bool:
        return (a.Data1 == b.Data1 and a.Data2 == b.Data2
                and a.Data3 == b.Data3 and bytes(a.Data4) == bytes(b.Data4))

    class POINTL(ctypes.Structure):
        """IDropTarget 的 pt 参数：按值传的 8 字节结构。"""
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class FORMATETC(ctypes.Structure):
        _fields_ = [("cfFormat", ctypes.c_ushort),
                    ("ptd", ctypes.c_void_p),
                    ("dwAspect", ctypes.c_ulong),
                    ("lindex", ctypes.c_long),
                    ("tymed", ctypes.c_ulong)]

    class STGMEDIUM(ctypes.Structure):
        # union 里最大的是 8 字节指针，这里用 hGlobal 代表它
        _fields_ = [("tymed", ctypes.c_ulong),
                    ("hGlobal", ctypes.c_void_p),
                    ("pUnkForRelease", ctypes.c_void_p)]

    _HRESULT = ctypes.c_long
    _ULONG = ctypes.c_ulong
    _LPVOID = ctypes.c_void_p

    # IUnknown / IDropTarget 的方法签名（COM 在 Windows 上是 stdcall）
    _PROC_QI = ctypes.WINFUNCTYPE(
        _HRESULT, _LPVOID, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
    _PROC_REF = ctypes.WINFUNCTYPE(_ULONG, _LPVOID)
    _PROC_ENTER = ctypes.WINFUNCTYPE(
        _HRESULT, _LPVOID, _LPVOID, ctypes.c_ulong, POINTL,
        ctypes.POINTER(ctypes.c_ulong))
    _PROC_OVER = ctypes.WINFUNCTYPE(
        _HRESULT, _LPVOID, ctypes.c_ulong, POINTL,
        ctypes.POINTER(ctypes.c_ulong))
    _PROC_LEAVE = ctypes.WINFUNCTYPE(_HRESULT, _LPVOID)
    _PROC_DROP = ctypes.WINFUNCTYPE(
        _HRESULT, _LPVOID, _LPVOID, ctypes.c_ulong, POINTL,
        ctypes.POINTER(ctypes.c_ulong))

    class _DropTargetVtbl(ctypes.Structure):
        _fields_ = [("QueryInterface", ctypes.c_void_p),
                    ("AddRef", ctypes.c_void_p),
                    ("Release", ctypes.c_void_p),
                    ("DragEnter", ctypes.c_void_p),
                    ("DragOver", ctypes.c_void_p),
                    ("DragLeave", ctypes.c_void_p),
                    ("Drop", ctypes.c_void_p)]

    class _DropTarget(ctypes.Structure):
        _fields_ = [("lpVtbl", ctypes.POINTER(_DropTargetVtbl))]

    # IDataObject：只需要 GetData（取数据）和 QueryGetData（问有没有这种格式）
    _PROC_GETDATA = ctypes.WINFUNCTYPE(
        _HRESULT, _LPVOID, ctypes.POINTER(FORMATETC),
        ctypes.POINTER(STGMEDIUM))
    _PROC_QUERYGETDATA = ctypes.WINFUNCTYPE(
        _HRESULT, _LPVOID, ctypes.POINTER(FORMATETC))

    class _DataObjectVtbl(ctypes.Structure):
        _fields_ = [("QueryInterface", ctypes.c_void_p),
                    ("AddRef", ctypes.c_void_p),
                    ("Release", ctypes.c_void_p),
                    ("GetData", _PROC_GETDATA),
                    ("GetDataHere", ctypes.c_void_p),
                    ("QueryGetData", _PROC_QUERYGETDATA),
                    ("GetCanonicalFormatEtc", ctypes.c_void_p),
                    ("SetData", ctypes.c_void_p),
                    ("EnumFormatEtc", ctypes.c_void_p),
                    ("DAdvise", ctypes.c_void_p),
                    ("DUnadvise", ctypes.c_void_p),
                    ("EnumDAdvise", ctypes.c_void_p)]

    def _data_vtbl(pdata) -> "_DataObjectVtbl":
        """从 IDataObject* 取出它的 vtable（第一个成员就是 vtable 指针）。"""
        addr = ctypes.cast(pdata, ctypes.POINTER(ctypes.c_void_p)).contents
        return ctypes.cast(addr, ctypes.POINTER(_DataObjectVtbl)).contents

    # ---- 系统函数声明 -------------------------------------------------
    _shell32.DragQueryFileW.restype = ctypes.c_uint
    _shell32.DragQueryFileW.argtypes = [
        ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]

    _ole32.OleInitialize.restype = _HRESULT
    _ole32.OleInitialize.argtypes = [ctypes.c_void_p]
    _ole32.RegisterDragDrop.restype = _HRESULT
    _ole32.RegisterDragDrop.argtypes = [ctypes.c_void_p,
                                        ctypes.POINTER(_DropTarget)]
    _ole32.RevokeDragDrop.restype = _HRESULT
    _ole32.RevokeDragDrop.argtypes = [ctypes.c_void_p]
    _ole32.ReleaseStgMedium.argtypes = [ctypes.POINTER(STGMEDIUM)]

    _ENUMCB = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                 ctypes.c_void_p)
    _user32.EnumChildWindows.restype = ctypes.c_bool
    _user32.EnumChildWindows.argtypes = [ctypes.c_void_p, _ENUMCB,
                                         ctypes.c_void_p]

    _user32.OpenClipboard.restype = ctypes.c_bool
    _user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    _user32.CloseClipboard.restype = ctypes.c_bool
    _user32.GetClipboardData.restype = ctypes.c_void_p
    _user32.GetClipboardData.argtypes = [ctypes.c_uint]

    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalUnlock.restype = ctypes.c_bool
    _kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    # ------------------------------------------------------------------
    # HDROP / IDataObject 取路径
    # ------------------------------------------------------------------

    def _drag_query(hdrop) -> List[str]:
        """把 HDROP 里的路径全部取出来（只读，不释放）。"""
        out: List[str] = []
        try:
            count = _shell32.DragQueryFileW(hdrop, _DRAG_QUERY_COUNT, None, 0)
            for i in range(int(count)):
                need = _shell32.DragQueryFileW(hdrop, i, None, 0) + 1
                buf = ctypes.create_unicode_buffer(max(need, 1))
                if _shell32.DragQueryFileW(hdrop, i, buf, need):
                    if buf.value:
                        out.append(buf.value)
        except (OSError, ValueError):
            return out
        return out

    def _hdrop_format() -> "FORMATETC":
        fmt = FORMATETC()
        fmt.cfFormat = CF_HDROP
        fmt.ptd = None
        fmt.dwAspect = _DVASPECT_CONTENT
        fmt.lindex = -1
        fmt.tymed = _TYMED_HGLOBAL
        return fmt

    def _data_has_files(pdata) -> bool:
        """这个数据对象里有没有文件路径（没有就不显示"可放下"光标）。"""
        if not pdata:
            return False
        try:
            fmt = _hdrop_format()
            hr = _data_vtbl(pdata).QueryGetData(pdata, ctypes.byref(fmt))
        except Exception:
            return False
        return hr == _S_OK

    def _paths_from_data_object(pdata) -> List[str]:
        """
        从 IDataObject 取 CF_HDROP 里的路径。

        取完必须调 ReleaseStgMedium 还回去 —— 而且**不要**再调 DragFinish：
        对 CF_HDROP 来说两者都是释放同一块全局内存，都调就是重复释放。
        """
        if not pdata:
            return []
        try:
            fmt = _hdrop_format()
            med = STGMEDIUM()
            hr = _data_vtbl(pdata).GetData(pdata, ctypes.byref(fmt),
                                           ctypes.byref(med))
            if hr != _S_OK or not med.hGlobal:
                return []
        except Exception:
            return []
        try:
            return _drag_query(med.hGlobal)
        finally:
            try:
                _ole32.ReleaseStgMedium(ctypes.byref(med))
            except Exception:
                pass

    # ------------------------------------------------------------------
    # IDropTarget 实现
    # ------------------------------------------------------------------

    # 回调对象必须常驻：被 GC 之后 OLE 一调用就是访问已释放内存
    _TARGET: dict = {}
    _STATE_LOCK = threading.Lock()
    _HWNDS: List[int] = []
    _SUSPENDED = False
    _OLE_READY = False

    def _make_drop_target() -> "_DropTarget":
        """造一个 IDropTarget（vtable + 对象），回调全部只做最少的事。"""
        state = {"accept": False}

        def _qi(this, riid, ppv):
            try:
                if riid and (_same_guid(riid.contents, _GUID_IDROPTARGET)
                             or _same_guid(riid.contents, _GUID_IUNKNOWN)):
                    ppv[0] = ctypes.c_void_p(this)
                    return _S_OK
            except Exception:
                return _E_NOINTERFACE
            try:
                ppv[0] = ctypes.c_void_p(0)
            except Exception:
                pass
            return _E_NOINTERFACE

        def _addref(this):
            # 对象常驻模块级变量，引用计数不参与生命周期管理
            return 1

        def _release(this):
            return 1

        def _set_effect(pdw_effect, value: int) -> None:
            try:
                pdw_effect[0] = value
            except Exception:
                pass

        def _drag_enter(this, pdata, keystate, pt, pdw_effect):
            # 只有真的含文件路径才给出"可以放"的光标，拖别的东西一律拒绝
            state["accept"] = _data_has_files(pdata)
            _set_effect(pdw_effect,
                        _DROPEFFECT_COPY if state["accept"] else _DROPEFFECT_NONE)
            return _S_OK

        def _drag_over(this, keystate, pt, pdw_effect):
            # 鼠标一动就会来一次，能省则省：只看一眼标志位就走
            _set_effect(pdw_effect,
                        _DROPEFFECT_COPY if state["accept"] else _DROPEFFECT_NONE)
            return _S_OK

        def _drag_leave(this):
            state["accept"] = False
            return _S_OK

        def _drop(this, pdata, keystate, pt, pdw_effect):
            # 这里只准做三件事：取路径 → 入队 → 报效果。
            # **绝不能碰 Tk**（root.after 也不行）：OLE 调进来时主线程多半
            # 正把 GIL 释放着，一碰就线程状态错乱，Python 3.13 直接终止进程。
            _set_effect(pdw_effect, _DROPEFFECT_COPY)
            paths: List[str] = []
            try:
                paths = _paths_from_data_object(pdata)
            except Exception:
                paths = []
            if paths:
                with _PENDING_LOCK:
                    _PENDING.append(paths)
            return _S_OK

        vtbl = _DropTargetVtbl()
        vtbl.QueryInterface = ctypes.cast(_PROC_QI(_qi), ctypes.c_void_p)
        vtbl.AddRef = ctypes.cast(_PROC_REF(_addref), ctypes.c_void_p)
        vtbl.Release = ctypes.cast(_PROC_REF(_release), ctypes.c_void_p)
        vtbl.DragEnter = ctypes.cast(_PROC_ENTER(_drag_enter), ctypes.c_void_p)
        vtbl.DragOver = ctypes.cast(_PROC_OVER(_drag_over), ctypes.c_void_p)
        vtbl.DragLeave = ctypes.cast(_PROC_LEAVE(_drag_leave), ctypes.c_void_p)
        vtbl.Drop = ctypes.cast(_PROC_DROP(_drop), ctypes.c_void_p)

        obj = _DropTarget()
        obj.lpVtbl = ctypes.pointer(vtbl)
        # vtable 和所有回调都得跟着对象一起活到进程结束
        _TARGET["obj"] = obj
        _TARGET["vtbl"] = vtbl
        _TARGET["cbs"] = [_qi, _addref, _release, _drag_enter,
                          _drag_over, _drag_leave, _drop]
        return obj

    def _child_hwnds(hwnd: int) -> List[int]:
        """
        枚举这个窗口的所有后代 HWND。

        为什么要连子窗口一起登记：Tk 在 Windows 上每个控件（Frame / Canvas /
        Button…）都是**真实的 HWND**，而 OLE 拖放只认"鼠标底下那个窗口自己
        有没有登记 IDropTarget"，不会自动往父窗口找。列表区是个 Canvas，
        鼠标绝大多数时候都在它上面 —— 只登记顶层窗口等于拖不进来。
        """
        found: List[int] = []

        def _cb(h, _lparam):
            found.append(int(h))
            return True

        callback = _ENUMCB(_cb)
        try:
            _user32.EnumChildWindows(ctypes.c_void_p(hwnd), callback, None)
        except Exception:
            pass
        del callback            # EnumChildWindows 是同步的，用完即可释放
        return found

    def drop_enabled() -> bool:
        """
        拖放（把文件夹拖进窗口）是不是开着。**默认开**。

        要关（比如排查启动崩溃想缩小范围）：设环境变量
        VIDSLIM_DISABLE_DROP=1 再启动，此时加文件夹只能走「添加文件夹」按钮。
        """
        return os.environ.get("VIDSLIM_DISABLE_DROP", "").strip() != "1"

    def enable_file_drop(hwnd: int) -> bool:
        """
        让窗口（及其所有子控件）接收拖进来的文件/文件夹。

        拿到路径后怎么用（重要）
        ----------------------
        本函数**不接受回调**。IDropTarget 的方法是 OLE 在拖放进行时调用的，
        那一刻主线程常常正把 GIL 释放着；在里面跑业务逻辑 —— 哪怕只是
        ``root.after`` 一下 —— 都会让线程状态错乱，Python 3.13 直接 fatal
        error 终止进程（异常码 c0000409）。

        所以路径先攒在模块里，由主循环调 take_pending_paths() 取走处理。

        返回 True 表示主窗口登记成功（子控件登记失败不影响，它们只是让
        "拖到列表上"也能命中）。

        可以重复调用 —— 已经登记过的窗口会拿到 DRAGDROP_E_ALREADYREGISTERED，
        那也算是"登记着"，不能当成失败（否则会把登记名单冲掉，让拖放失效）。
        """
        global _OLE_READY, _HWNDS
        if not hwnd or not drop_enabled():
            return False

        if not _OLE_READY:
            try:
                # S_OK / S_FALSE 都算初始化好了（后者表示早就初始化过）
                _OLE_READY = _ole32.OleInitialize(None) in (_S_OK, _S_FALSE)
            except Exception:
                _OLE_READY = False
            if not _OLE_READY:
                return False

        try:
            obj = _TARGET.get("obj")
            if obj is None:
                obj = _make_drop_target()
            key = int(hwnd)

            def _register(h: int) -> bool:
                try:
                    hr = _ole32.RegisterDragDrop(ctypes.c_void_p(h),
                                                 ctypes.byref(obj))
                except Exception:
                    return False
                # 已经登记过的窗口会回 E_ALREADYREGISTERED，那也是"登记着"
                return hr in (_S_OK, _E_ALREADYREGISTERED)

            # 集合而不是列表：重复调用时不能把上次记下的窗口冲掉
            hwnds = set(_HWNDS)
            main_ok = _register(key)
            if main_ok:
                hwnds.add(key)
            for child in _child_hwnds(key):
                if _register(child):
                    hwnds.add(child)
            with _STATE_LOCK:
                _HWNDS = sorted(hwnds)
            return main_ok
        except Exception:
            return False

    def revoke_drop(clear: bool = False) -> None:
        """
        把拖放登记全部撤掉。

        clear=False（默认，给 suspend_drop 用）：只撤登记，名单留着 ——
        resume_drop 还要照着名单装回来，清掉就再也装不回去了。
        clear=True：退出前调用，连名单一起清。
        """
        global _HWNDS
        with _STATE_LOCK:
            hwnds = list(_HWNDS)
            if clear:
                _HWNDS = []
        for h in hwnds:
            try:
                _ole32.RevokeDragDrop(ctypes.c_void_p(h))
            except Exception:
                pass

    def suspend_drop() -> None:
        """
        进模态对话框之前调用，暂时撤掉拖放登记。

        messagebox / filedialog 是**C 层的嵌套消息循环**，那一刻主线程的
        Python 线程状态还挂着。虽然 OLE 回调不像窗口过程那样会被窗口消息
        莫名其妙地撞进来，但这段时间用户也不可能拖东西 —— 撤掉最干净。
        """
        with _STATE_LOCK:
            global _SUSPENDED
            _SUSPENDED = True
        revoke_drop()

    def resume_drop() -> None:
        """模态对话框结束后调用，把拖放登记装回去。"""
        with _STATE_LOCK:
            global _SUSPENDED
            _SUSPENDED = False
            hwnds = list(_HWNDS)
        if not hwnds:
            return
        obj = _TARGET.get("obj")
        if obj is None:
            return
        for h in hwnds:
            try:
                _ole32.RegisterDragDrop(ctypes.c_void_p(h), ctypes.byref(obj))
            except Exception:
                pass

    def ensure_attached() -> None:
        """
        主循环定期调用（保持接口兼容）。

        旧的窗口过程方案需要它"事后补装"—— 因为拖窗口时回调会自己卸载，
        而拖动结束的通知那时已经收不到了。OLE 方案不存在自卸载，
        所以这里什么都不用做；只在被 suspend 之后还没恢复时才补一次。
        """
        with _STATE_LOCK:
            if _SUSPENDED or _HWNDS:
                return
            obj = _TARGET.get("obj")
            hwnd = _HWNDS[0] if _HWNDS else 0
        if obj is None or not hwnd:
            return
        try:
            _ole32.RegisterDragDrop(ctypes.c_void_p(hwnd), ctypes.byref(obj))
        except Exception:
            pass

    def take_pending_paths() -> List[str]:
        """
        取出 OLE 攒下的拖放路径（在 Tk 主循环里调用）。

        拖放不直接回调业务函数，而是先把路径攒在这里。主循环每几百毫秒
        来取一次 —— 用户感知上和"立刻响应"没区别，但处理过程完全跑在
        安全的上下文里，不会碰上 COM 回调那种 GIL 已释放的险境。
        """
        out: List[str] = []
        with _PENDING_LOCK:
            while _PENDING:
                out.extend(_PENDING.pop(0))
        return out

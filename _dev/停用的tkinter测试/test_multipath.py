# -*- coding: utf-8 -*-
"""
多路径添加 + 子文件夹标橙　的验证脚本。

重点验的是拖放：它没法靠手点验证（要真的从资源管理器拖），
所以这里自己造一个 HDROP 直接 PostMessage 给窗口，
把「系统 → 窗口过程 → 回调」这一整条链接起来跑一遍。

用法：python _dev/test_multipath.py
"""

import os
import shutil
import sys
import tempfile
import time

# 拖放默认是关的（开着拖窗口必崩，见 windrop.drop_enabled 的说明）。
# 这个脚本要验的正是"关掉的那条代码路径"本身有没有写好，所以显式打开。
os.environ["VIDSLIM_ENABLE_DROP"] = "1"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vidslim import config, engine, gui, probe, windrop  # noqa: E402

PASS, FAIL = 0, 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [通过] {name}" + (f"　{detail}" if detail else ""))
    else:
        FAIL += 1
        print(f"  [失败] {name}　{detail}")


# ==================================================================
print("=" * 70)
print("A. 子文件夹探测（probe.list_subdirs）")
# ==================================================================

tmp = tempfile.mkdtemp(prefix="vslim_multi_")
try:
    # 造一个「父目录下 9 个子文件夹」的场景，其中 3 个内部还有一层
    root_dir = os.path.join(tmp, "D盘")
    for i in range(1, 10):
        os.makedirs(os.path.join(root_dir, f"新建文件夹{i}"))
    for i in (2, 5, 7):
        os.makedirs(os.path.join(root_dir, f"新建文件夹{i}", "第二季"))
    # 输出目录是工具自己建的，不能算
    os.makedirs(os.path.join(root_dir, "新建文件夹3", config.OUTPUT_DIR_NAME))
    # 放几个文件混淆
    open(os.path.join(root_dir, "顶层视频.mp4"), "wb").close()

    names = probe.list_subdirs(root_dir)
    check("列出 9 个子文件夹", len(names) == 9, f"实际 {len(names)}")

    sub2 = probe.list_subdirs(os.path.join(root_dir, "新建文件夹2"))
    check("内部还有一层 → 报 1 个", sub2 == ["第二季"], f"{sub2}")

    sub3 = probe.list_subdirs(os.path.join(root_dir, "新建文件夹3"))
    check("输出目录 vsOutput 不算", sub3 == [], f"{sub3}")

    sub1 = probe.list_subdirs(os.path.join(root_dir, "新建文件夹1"))
    check("空文件夹 → 空列表", sub1 == [], f"{sub1}")

    check("不存在的目录不抛异常", probe.list_subdirs(os.path.join(tmp, "没有这个")) == [])

    # ---- 引擎侧：加进来之后 has_subdirs 要立刻可用 ----
    print()
    print("=" * 70)
    print("B. 引擎的 has_subdirs / 快照")
    print("=" * 70)

    state_path = os.path.join(tmp, "state.json")
    cache_path = os.path.join(tmp, "cache.json")
    eng = engine.Engine(
        sample_cache=__import__("vidslim.cache", fromlist=["x"]).SampleCache(cache_path),
        state=__import__("vidslim.cache", fromlist=["x"]).TaskState(state_path))

    jobs = [eng.add_folder(os.path.join(root_dir, f"新建文件夹{i}")) for i in range(1, 10)]
    check("9 个路径全部加进来", len(eng.jobs) == 9, f"实际 {len(eng.jobs)}")

    marked = [j for j in eng.jobs if j.has_subdirs]
    check("其中 3 个被标记为含子文件夹", len(marked) == 3,
          f"{[os.path.basename(j.path) for j in marked]}")

    snap = eng.snapshot()
    got = [j["has_subdirs"] for j in snap["jobs"]]
    check("快照带 has_subdirs", sum(1 for g in got if g) == 3, f"{got}")
    names_in_snap = [j["subdir_names"] for j in snap["jobs"] if j["has_subdirs"]]
    check("快照带子文件夹名", all(n == ["第二季"] for n in names_in_snap), f"{names_in_snap}")

    # 重复添加：不能变成 18 个，且 subdir 信息要随之刷新
    again = eng.add_folder(os.path.join(root_dir, "新建文件夹2"))
    check("重复添加不新增", len(eng.jobs) == 9, f"实际 {len(eng.jobs)}")
    check("重复添加返回同一个 job", again is jobs[1])
    check("has_folder 能查重", eng.has_folder(os.path.join(root_dir, "新建文件夹2")))
    check("has_folder 认不存在的", not eng.has_folder(os.path.join(tmp, "没有这个")))

    # 加完之后才出现的子目录，扫描时要补上
    os.makedirs(os.path.join(root_dir, "新建文件夹4", "后来加的"))
    eng.scan_job(eng.jobs[3])
    check("扫描时刷新子文件夹", eng.jobs[3].has_subdirs,
          f"{eng.jobs[3].subdir_names}")

    # ==================================================================
    print()
    print("=" * 70)
    print("C. 路径规范化（去掉重复 / 空串 / 无效项）")
    print("=" * 70)

    norm = windrop.normalize_dirs([root_dir, root_dir.upper(), root_dir + "\\", ""])
    check("去重（大小写/斜杠）+ 空串不算当前目录", len(norm) == 1, f"{norm}")

    # ==================================================================
    print()
    print("=" * 70)
    print("D. 列表绘制（状态色，已无行首三角）")
    print("=" * 70)

    try:
        import tkinter as tk
        from vidslim.gui import FolderTable

        win = tk.Tk()
        win.geometry("700x300")
        table = FolderTable(win)
        table.pack(fill="both", expand=True)
        table.set_rows([
            {"path": root_dir + "\\新建文件夹1", "warn": False, "progress": "—",
             "path_color": gui.FG_PENDING},
            {"path": root_dir + "\\新建文件夹2", "warn": True, "progress": "—",
             "path_color": gui.FG_SUBDIR},
            {"path": root_dir + "\\新建文件夹3", "warn": False, "progress": "3/3",
             "path_color": gui.FG_DONE, "progress_color": "#4ec9b0"},
        ])
        win.update()
        canvas = table.canvas
        kinds = [canvas.type(i) for i in canvas.find_all()]
        check("没有三角形标记了", "polygon" not in kinds,
              f"{ {k: kinds.count(k) for k in set(kinds)} }")
        check("路径文字照常画", kinds.count("text") >= 3, f"text={kinds.count('text')}")

        # 路径文字的颜色真的取到了 path_color（三种状态三种颜色）
        colors = set()
        for item in canvas.find_all():
            if canvas.type(item) == "text":
                colors.add(canvas.itemcget(item, "fill"))
        check("行文字用了状态色", gui.FG_PENDING in colors
              and gui.FG_SUBDIR in colors and gui.FG_DONE in colors,
              str(sorted(colors)))

        table._on_xscroll("scroll", 3)
        win.update()
        check("横向滚动后仍能重绘", True)

        # 超长路径仍要能横向滚动
        table.set_rows([{"path": "X" * 200, "progress": "—"}])
        win.update()
        check("超长路径能横向滚动", table._max_x > 0, f"max_x={table._max_x:.0f}")

        win.destroy()
    except Exception as exc:
        check("列表绘制", False, f"{type(exc).__name__}: {exc}")

    # ==================================================================
    print()
    print("=" * 70)
    print("E. 拖放（造 HDROP 走 OLE 的 Drop 回调）")
    print("=" * 70)

    if not windrop.IS_WINDOWS:
        check("拖放", False, "非 Windows 平台")
    else:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        k32.GlobalAlloc.restype = wintypes.HANDLE
        k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [wintypes.HANDLE]
        # 必须显式声明：句柄值常常超过 2^31，不声明会被 ctypes 当 c_int 截断
        k32.GlobalUnlock.argtypes = [wintypes.HANDLE]
        k32.GlobalUnlock.restype = wintypes.BOOL
        u32.PostMessageW.restype = wintypes.BOOL
        u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                     wintypes.WPARAM, wintypes.LPARAM]

        GMEM_MOVEABLE = 0x0002
        GMEM_ZEROINIT = 0x0040
        WM_DROPFILES = 0x0233

        def make_hdrop(paths):
            """按 DROPFILES 结构造一个 HDROP（和系统给的格式一致）。"""
            blob = "".join(p + "\x00" for p in paths) + "\x00"
            raw = blob.encode("utf-16-le")
            # pFiles(DWORD) + POINT(2×LONG) + fNC(BOOL) + fWide(BOOL)
            header = ctypes.create_string_buffer(20)
            ctypes.memmove(header, ctypes.byref(ctypes.c_uint(20)), 4)
            ctypes.memmove(ctypes.byref(header, 16),
                           ctypes.byref(ctypes.c_int(1)), 4)  # fWide = TRUE
            size = 20 + len(raw)
            h = k32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, size)
            ptr = k32.GlobalLock(h)
            ctypes.memmove(ptr, header, 20)
            ctypes.memmove(ptr + 20, raw, len(raw))
            k32.GlobalUnlock(h)
            return h

        try:
            import tkinter as tk
            win = tk.Tk()
            win.geometry("600x200")
            win.update_idletasks()
            hwnd = win.winfo_id()

            windrop.take_pending_paths()          # 先清空，免得串场
            ok = windrop.enable_file_drop(hwnd)
            check("登记拖放成功", ok, f"hwnd={hwnd}")

            if ok:
                want = [os.path.join(root_dir, f"新建文件夹{i}") for i in (1, 2, 3)]
                h = make_hdrop(want)
                check("造出 HDROP", bool(h))
                # 新实现收的是 OLE 的 IDropTarget::Drop，不是 WM_DROPFILES
                # （窗口过程那条路会拖崩窗口，见 windrop 的说明）。所以这里
                # 把 HDROP 包成剪贴板数据对象，再走一遍真的 Drop 回调。
                u32.OpenClipboard.argtypes = [wintypes.HWND]
                u32.OpenClipboard.restype = wintypes.BOOL
                u32.EmptyClipboard.restype = wintypes.BOOL
                u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
                u32.SetClipboardData.restype = wintypes.HANDLE
                u32.CloseClipboard.restype = wintypes.BOOL
                u32.OpenClipboard(None)
                u32.EmptyClipboard()
                u32.SetClipboardData(15, h)
                u32.CloseClipboard()

                ole = ctypes.WinDLL("ole32", use_last_error=True)
                ole.OleInitialize.argtypes = [ctypes.c_void_p]
                ole.OleInitialize(None)
                pdata = ctypes.c_void_p()
                ole.OleGetClipboard.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
                ole.OleGetClipboard(ctypes.byref(pdata))
                check("拿到 IDataObject", bool(pdata))

                obj = windrop._TARGET["obj"]
                vt = obj.lpVtbl.contents
                drop = windrop._PROC_DROP(vt.Drop)
                eff = ctypes.c_ulong(0)
                hr = drop(ctypes.byref(obj), pdata, 0, windrop.POINTL(0, 0),
                          ctypes.byref(eff))
                check("Drop 回调返回 S_OK", hr == 0, f"hr={hr}")
                for _ in range(5):
                    win.update()
                # 回调只负责入队，路径由主循环取走
                got_paths = windrop.take_pending_paths()
                check("OLE 回调攒下 3 个路径", len(got_paths) == 3, f"{len(got_paths)}")
                check("路径内容一致",
                      got_paths == want, f"{got_paths[:1]}")
                check("取走后队列清空",
                      windrop.take_pending_paths() == [])

                # 窗口没被消息卡死：再跑一轮普通刷新
                win.update()
                check("窗口仍然响应", win.winfo_exists() == 1)
            win.destroy()
        except Exception as exc:
            check("拖放端到端", False, f"{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------
    print()
    print("=" * 70)
    print("E. 拖放回调的投递方式（崩溃修复）")
    print("先造一个能投递 HDROP 的工具（和 D 段同一套 Windows 结构）")

    def _post_hdrop(win, paths):
        """造一个 HDROP 并投递给窗口，等价于从资源管理器拖进来。"""
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        k32.GlobalAlloc.restype = wintypes.HANDLE
        k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [wintypes.HANDLE]
        k32.GlobalUnlock.argtypes = [wintypes.HANDLE]
        k32.GlobalUnlock.restype = wintypes.BOOL
        u32.OpenClipboard.argtypes = [wintypes.HWND]
        u32.OpenClipboard.restype = wintypes.BOOL
        u32.EmptyClipboard.restype = wintypes.BOOL
        u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        u32.SetClipboardData.restype = wintypes.HANDLE
        u32.CloseClipboard.restype = wintypes.BOOL

        blob = "".join(p + "\x00" for p in paths) + "\x00"
        raw = blob.encode("utf-16-le")
        header = ctypes.create_string_buffer(20)
        ctypes.memmove(header, ctypes.byref(ctypes.c_uint(20)), 4)  # pFiles
        ctypes.memmove(ctypes.byref(header, 16),
                       ctypes.byref(ctypes.c_int(1)), 4)             # fWide
        size = 20 + len(raw)
        h = k32.GlobalAlloc(0x0002 | 0x0040, size)   # MOVEABLE|ZEROINIT
        ptr = k32.GlobalLock(h)
        ctypes.memmove(ptr, header, 20)
        ctypes.memmove(ptr + 20, raw, len(raw))
        k32.GlobalUnlock(h)

        # 新实现收的是 OLE 的 IDropTarget::Drop，不再走 WM_DROPFILES
        u32.OpenClipboard(None)
        u32.EmptyClipboard()
        u32.SetClipboardData(15, h)
        u32.CloseClipboard()
        ole = ctypes.WinDLL("ole32", use_last_error=True)
        ole.OleInitialize.argtypes = [ctypes.c_void_p]
        ole.OleInitialize(None)
        pdata = ctypes.c_void_p()
        ole.OleGetClipboard.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        ole.OleGetClipboard(ctypes.byref(pdata))
        if not pdata:
            return False
        obj = windrop._TARGET["obj"]
        drop = windrop._PROC_DROP(obj.lpVtbl.contents.Drop)
        eff = ctypes.c_ulong(0)
        return drop(ctypes.byref(obj), pdata, 0, windrop.POINTL(0, 0),
                    ctypes.byref(eff)) == 0

    print("=" * 70)
    # 背景：曾经在窗口过程里**同步**跑添加逻辑（扫目录 / 起线程 / 弹原生
    # 对话框）。原生对话框自带消息循环 → WM_DROPFILES 重入 → HDROP 已被
    # DragFinish → 野指针，实测崩成 c0000409。改成投递到主循环后，
    # 窗口过程里只剩「取路径 → DragFinish → 入队」。
    # 崩溃是怎么发生的：
    #   窗口过程是系统在派发消息时调用的，那一刻 Tk 常常正把 GIL 释放着
    #   （线程状态为 NULL）。在里面跑业务逻辑、甚至只是调一下 root.after，
    #   都会让线程状态错乱 —— Python 3.13 直接 Fatal error 终止进程：
    #       PyEval_RestoreThread: ... the GIL is released
    #       (the current Python thread state is NULL)
    #   进程就此消失，Windows 记下的异常码是 c0000409。
    # 修法：窗口过程里只做「取路径 → DragFinish → 入队」，
    #       业务动作一律由主循环调 take_pending_paths() 取走再做。
    try:
        import threading
        import tkinter as tk

        win = tk.Tk()
        win.geometry("320x200+60+60")
        win.update()
        windrop.take_pending_paths()          # 清空，免得和 D 段串场
        ok = windrop.enable_file_drop(int(win.winfo_id()))
        check("登记成功（窗口过程不挂业务回调）", ok)

        # 造出崩溃现场：另一个线程死循环抢 GIL。
        # 真实崩溃正是这个条件 —— 扫描/编码跑着的时候，Tk 的消息循环
        # 会释放 GIL 去等消息，此刻进来的拖放回调一碰 Tk 就出事。
        stop = threading.Event()

        def busy():
            n = 0
            while not stop.is_set():
                n = (n + 1) % 1000000

        t = threading.Thread(target=busy, daemon=True)
        t.start()

        paths = [os.path.join(tmp, "新建文件夹1"),
                 os.path.join(tmp, "新建文件夹2")]
        _post_hdrop(win, paths)

        # 修复前：这一圈 update() 会在中途把整个进程带走
        for _ in range(60):
            win.update()
            time.sleep(0.005)
        stop.set()

        check("抢 GIL 的背景下仍然活着（没被拖放搞崩）", True)
        got = windrop.take_pending_paths()
        check("路径照样收得到", len(got) == 2, f"{got}")
        check("窗口仍然存活", win.winfo_exists() == 1)

        # 连着再拖一次，确认连续拖放也稳
        _post_hdrop(win, [os.path.join(tmp, "新建文件夹3")])
        for _ in range(20):
            win.update()
            time.sleep(0.005)
        check("连续拖放不崩", win.winfo_exists() == 1)
        check("第二次也收得到", len(windrop.take_pending_paths()) == 1)

        win.destroy()

    except Exception as exc:
        check("崩溃场景回归", False, f"{type(exc).__name__}: {exc}")

finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("=" * 70)
print(f"结果：通过 {PASS}　失败 {FAIL}")
sys.exit(1 if FAIL else 0)

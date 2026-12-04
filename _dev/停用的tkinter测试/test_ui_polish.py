# -*- coding: utf-8 -*-
"""
界面细节测试：状态色 / 跑马灯 / 自绘滚动条 / 不残留的「已省」/ 计时文案。

这几件事都"看一眼就知道对不对"，但正因为看着简单，改别处时最容易悄悄
改坏 —— 所以拿断言钉住。

必须用 venv313（managed Python 没有 tkinter）。
"""

import inspect
import os
import sys
import time

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import tkinter as tk  # noqa: E402

from vidslim import cache, engine, gui  # noqa: E402

TMP_CACHE = r"./_dev\_ui_cache.json"
TMP_STATE = r"./_dev\_ui_state.json"

FAILED = []


def check(name, ok, detail=""):
    print(f"  [{'通过' if ok else '失败'}] {name}" + (f"　{detail}" if detail else ""))
    if not ok:
        FAILED.append(name)


def make_job(path, status="ready", total=10, processed=0, subdirs=(),
             active=0, encode=8, skip=2):
    return {
        "path": path, "status": status, "error": "", "active": active,
        "files": total, "encode": encode, "skip": skip,
        "duration": 3600.0, "size": 1024 ** 3, "estimated": 400 * 1024 ** 2,
        "processed": processed, "scan_stage": "", "scan_done": 0,
        "scan_total": 0, "scan_current": "", "coarse_count": 0, "sample_count": 0,
        "out_dir": path + r"\vsOutput", "has_subdirs": bool(subdirs),
        "subdir_names": list(subdirs), "has_output": False, "reused": 0,
        "temp_removed": 0, "resume_hint": "",
    }


def snap(jobs, **over):
    s = {
        "running": False, "paused": False, "cancelled": False, "jobs": jobs,
        "totals": {"files": 0, "encode": 0, "skip": 0, "duration": 0,
                   "size": 0, "estimated": 0, "estimated_seconds": 0},
        "done": 0, "failed": 0, "total": 0, "progress": 0.0,
        "elapsed": 0.0, "eta": 0.0, "saved": 0,
        "current_file": "", "current_path": "", "current_progress": 0.0,
        "active_count": 0,
    }
    s.update(over)
    return s


class _Ev:
    """假鼠标事件（只要 x / y）。"""

    def __init__(self, y=0, x=0):
        self.y = y
        self.x = x


def test_colors(app):
    print("A. 列表里的状态色（白 / 灰 / 绿 / 橙）")
    rows = [
        make_job(r"C:\a\未处理"),
        make_job(r"C:\b\已处理", processed=10),
        make_job(r"C:\c\正在跑", processed=4, active=2),
        make_job(r"C:\d\扫描中", status="scanning", processed=0),
        make_job(r"C:\e\有子目录", subdirs=["子目录A"]),
        make_job(r"C:\f\有子目录但已完成", processed=10, subdirs=["子目录B"]),
        make_job(r"C:\g\出错了", status="error", processed=0),
    ]
    app._refresh_list(snap(rows))
    names = ["未处理", "已处理", "正在处理", "扫描中", "有子文件夹",
             "子目录+已完成", "出错"]
    expect = [gui.FG_PENDING, gui.FG_DONE, gui.FG_RUNNING, gui.FG_RUNNING,
              gui.FG_SUBDIR, gui.FG_SUBDIR, gui.FG_ERR]
    for n, row, want in zip(names, app.table.rows, expect):
        got = row["path_color"]
        check(f"{n} → {want}", got == want, f"实际 {got}")

    check("橙色偏红（R>G>B），不是刺眼的鲜红",
          (lambda c: int(c[1:3], 16) > int(c[3:5], 16) > int(c[5:7], 16))(
              gui.FG_SUBDIR), gui.FG_SUBDIR)
    check("橙色比出错的红更暗", gui.FG_SUBDIR != gui.FG_ERR)
    check("已处理比未处理暗", gui.FG_DONE < gui.FG_PENDING)
    check("正在处理是绿色", gui.FG_RUNNING == gui.FG_GOOD)

    check("行首不再预留警告标记", not hasattr(gui.FolderTable, "WARN_W"))
    src = inspect.getsource(gui.FolderTable._draw_row)
    check("行首三角已移除", "polygon" not in src)
    check("路径色来自 path_color", "path_color" in src)


def test_marquee(win):
    print("\nB. 合计行跑马灯")
    mar = gui.MarqueeLabel(win, bg=gui.BG_HEAD, fg=gui.FG)
    mar.pack(fill="both", expand=True)
    win.geometry("320x28")
    win.update()
    win.update_idletasks()

    mar.set_text("短")
    win.update()
    check("短文字放得下 → 不滚动",
          mar._font.measure("短") <= mar.winfo_width() - mar._pad * 2,
          f"可用 {mar.winfo_width()}px")

    long_text = ("合计　9 个路径　670 个文件　可压缩 612　跳过 58　"
                 "总时长 1:23:45:00　当前体积 1.4 TB　预计压后 402.5 GB")
    mar.set_text(long_text)
    win.update()
    check("长文字放不下 → 要滚动",
          mar._font.measure(long_text) > mar.winfo_width() - mar._pad * 2,
          f"文字 {mar._font.measure(long_text)}px")

    mar._hold_until = 0.0
    mar._offset = 0.0
    mar._last_t = time.monotonic()
    time.sleep(0.3)
    mar._advance()
    a = mar._offset
    time.sleep(0.3)
    mar._advance()
    b = mar._offset
    check("偏移在往前推", b > a > 0, f"{a:.1f} → {b:.1f} 像素")

    mar.set_text(long_text + "　+1")
    check("文字变化不把滚动位置弹回开头", mar._offset == b, f"{mar._offset:.1f}")

    mar._offset = mar._font.measure(mar.text) + mar.GAP - 1   # 已经跑到轮末
    mar._last_t = time.monotonic() - 0.5      # 假装过了半秒（帧间隔很小推不动）
    mar._advance()
    check("跑完一轮回到开头", mar._offset == 0.0, f"{mar._offset:.1f}")
    check("回头发后先停一下", mar._hold_until > time.monotonic())
    mar._advance()
    check("停顿期间不动", mar._offset == 0.0)

    mar.set_text("短")
    win.update()
    mar._draw()
    check("换回短文字归零", mar._offset == 0.0)
    mar.destroy()


def test_scrollbar(win):
    print("\nC. 极简滚动条")
    check("粗细 10 像素", gui.SlimScrollbar.THICK == 10)
    check("两头各一个小三角（同宽）",
          gui.SlimScrollbar.ARROW_W == 7 and gui.SlimScrollbar.ARROW_H == 5)
    check("平时深灰、悬停浅灰",
          gui.SlimScrollbar.THUMB == "#434343"
          and gui.SlimScrollbar.HOVER_THUMB == "#9a9a9a")

    bar = gui.SlimScrollbar(win, orient="vertical")
    bar.pack(fill="y", expand=True)
    win.geometry("320x200")
    win.update()
    win.update_idletasks()
    height = bar.winfo_height()
    check("纵向条铺满高度", height > 100, f"{height}px")

    bar.set(0, 1)
    check("全部可见 → 不画滑块（只剩细轨和两端三角）", bar._span()[3] is None)

    bar.set(0.25, 0.5)
    _l, _axis, head, t0, th = bar._span()
    span = height - head * 2
    check("滑块长度≈可见占比", abs(th / span - 0.25) < 0.02, f"{th / span:.3f}")
    check("滑块在轨道范围内",
          head <= t0 <= head + span - th + 1, f"t0={t0:.0f} th={th:.0f}")

    bar.set(0.5, 0.75)
    t0b = bar._span()[3]
    check("区间靠后 → 滑块下沉", t0b > t0, f"{t0:.0f} → {t0b:.0f}")

    bar.set(0.9, 0.9001)
    check("内容极长时滑块不缩成一根线",
          bar._span()[4] == gui.SlimScrollbar.MIN_THUMB,
          f"{bar._span()[4]:.0f}px")

    got = []
    bar._command = lambda *a: got.append(a)
    bar.set(0.0, 0.5)
    win.update_idletasks()
    _l, _axis, head, t0, th = bar._span()

    bar._on_press(_Ev(y=int(t0 + th / 2)))
    check("按住滑块进入拖动", bar._dragging)
    bar._on_motion(_Ev(y=int(t0 + th / 2) + 30))
    check("拖动发出 moveto", got and got[-1][0] == "moveto", str(got[-1]))
    check("moveto 落在 0~1", 0.0 <= got[-1][1] <= 1.0, f"{got[-1][1]:.3f}")
    bar._on_release(_Ev())
    check("松手结束拖动", not bar._dragging)

    got.clear()
    bar._on_press(_Ev(y=int(t0 + th) + 30))          # 滑块下方的空轨道
    check("点轨道 = 翻页", got and got[-1] == ("scroll", 1, "pages"), str(got[-1]))
    got.clear()
    bar._on_press(_Ev(y=2))                           # 顶端三角
    check("点上方三角 = 单步", got and got[-1] == ("scroll", -1, "units"),
          str(got[-1]))
    got.clear()
    bar._on_press(_Ev(y=height - 2))                  # 底端三角
    check("点下方三角 = 单步", got and got[-1] == ("scroll", 1, "units"),
          str(got[-1]))

    bar._on_enter()
    check("鼠标移上去变浅灰", bar._hover is True)
    bar._on_leave()
    check("移开恢复深灰", bar._hover is False)
    bar.destroy()


def test_table_scroll(app):
    print("\nD. 列表真的接上了自绘滚动条")
    check("列表用的是自绘滚动条",
          isinstance(app.table.ybar, gui.SlimScrollbar)
          and isinstance(app.table.xbar, gui.SlimScrollbar))
    check("不再依赖 Canvas 的 yscrollcommand（那个回调从来没触发过）",
          not app.table.canvas.cget("yscrollcommand"))

    many = [make_job(r"C:\m\%02d" % i) for i in range(50)]
    app.table.set_rows([{"path": r["path"], "progress": "0/10"} for r in many])
    app.table.update_idletasks()
    before = app.table.ybar._first
    app.table._on_yscroll("scroll", 1, "pages")
    check("翻页后滚动条位置跟着走", app.table.ybar._first > before,
          f"{before:.3f} → {app.table.ybar._first:.3f}")
    check("翻页走的是一屏而不是一行", app.table._first_row > 1,
          f"first_row={app.table._first_row}")
    app.table._on_yscroll("moveto", 0.0)
    check("拖到最上回到第 0 行", app.table._first_row == 0)


def test_saved_and_timer(app):
    print("\nE. 「已省」只算当前列表")
    eng = engine.Engine(sample_cache=cache.SampleCache(TMP_CACHE + ".e"),
                        state=cache.TaskState(TMP_STATE + ".e"))
    eng.saved_bytes = 3 * 1024 ** 3      # 模拟"上一批跑完留下的累加值"
    check("列表空的时候已省是 0", eng.snapshot()["saved"] == 0,
          str(eng.snapshot()["saved"]))

    job = eng.add_folder(r"./_dev\fixtures")
    task = engine.FileTask(src_path=r"D:\x\a.mp4", folder=job.path,
                           out_dir=job.out_dir)
    job.tasks.append(task)
    task.status = engine.Status.DONE
    task.src_size = 100 * 1024 ** 2
    task.out_size = 40 * 1024 ** 2
    s = eng.snapshot()
    check("有完成的任务 → 已省按任务算", s["saved"] == 60 * 1024 ** 2,
          f"{s['saved'] / 1024 ** 2:.0f} MB")
    check("已省不再来自全局累加器", s["saved"] != eng.saved_bytes)

    task.status = engine.Status.ENCODING
    js = [j for j in eng.snapshot()["jobs"] if j["path"] == job.path][0]
    check("快照带上 active（job.status 里没有 running）", js["active"] == 1,
          str(js["active"]))

    print("\nF. 计时文案")
    base = {"files": 10, "encode": 8, "skip": 2, "duration": 3600,
            "size": 1024 ** 3, "estimated": 400 * 1024 ** 2,
            "estimated_seconds": 5400}

    s = snap([], totals=dict(base))
    app._refresh_list(s)
    app._refresh_progress(s)
    check("空列表不显示已省", "已省" not in app.lbl_progress["text"],
          f"「{app.lbl_progress['text']}」")
    check("空列表不显示预计耗时", app.lbl_eta["text"] == "",
          f"「{app.lbl_eta['text']}」")
    check("空列表合计行是提示语", "尚未添加文件夹" in app.lbl_summary.text)

    s = snap([make_job(r"C:\x")], running=True, elapsed=1512.0, total=10,
             done=4, progress=0.4, saved=600 * 1024 ** 2, totals=dict(base))
    app._refresh_list(s)
    app._refresh_progress(s)
    check("运行中显示已用时间", app.lbl_eta["text"] == "已用 25:12",
          app.lbl_eta["text"])
    check("运行中不再显示剩余时间", "剩余" not in app.lbl_eta["text"])
    check("运行中仍有已省", "已省" in app.lbl_progress["text"],
          app.lbl_progress["text"])

    s = snap([make_job(r"C:\x", processed=10)], total=10, done=10, progress=1.0,
             elapsed=1512.0, saved=600 * 1024 ** 2)
    app._refresh_list(s)
    app._refresh_progress(s)
    check("跑完显示总用时", app.lbl_eta["text"] == "总用时 25:12",
          app.lbl_eta["text"])

    s = snap([make_job(r"C:\x")], totals=dict(base))
    app._refresh_list(s)
    app._refresh_progress(s)
    check("还没开跑显示预计耗时", app.lbl_eta["text"].startswith("预计耗时"),
          app.lbl_eta["text"])

    big = [make_job(r"D:\很长很长的素材目录名\第%02d批" % i, total=670,
                    subdirs=["花絮"] if i < 2 else ()) for i in range(12)]
    for j in big:
        j["reused"] = 200
    s = snap(big, totals={"files": 8040, "encode": 7500, "skip": 540,
                          "duration": 987654, "size": 1500 * 1024 ** 3,
                          "estimated": 402 * 1024 ** 3,
                          "estimated_seconds": 9999})
    app._refresh_list(s)
    app.root.update_idletasks()
    need = app.lbl_summary._font.measure(app.lbl_summary.text)
    avail = app.lbl_summary.winfo_width() - app.lbl_summary._pad * 2
    check("长合计行会进跑马灯", need > avail, f"文字 {need}px / 可用 {avail}px")
    check("右边还有橙色提醒时合计行更挤", app.lbl_nested["text"] != "",
          app.lbl_nested["text"])


def main():
    for p in (TMP_CACHE, TMP_STATE):
        if os.path.exists(p):
            os.remove(p)

    app = gui.VidSlimApp(sample_cache=cache.SampleCache(TMP_CACHE),
                         state=cache.TaskState(TMP_STATE),
                         enable_tray=False, restore=False)
    app.root.update()

    # 组件级测试放在独立的 Toplevel：主窗口被 minsize/maxsize 锁死，改不了尺寸
    win = tk.Toplevel(app.root)
    win.title("组件测试")
    win.configure(bg=gui.BG)

    test_colors(app)
    test_marquee(win)
    test_scrollbar(win)
    win.destroy()
    test_table_scroll(app)
    test_saved_and_timer(app)

    app._quitting = True
    app.root.destroy()

    print()
    if FAILED:
        print(f"✗ {len(FAILED)} 项失败：{FAILED}")
        return 1
    print("✓ 界面细节测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

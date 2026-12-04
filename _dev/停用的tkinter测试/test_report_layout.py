# -*- coding: utf-8 -*-
"""
报告排版 + 滚动条拖动换算的回归测试。

报告现在是"每个文件一张卡片、卡片里一排小格子"：
    · 格子宽度跟着内容走，一行摆不下就整格挪到下一行
    · 最多四类格子：状态 / 处理前 / 处理后（含%） / 短语
    · 失败且原因特别长时，那一行只留原因

这里重点守四件事：
  1. 宽度不超上限（顶出屏幕就废了），文件名和长原因都要折行
  2. 格子的**内容跟行模型一模一样**（算宽错了就会串格或丢格）
  3. 体积格的百分比和颜色分三档（压小绿 / 变大红 / 不变普通色）
  4. 窄窗口下格子换行，但一个都不能丢
再加滚动条：鼠标挪几像素滑块就冲到底（把相对量当绝对量用）。

用法：python _dev/test_report_layout.py
"""

import os
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vidslim import report                       # noqa: E402
from vidslim.engine import FileTask, FolderJob, Status  # noqa: E402

FAILS = []
COUNT = [0]

CELL_TAGS = ("cell", "cell_good", "cell_ok", "cell_skip", "cell_bad",
             "cell_cancelled", "cell_pending")


def check(name, ok, detail=""):
    COUNT[0] += 1
    print(("  [OK]   " if ok else "  [FAIL] ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def dwidth(s):
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


def char_w(ch):
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def mk(filename, status, src=1_754_000_000, out=225_400_000, err="", note="",
       stage="", vmaf=None):
    t = FileTask(src_path=r"G:\Videos\folder-c" + "\\" + filename,
                 folder=r"G:\Videos\folder-c",
                 out_dir=r"G:\Videos\folder-c\vsOutput")
    t.status = status
    t.src_size = src
    t.out_size = out
    t.error = err
    t.note = note
    t.stage = stage
    t.vmaf = vmaf
    return t


def collect_cells(widget):
    """按出现顺序收集界面上所有格子：(位置, tag, 格子文字)。"""
    found = []
    for tag in CELL_TAGS:
        try:
            ranges = widget.tag_ranges(tag)
        except Exception:
            continue
        for i in range(0, len(ranges), 2):
            found.append((widget.index(ranges[i]), tag,
                          widget.get(ranges[i], ranges[i + 1])))
    found.sort(key=lambda item: tuple(int(p) for p in str(item[0]).split(".")))
    return found


def shown_cell_texts(widget):
    return [text.strip() for _idx, _tag, text in collect_cells(widget)]


def main():
    print("\n[A] 表格宽度与折行")
    long_name = "為了沒有兩對巨乳就無法勃起的丈夫帶友人一起的妻子01_1_超长文件名测试" * 2 + ".mp4"
    tasks = [
        mk("正常片.mp4", Status.DONE, vmaf=95.4),
        mk(long_name, Status.DONE),
        mk("压不动.mp4", Status.SKIPPED, src=1_754_000_000, out=1_754_000_000,
           note="源文件已足够紧凑，AV1 无法进一步压缩（仅节省 2.3%，低于 5% 阈值），原文件已保留"),
        mk("已有成品.mp4", Status.SKIPPED, src=2_400_000_000, out=1_400_000_000,
           note="输出目录已有成品，直接复用"),
        mk("校验不过.mp4", Status.FAILED, out=0,
           err="校验不通过：体积（期望 < 211.5 MB，实际 225.4 MB（未变小））"),
        mk("没跑.mp4", Status.PENDING),
        mk("取消的.mp4", Status.CANCELLED),
    ]
    job = FolderJob(path=r"G:\Videos\folder-c")
    job.tasks = tasks
    rows = report.build_rows([job], 3725.0, title="处理报告　测试")
    text = report.render_text(rows)
    print("-" * 95)
    print(text)
    print("-" * 95)

    lines = text.splitlines()
    widest = max(dwidth(ln) for ln in lines)
    over = [ln for ln in lines if dwidth(ln) > report.TXT_WIDTH]
    check(f"没有任何一行超过 {report.TXT_WIDTH} 格", not over,
          f"最长 {widest} 格")
    check("超长文件名折行，没被截断成 …",
          long_name[:18] in text and long_name[-12:] in text)

    print("\n[B] 四个格子：内容跟行模型对得上")
    file_rows = [r for r in rows if isinstance(r, report.FileRow)]
    kinds = sorted({kind for r in file_rows for _t, kind, _c in r.cells})
    check("格子只有四类（状态/处理前/处理后/短语）",
          kinds == sorted(report.CELL_ORDER), str(kinds))
    check("没有内容就不占位（找不到空格子）",
          all(text for r in file_rows for text, _k, _c in r.cells))
    check("每个文件都带状态格",
          all(r.cell(report.C_STATUS) for r in file_rows))
    check("已压缩的行不画短语格（没话要说）",
          all(r.cell(report.C_WHY) == ""
              for r in file_rows if r.flag == "ok"))
    check("跳过/失败的行一定有短语格",
          all(r.cell(report.C_WHY)
              for r in file_rows if r.flag in ("skip", "bad")))

    body = text
    outs = [r.cell(report.C_OUT) for r in file_rows if r.cell(report.C_OUT)]
    check("跳过的文件也显示处理前后体积（保留原文件 → 0%）",
          "1.63 GB（0%）" in body)
    check("体积格里不再出现「省」字（省的多少交给百分比说）",
          all("省" not in t for t in outs), str(outs[:3]))

    print("\n[C] 状态与短语说得清")
    for label in ("已压缩", "跳过", "失败", "未处理", "取消"):
        check(f"出现状态词「{label}」", label in body)
    check("压不动 → 短语是「体积无法再减小，已保留」", "体积无法再减小，已保留" in body)
    check("已有成品 → 短文案", "已有成品，复用" in body)
    check("失败给出了具体原因", "校验不通过" in body)
    check("汇总里失败数与实际一致", "失败 1" in body)

    print("\n[D] 处理后的体积格：百分比 + 三档颜色")
    def out_cell(src, out):
        t = mk("x.mp4", Status.DONE, src=src, out=out)
        return report._out_cell(t)

    got, tone = out_cell(2_000_000_000, 1_000_000_000)
    check("压掉一半 → （50%）+ 绿", got.endswith("（50%）") and tone == report.GOOD, got)
    got, tone = out_cell(1_000_000_000, 1_120_000_000)
    check("变大 → （+12%）+ 红", got.endswith("（+12%）") and tone == report.BAD, got)
    got, tone = out_cell(1_000_000_000, 1_000_000_000)
    check("一点没变 → （0%）+ 普通色", got.endswith("（0%）") and tone == "", got)
    got, tone = out_cell(1_000_000_000, 999_000_000)
    check("只压掉 0.1% → 算没变（不报 0% 的绿）",
          got.endswith("（0%）") and tone == "", got)
    got, tone = out_cell(1_000_000_000, 0)
    check("没有产物 → 破折号、不带颜色", got == "—" and tone == "", got)
    check("画质格已经砍掉（只留四类格子）", "画质" not in body)

    print("\n[E] 失败原因特别长时：不画格子，整行留给它")
    long_err = "编码　ffmpeg 退出码 -1073741819（" + "看起来是显卡编码器忙不过来" * 4 + "）"
    t_fail = mk("长原因.mp4", Status.FAILED, out=0, stage="encode", err=long_err)
    job2 = FolderJob(path=r"G:\Videos\folder-c")
    job2.tasks = [t_fail]
    rows2 = report.build_rows([job2], 10.0)
    text2 = report.render_text(rows2)
    lines2 = text2.splitlines()
    head = next(i for i, ln in enumerate(lines2) if "长原因.mp4" in ln)
    reason_lines = [ln for ln in lines2[head + 1:head + 5] if ln.strip()]
    check("原因占整行、没有状态/体积格",
          reason_lines and "已压缩" not in reason_lines[0]
          and "跳过" not in reason_lines[0] and "GB" not in reason_lines[0],
          reason_lines[0][:40] if reason_lines else "")
    check("长原因仍然完整（没被截成 …）",
          "看起来是显卡编码器忙不过来" in text2 and "…" not in text2)
    check("长原因行也不超过宽度上限",
          all(dwidth(ln) <= report.TXT_WIDTH for ln in reason_lines))

    print("\n[F] txt 列宽计算")
    check("_fit 补齐到固定格数", dwidth(report._fit("已压缩", 10)) == 10)
    check("_fit 超长时截断并加 …",
          dwidth(report._fit("很长很长很长很长很长", 8)) == 8
          and "…" in report._fit("很长很长很长很长很长", 8))
    check("_dwidth 认全角", report._dwidth("中文abc") == 7)
    packed = report._pack(["短", "x" * 200], 40)
    check("超长片段被硬切成多行", len(packed) > 2 and all(dwidth(p) <= 40 for p in packed))
    cols = report.text_columns(rows)
    check("txt 列宽只按内容和基准取大（不受长原因影响）",
          set(cols) == set(report.CELL_ORDER) and cols[report.C_WHY] <= report.TXT_WHY_MAX,
          str({k: cols[k] for k in report.CELL_ORDER}))
    check("txt 总体宽度收得住",
          report.TXT_INDENT + sum(cols.values())
          + report.TXT_GAP * (len(report.CELL_ORDER) - 1) <= report.TXT_WIDTH,
          f"{sum(cols.values())} 格")

    print("\n[G] 滚动条拖动换算：鼠标位移 → 滚动比例")
    room = 450.0        # 滑块可走的行程（像素）
    frac = 0.1          # 可见比例（内容 100 行、看见 10 行）

    def new_drag(offsets):
        """现在的算法：按下瞬间的几何定死，位移 → 绝对比例，线性且夹在两端。"""
        first = 0.0
        for pos in offsets:
            p = min(room, max(0.0, pos))        # 和实现里一样先夹住位移
            first = (p / room) * (1.0 - frac)
        return min(1.0, max(0.0, first))

    def old_drag(offsets):
        """
        旧算法：每次都把「相对量」叠到当前的 first 上。
        而 first 又被回喂刷新，于是同一次位移被反复累加 —— 越拖越快。
        """
        first = 0.0
        for pos in offsets:
            first = first + (pos / room) * (1.0 - frac)
        return min(1.0, first)

    offsets = [5.0 * i for i in range(1, 21)]       # 鼠标慢慢挪 100 像素、20 次事件
    new_val = new_drag(offsets)
    old_val = old_drag(offsets)
    check("新算法：挪 100px 只滚到该到的位置", abs(new_val - 0.2) < 1e-9,
          f"moveto={new_val:.3f}（100/450×(1-0.1)=0.20）")
    check("旧算法：同样的位移直接冲到底（用户看到的现象）",
          old_val >= 0.999, f"moveto={old_val:.3f} → 截断成 1.0")

    check("起手（没动鼠标）不动位置", abs(new_drag([0.0])) < 1e-9)
    check("移到行程一半 → 滚到一半", abs(new_drag([225.0]) - 0.45) < 1e-9)
    check("走到行程尽头 → 到最后（0.9，不是 1.0）", abs(new_drag([room]) - 0.9) < 1e-9)
    check("超出行程被夹住，不会越界", new_drag([room * 3]) == 0.9)

    print("\n[H] 界面真的画出了格子（跑一遍界面代码）")
    import tkinter as tk
    from vidslim import gui

    job3 = FolderJob(path=r"G:\Videos\folder-c")
    job3.tasks = [
        mk("成功片.mp4", Status.DONE, vmaf=95.4),
        mk("跳过片.mp4", Status.SKIPPED, src=2_400_000_000, out=1_400_000_000,
           note="输出目录已有成品，直接复用"),
        mk("写入错.mp4", Status.FAILED, out=0, stage="write",
           err="写入输出失败：磁盘已满"),
    ]
    rows3 = report.build_rows([job3], 30.0)

    def render(width):
        """真的排一次版，返回 (内容, 格子列表, Text)。"""
        root = tk.Tk()
        root.geometry(f"{width}x620+4000+3000")     # 摆到屏幕外，但已映射
        widget = tk.Text(root, wrap="char", font=(gui.MONO_FAMILY, gui.MONO_SIZE),
                         padx=10, pady=8)
        widget.pack(fill="both", expand=True)
        root.update()
        gui.VidSlimApp._fill_report(None, widget, rows3)
        root.update()
        out = (widget.get("1.0", "end"), collect_cells(widget), root, widget)
        return out

    try:
        content, cells, root, widget = render(780)
        ok, err = True, ""
    except Exception as exc:
        ok, err, content, cells = False, f"{type(exc).__name__}: {exc}", "", None
        root = widget = None
    check("画格子的过程不报错", ok, err)

    if ok:
        names = set(widget.tag_names())
        check("格子底色和名字的 tag 都建好了",
              {"cell", "cell_good", "cell_ok", "cell_bad", "cell_skip",
               "gap", "name"} <= names,
              str(sorted(n for n in names if n.startswith("cell") or n == "name")))
        expect = [t for t, _k, _c in
                  (c for r in rows3 if isinstance(r, report.FileRow) for c in r.cells)
                  if t]
        check("上屏的格子内容和行模型一模一样（不多不少不串格）",
              shown_cell_texts(widget) == expect,
              f"上屏 {shown_cell_texts(widget)} vs 模型 {expect}")
        check("格子行不再靠制表位撑宽度", "\t" not in content)
        check("没有内容被截断成 …", "…" not in content)

        first = next((tag for _i, tag, text in cells if text.strip() == "跳过"), None)
        check("「跳过」状态格用的是跳过色（不是普通格子）", first == "cell_skip", str(first))
        good = next((tag for _i, tag, text in cells
                     if text.strip().endswith("（42%）")), None)
        check("压小的体积格是绿字格", good == "cell_good", str(good))
        bad = next((tag for _i, tag, text in cells if "磁盘已满" in text), None)
        check("失败短语格是红字格", bad == "cell_bad", str(bad))
        check("绿字格的前景色就是青绿（FG_GOOD）",
              str(widget.tag_cget("cell_good", "foreground")).lower() == "#4ec9b0",
              str(widget.tag_cget("cell_good", "foreground")))
        check("红字格的前景色就是红（FG_ERR）",
              str(widget.tag_cget("cell_bad", "foreground")).lower() == "#f48771",
              str(widget.tag_cget("cell_bad", "foreground")))
        root.destroy()

    print("\n[I] 窗口拖窄：格子整格换行，一个都不能丢")
    try:
        content_n, cells_n, root_n, widget_n = render(380)
        ok_n, err_n = True, ""
    except Exception as exc:
        ok_n, err_n, content_n, cells_n = False, f"{type(exc).__name__}: {exc}", "", None
        root_n = widget_n = None
    check("窄窗口下排版不报错", ok_n, err_n)
    if ok_n:
        expect = [t for t, _k, _c in
                  (c for r in rows3 if isinstance(r, report.FileRow) for c in r.cells)
                  if t]
        check("窄窗口下格子一个都没丢（顺序也不变）",
              shown_cell_texts(widget_n) == expect,
              f"{shown_cell_texts(widget_n)}")
        line_of = {}
        for idx, _tag, text in cells_n:
            line_of.setdefault(text.strip(), str(idx).split(".")[0])
        check("四个格子挤不下时，后面的整格挪到了下一行",
              line_of.get("跳过") != line_of.get("已有成品，复用"),
              f"「跳过」在 {line_of.get('跳过')} 行，"
              f"「已有成品，复用」在 {line_of.get('已有成品，复用')} 行")
        check("挪行后的格子仍不超过窗口宽度（没有横向溢出）",
              not widget_n.xview() or widget_n.xview()[1] >= 1.0,
              str(widget_n.xview()))
        root_n.destroy()

    print("\n[J] 长失败原因：界面上也整行留给它")
    job4 = FolderJob(path=r"G:\Videos\folder-c")
    job4.tasks = [mk("超长原因.mp4", Status.FAILED, out=0, stage="encode",
                     err="编码　ffmpeg 退出码 -1073741819（" + "显卡编码器忙不过来" * 8 + "）")]
    rows4 = report.build_rows([job4], 5.0)
    root4 = tk.Tk()
    root4.geometry("780x400+4000+3000")
    w4 = tk.Text(root4, wrap="char", font=(gui.MONO_FAMILY, gui.MONO_SIZE),
                 padx=10, pady=8)
    w4.pack(fill="both", expand=True)
    root4.update()
    gui.VidSlimApp._fill_report(None, w4, rows4)
    root4.update()
    shown = shown_cell_texts(w4)
    check("超长原因那行不画任何格子", shown == [], str(shown))
    check("原因文字完整在界面上（靠折行，不截断）",
          "显卡编码器忙不过来" * 8 in w4.get("1.0", "end").replace("\n", ""))
    root4.destroy()

    print("\n" + "=" * 60)
    print(f"共 {COUNT[0]} 项，失败 {len(FAILS)} 项")
    for name in FAILS:
        print("  ✗ " + name)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())

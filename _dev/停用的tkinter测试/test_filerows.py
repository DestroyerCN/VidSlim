# -*- coding: utf-8 -*-
"""
文件子行（可折叠）回归。2026-11-28 用户定的交互。

重点是**命中与滚动**：行高不再相等后，`idx * ROW_H` 那套算法会整体错位，
表现是"点这一行却选中上面那行"—— 不报错、极难发现，必须钉住。

用法：python _dev/test_filerows.py
"""

import os
import sys
import tempfile
import shutil

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import tkinter as tk

from vidslim import gui, i18n

PASS = 0
FAIL = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f"　{detail}" if detail else ""))


def mk_row(path: str, nfiles: int) -> dict:
    return {
        "path": path, "encode": "3", "skip": "0", "duration": "1:00",
        "size": "100 MB", "progress": "0/3", "progress_color": "#9d9d9d",
        "path_color": "#e6e6e6",
        "files": [{"name": f"f{i}.mp4", "size": "10 MB", "state": "未处理",
                   "state_color": "#e6e6e6", "name_color": "#e6e6e6"}
                  for i in range(nfiles)],
    }


root = tk.Tk()
root.geometry("780x512+0+0")
table = gui.FolderTable(root)
table.pack(fill="both", expand=True)
root.update()

try:
    # ------------------------------------------------------------------
    print("\n[A] 默认收起")
    # ------------------------------------------------------------------
    check("初始没有展开项", len(table._expanded) == 0)

    table.set_rows([mk_row(r"G:\a", 4), mk_row(r"G:\b", 2)])
    root.update()
    check("收起时总高 = 2 行", table._total_height() == 2 * table.ROW_H,
          str(table._total_height()))
    check("收起时偏移为等差", table._row_offsets() == [0, table.ROW_H],
          str(table._row_offsets()))

    # ------------------------------------------------------------------
    print("\n[B] 展开后的行高与偏移")
    # ------------------------------------------------------------------
    table._toggle_expand(r"G:\a")
    root.update()
    expect = table.ROW_H + 4 * table.SUB_H + table.ROW_H
    check("展开后总高算对", table._total_height() == expect,
          f"{table._total_height()} vs {expect}")
    check("第二行的偏移跟着下移",
          table._row_offsets()[1] == table.ROW_H + 4 * table.SUB_H,
          str(table._row_offsets()))
    check("展开状态记在集合里", r"G:\a" in table._expanded)

    # ------------------------------------------------------------------
    print("\n[C] 点击命中（最关键）")
    # ------------------------------------------------------------------
    H = table.HEADER_H
    check("点路径行本体 → 第 0 行",
          table._row_index_at(H + table.ROW_H // 2) == 0)
    check("点第 1 个子行 → 仍归第 0 行",
          table._row_index_at(H + table.ROW_H + table.SUB_H // 2) == 0)
    check("点最后一个子行 → 仍归第 0 行",
          table._row_index_at(H + table.ROW_H + 3 * table.SUB_H + 5) == 0)
    check("点第二行（展开撑下来之后）→ 第 1 行",
          table._row_index_at(H + table.ROW_H + 4 * table.SUB_H + 5) == 1,
          str(table._row_index_at(H + table.ROW_H + 4 * table.SUB_H + 5)))
    check("点表头不算任何行", table._row_index_at(H - 2) is None)

    # 用旧的定高通式必然算错 —— 这里明确把它标出来
    old_way = (H + table.ROW_H + 4 * table.SUB_H + 5 - H) // table.ROW_H
    check("旧算法(idx*ROW_H)确认会算错（证明必须走偏移表）",
          old_way != 1, f"旧算法得 {old_way}")

    # ------------------------------------------------------------------
    print("\n[D] 收起后恢复")
    # ------------------------------------------------------------------
    table._toggle_expand(r"G:\a")
    root.update()
    check("收起后总高回到 2 行", table._total_height() == 2 * table.ROW_H)
    check("收起后第二行回到原位置",
          table._row_index_at(H + table.ROW_H + 5) == 1)

    # ------------------------------------------------------------------
    print("\n[E] 全部展开 / 全部收起")
    # ------------------------------------------------------------------
    table.expand_all(True)
    root.update()
    check("全部展开：两条都进集合",
          table._expanded == {r"G:\a", r"G:\b"}, str(table._expanded))
    table.expand_all(False)
    root.update()
    check("全部收起：集合清空", not table._expanded)

    # 没有文件的路径不该被"全部展开"加进去
    table.set_rows([mk_row(r"G:\c", 0), mk_row(r"G:\d", 2)])
    table.expand_all(True)
    check("空文件列表的路径不参与展开",
          table._expanded == {r"G:\d"}, str(table._expanded))

    # ------------------------------------------------------------------
    print("\n[F] 滚动范围随展开变化")
    # ------------------------------------------------------------------
    # 造足够多的行，让内容超出视口
    many = [mk_row(rf"G:\p{i}", 3) for i in range(40)]
    table.set_rows(many)
    table.expand_all(False)
    root.update()
    max_collapsed = table._max_first()
    table.expand_all(True)
    root.update()
    max_expanded = table._max_first()
    check("展开后最大首行变大（内容更高，能滚到更靠后的行号）",
          max_expanded >= max_collapsed,
          f"收起 {max_collapsed} / 展开 {max_expanded}")
    check("最大首行不越界", max_expanded <= len(many) - 1)
    check("最大首行非负", max_expanded >= 0)

    # 滚到底不能越界（现在是像素滚动，_first_row 是派生值）
    table._scroll_y = 999999
    table._clamp()
    check("滚动位置被夹在范围内",
          abs(table._scroll_y - table._max_scroll()) < 0.5,
          f"{table._scroll_y} vs {table._max_scroll()}")

    # ------------------------------------------------------------------
    print("\n[F2] 收起时也要能看出「这行可以展开」")
    # ------------------------------------------------------------------
    # 真实数据里，收起状态下 files 是空的（明细不构造），
    # 只有 file_count 有值。表格必须靠 file_count 画三角，
    # 否则用户面对一排没有三角的行，根本不知道能点开。
    collapsed_rows = [
        {"path": r"G:/有文件", "file_count": 5, "files": [],
         "encode": "5", "skip": "0", "duration": "1:00", "size": "1 GB",
         "progress": "0/5"},
        {"path": r"G:/没文件", "file_count": 0, "files": [],
         "encode": "—", "skip": "—", "duration": "0:00", "size": "—",
         "progress": "—"},
    ]
    table.set_rows(collapsed_rows)
    table.expand_all(False)
    root.update()
    check("收起时总高只有路径行（明细不占高）",
          table._total_height() == 2 * table.ROW_H, str(table._total_height()))
    # expand_all 应当只选中真有文件的那条
    table.expand_all(True)
    check("全部展开只收有文件的路径",
          table._expanded == {"G:/有文件"}, str(table._expanded))

    # 展开后明细为空（因为 files 给的是空列表），高度不该虚增
    check("file_count>0 但 files 为空时不高估高度",
          table._total_height() == 2 * table.ROW_H, str(table._total_height()))

    # ------------------------------------------------------------------
    print("\n[F3] 滚动到底（2026-11-28 用户报：滚不到最下面）")
    # ------------------------------------------------------------------
    many2 = [mk_row(rf"G://q{i}", 5) for i in range(10)]
    table.set_rows(many2)
    table.expand_all(True)
    root.update()
    avail = table.canvas.winfo_height() - table.HEADER_H
    last = len(many2) - 1
    # 滚到底时，从 first_row 画下去必须能看到最后一行：
    # 剩余高度不足一屏，说明最后一行落在视口内
    max_first = table._max_first()
    offs = table._row_offsets()
    remaining = table._total_height() - offs[max_first]
    check("滚到底时最后一行可见（剩余高度 < 视口）",
          remaining < avail, f"剩余 {remaining} / 视口 {avail}")
    check("滚到底能到最后一个路径行附近",
          max_first >= last - 1, f"max_first={max_first}, last={last}")

    # 连续滚轮必须真的能滚到底
    table._scroll_y = 0.0
    table._apply_scroll()
    for _ in range(200):
        table._on_yscroll("scroll", 1)
    check("连续下滚后停在 max_scroll",
          abs(table._scroll_y - table._max_scroll()) < 0.5,
          f"{table._scroll_y} vs {table._max_scroll()}")
    remain2 = table._total_height() - table._scroll_y
    check("滚到底后最后一行在视口内", remain2 <= avail + 0.5,
          f"剩余 {remain2} / 视口 {avail}")
    # 像素滚动的关键：一次滚轮要走 3 行的高度，不能只跳 1 行
    table._scroll_y = 0.0
    table._apply_scroll()
    table._on_yscroll("scroll", 1)
    check("滚轮一格按像素连续滚（> 1 行高）",
          table._scroll_y > table.ROW_H, f"{table._scroll_y}")

    # ------------------------------------------------------------------
    print("\n[F4] 滚动后的点击命中（2026-11-28 用户报：滚动后点三角失灵）")
    # ------------------------------------------------------------------
    # 绘制用「相对首行的位移」，命中必须用同一个口径。
    # 两套坐标混用时会整体差一个 offsets[first_row]：
    # 表现为点上方没反应、点下方空白反而触发。
    table._scroll_y = 0.0
    table.expand_all(True)
    root.update()
    for _ in range(3):
        table._on_yscroll("scroll", 1)
    first = table._first_row
    check("确实滚动过了（不是从 0 开始）",
          table._scroll_y > 0, f"scroll_y={table._scroll_y}")

    H = table.HEADER_H
    o = table._row_offsets()

    def top_of(idx: int) -> int:
        # 画布上的 y = 表头 + 内容偏移 - 滚动量
        return int(H + o[idx] - table._scroll_y)

    # 像素滚动下，第一可见行的路径行可能已整段滚出视口。
    # 找一个**路径行完整落在视口内**的行来测（这样点三角才有意义）。
    target = None
    for cand in range(first, len(many2)):
        t_top = top_of(cand)
        if t_top >= H and t_top + table.ROW_H < H + avail:
            target = cand
            break
    check("能找到路径行完整可见的行", target is not None)
    if target is None:
        target = first
    row_top = top_of(target)
    probe = row_top + 2
    hit_top = table._row_index_at(probe)
    check("滚动后点该行 → 命中该行（不是第 0 行）",
          hit_top == target, f"命中 {hit_top}, 应为 {target}")
    check("滚动后点该行的子行 → 仍归该行",
          table._row_index_at(row_top + table.ROW_H + 5) == target)

    # 点三角：只有落在路径行本体上才算（子行区域不算）
    table._expanded.add(many2[target]["path"])
    table._redraw()
    before = len(table._expanded)
    E = type("E", (), {"x": 0, "y": 0})
    ev = E()
    ev.x, ev.y = table.CHECK_W + 5, probe
    table._on_click(ev)
    check("滚动后点三角能折叠", len(table._expanded) == before - 1,
          f"{len(table._expanded)} vs {before - 1}")

    # 展开回来，点同一列的子行区域不应触发折叠
    table._expanded.add(many2[target]["path"])
    table._redraw()
    before2 = len(table._expanded)
    ev2 = E()
    ev2.x, ev2.y = table.CHECK_W + 5, row_top + table.ROW_H + 5
    table._on_click(ev2)
    check("点三角下方的子行区域不折叠", len(table._expanded) == before2,
          f"{len(table._expanded)} vs {before2}")

    # 点路径文字区域只选中，不折叠
    before3 = len(table._expanded)
    ev3 = E()
    ev3.x, ev3.y = table.CHECK_W + 60, probe
    table._on_click(ev3)
    check("点路径文字不折叠", len(table._expanded) == before3)

    # ------------------------------------------------------------------
    print("\n[F5] 底部不留空隙（2026-11-28 用户报：底部随滚动跳动）")
    # ------------------------------------------------------------------
    # 成因：子行原来「整行出视口就不画」，路径行却能被裁成半截，
    # 两种裁剪方式不一致 → 底部随滚动一跳一跳。
    # 现在统一为"画完再擦"，所以任何滚动位置上，视口底部都该被内容填满
    # （除非真的滚到了内容末尾）。
    big = [mk_row(rf"G://r{i}", 5) for i in range(10)]
    table.set_rows(big)
    table.expand_all(True)
    root.update()
    avail = table.canvas.winfo_height() - table.HEADER_H
    gaps = []
    for sy in range(0, 200, 7):
        table._scroll_y = float(sy)
        table._apply_scroll()
        offs = table._row_offsets()
        last = 0
        for idx in range(len(big)):
            top = offs[idx] - table._scroll_y
            if top < avail:
                last = max(last, top + table._row_height(big[idx]))
        gaps.append(round(avail - min(last, avail), 1))
    check("各滚动位置底部空隙恒为 0（不跳动）",
          all(g <= 0.5 for g in gaps), f"最大空隙 {max(gaps)}")
    check("空隙序列确实有多个采样点", len(gaps) > 20, str(len(gaps)))

    # ------------------------------------------------------------------
    print("\n[G] 文案与绘制")
    # ------------------------------------------------------------------
    for key in ("file.state.pending", "file.state.done",
                "file.state.skipped", "file.state.failed",
                "file.state.cancelled"):
        vals = [i18n.t(key, lang=lg) for lg in i18n.LANGUAGES]
        check(f"{key} 三语齐全",
              all(not v.startswith("file.") for v in vals), str(vals))

    # 展开状态在 set_rows（每 500ms 全量重建）之后必须保留
    table.expand_all(False)
    table._expanded.add(r"G:\p3")
    table.set_rows(many)
    check("重建列表后展开状态不丢", r"G:\p3" in table._expanded)

    # 路径被删掉后，陈旧展开记录不会撑高任何行。
    # `many` 里每条路径有 3 个文件，所以 `G:\p3` 展开后是 3 个子行。
    table._expanded = {r"G:\p3", r"G:\已经删掉的路径"}
    table.set_rows(many)
    expect_h = 40 * table.ROW_H + 3 * table.SUB_H
    check("陈旧的展开记录不撑高行（只算真实存在的路径）",
          table._total_height() == expect_h,
          f"{table._total_height()} vs {expect_h}")

finally:
    root.destroy()

print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)

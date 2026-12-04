# -*- coding: utf-8 -*-
"""
配置界面验收：工具栏 5 个按钮的几何 + 配置窗口截图。

检查项：
  · 工具栏按钮不重叠、不越界（加了「配置」之后最容易出的问题就是挤掉右边）
  · 配置窗口能正常显示、控件不越界、文字不被裁

必须用 venv313（managed Python 没有 tkinter）。
"""

import os
import sys
import time
import tkinter as tk

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, gui, gui_rules, presets  # noqa: E402

SHOT_DIR = r"./_dev\_shots"
os.makedirs(SHOT_DIR, exist_ok=True)
TMP = r"./_dev\_shot_rules_tmp"


def grab(widget, name, pad=0):
    from PIL import ImageGrab
    widget.update()
    x, y = widget.winfo_rootx() - pad, widget.winfo_rooty() - pad
    w, h = widget.winfo_width() + pad * 2, widget.winfo_height() + pad * 2
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    path = os.path.join(SHOT_DIR, name)
    img.save(path)
    print(f"  截图 {path}  {img.size}")
    return img


def main():
    for suffix in ("_c.json", "_s.json", "_r.json"):
        p = TMP + suffix
        if os.path.exists(p):
            os.remove(p)

    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(TMP + "_c.json"),
        state=cache.TaskState(TMP + "_s.json"),
        rule_store=presets.RuleStore(TMP + "_r.json"),
        enable_tray=False, restore=False)
    app.root.update()

    # ---------- 工具栏几何 ----------
    bar_w = app.btn_config.master.winfo_width()
    buttons = [
        ("配置", app.btn_config), ("添加路径", app.btn_add),
        ("刷新", app.btn_refresh), ("全部暂停", app.btn_pause),
        ("全部开始", app.btn_start),
    ]
    print(f"\n工具栏宽 {bar_w}")
    right_edge = 0
    overlap = False
    # 右侧按钮是反向 pack 的，按 x 排序后再判重叠，否则会误报
    for name, btn in sorted(buttons, key=lambda item: item[1].winfo_x()):
        x, w = btn.winfo_x(), btn.winfo_width()
        print(f"  {name:<8} x={x:>4}  宽={w:>3}  右边缘={x + w}")
        if x < right_edge - 1:
            overlap = True
        right_edge = max(right_edge, x + w)
    print(f"  最右边缘 {right_edge} / 可用 {bar_w}")

    ok_width = right_edge <= bar_w
    ok_overlap = not overlap
    print(f"  {'[OK]' if ok_width else '[失败]'} 不越界")
    print(f"  {'[OK]' if ok_overlap else '[失败]'} 不重叠")

    grab(app.root, "ui_toolbar_new.png")

    # ---------- 配置窗口 ----------
    win = gui_rules.ConfigWindow(app.root, app.engine)
    win.win.update()
    time.sleep(0.2)
    win.win.update()

    win_w = win.win.winfo_width()
    win_h = win.win.winfo_height()
    print(f"\n配置窗口 {win_w}x{win_h}")

    # 控件是否越界：取所有子控件的右下角
    worst_x = 0
    worst_y = 0
    for child in win.win.winfo_children():
        worst_x = max(worst_x, child.winfo_x() + child.winfo_width())
        worst_y = max(worst_y, child.winfo_y() + child.winfo_height())
    print(f"  内容最右 {worst_x} / 窗口宽 {win_w}")
    print(f"  内容最下 {worst_y} / 窗口高 {win_h}")
    print(f"  {'[OK]' if worst_x <= win_w else '[失败]'} 横向不越界")
    print(f"  {'[OK]' if worst_y <= win_h else '[失败]'} 纵向不越界")

    grab(win.win, "ui_config_window.png")

    # ---- 悬停说明：找到第一个 ⓘ，直接把说明框弹出来截一张 ----
    marks = []

    def walk(widget):
        for child in widget.winfo_children():
            if getattr(child, "tip_text", None):
                marks.append(child)
            walk(child)

    walk(win.win)
    print(f"\n  找到 {len(marks)} 个说明图标")
    if marks:
        target = marks[2]          # 第三个：最大清晰度（说明较长，能看出换行）
        print(f"  弹出「{target.tip_text[:18]}…」")
        win._tip._show(target, target.tip_text)
        win.win.update()
        time.sleep(0.2)
        from PIL import ImageGrab
        tw = win._tip._win
        tw.update()
        x, y = tw.winfo_rootx(), tw.winfo_rooty()
        w, h = tw.winfo_width(), tw.winfo_height()
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        img.save(os.path.join(SHOT_DIR, "ui_config_tooltip.png"))
        print(f"  截图 tooltip {img.size}")
        # 连窗口带说明框一起截，看相对位置
        wx, wy = win.win.winfo_rootx(), win.win.winfo_rooty()
        ww, wh = win.win.winfo_width(), win.win.winfo_height()
        both = ImageGrab.grab(bbox=(wx, wy, max(wx + ww, x + w), max(wy + wh, y + h)))
        both.save(os.path.join(SHOT_DIR, "ui_config_tooltip_ctx.png"))
        print(f"  截图 带上下文 {both.size}")
        def shown() -> bool:
            return bool(win._tip._win and win._tip._win.winfo_viewable())

        print(f"  {'[OK]' if shown() else '[失败]'} 悬停后说明框可见")
        win._tip.hide()
        win.win.update()
        time.sleep(0.15)
        print(f"  {'[OK]' if not shown() else '[失败]'} 移开后说明框消失")

    # ---- 下拉菜单：选项顺序 + 不再带"●"前缀 ----
    # 菜单截图在这里做不了：配置窗口是 grab_set 的模态窗口，
    # Menu.post 会被 grab 挡住；而 tk_popup 走原生菜单循环，
    # 期间 after 不执行，连 unpost 都调不到（会卡死）。
    # 对齐问题本身是"前缀宽度不一致"造成的，去掉前缀后起点天然一致，
    # 所以这里只断言数据顺序与文字。
    labels = [item[0] for item in win.audio_choice._items]
    print(f"\n  音频选项：{labels}")
    print(f"  {'[OK]' if labels[0] == '保持源轨道' else '[失败]'} 保持源轨道排第一")
    print(f"  {'[OK]' if labels[1:4] == ['256 kbps', '192 kbps（推荐）', '128 kbps'] else '[失败]'} "
          f"其余按码率从高到低")
    print(f"  {'[OK]' if not any('●' in x for x in labels) else '[失败]'} 没有圆点前缀")

    sk = [item[0] for item in win.skip_choice._items]
    sv = [item[0] for item in win.saving_choice._items]
    print(f"  预计节省：{sk}")
    print(f"  实际节省：{sv}")
    print(f"  {'[OK]' if sk[0] == '不设置' and sv[0] == '不设置' else '[失败]'} "
          f"两个下限的第一项都是「不设置」")

    # ---- 确认框位置：应该居中于配置窗口 ----
    # 用 _confirm 直接测（不掺恢复默认的业务逻辑）。
    # after 必须给足时间：_dialog 内部有一次 update() 用于二次摆位，
    # 那个 update 会把还没初始化完的对话框交给回调，300ms 太早。
    def grab_dialog():
        from PIL import ImageGrab as _IG
        tops = [w for w in win.win.winfo_children()
                if isinstance(w, tk.Toplevel) and w.title() == "恢复默认参数"]
        if not tops:
            print("  [失败] 没找到对话框")
            return
        d = tops[0]
        wx, wy = win.win.winfo_rootx(), win.win.winfo_rooty()
        ww, wh = win.win.winfo_width(), win.win.winfo_height()
        dx, dy = d.winfo_rootx(), d.winfo_rooty()
        dw, dh = d.winfo_width(), d.winfo_height()
        off_x = (dx + dw // 2) - (wx + ww // 2)
        off_y = (dy + dh // 2) - (wy + wh // 2)
        print(f"\n  配置窗 {wx},{wy} {ww}x{wh}　对话框 {dx},{dy} {dw}x{dh}")
        print(f"  geometry={d.geometry()}　中心偏差 ({off_x},{off_y})")
        print(f"  {'[OK]' if abs(off_x) <= 4 and abs(off_y) <= 4 else '[失败]'} 居中于配置窗口")
        _IG.grab(bbox=(wx, wy, wx + ww, wy + wh)).save(
            os.path.join(SHOT_DIR, "ui_confirm_dialog.png"))
        d.destroy()

    win.win.after(1200, grab_dialog)
    result = win._confirm("恢复默认参数",
                          "将「默认规则」的所有参数恢复为默认值？\n\n此操作无法撤销。")
    print(f"  对话框返回 {result}")

    # 换个规则看看列表和参数联动
    win.store.add_blank("720p 小体积")
    win.rule = win.store.rules[-1]
    win.rule.short_side = 720
    win.rule.set_quality_tier("small")
    win._refresh_list()
    win._bind_rule(win.rule)
    win.win.update()
    time.sleep(0.2)
    win.win.update()
    print(f"  切到「{win.rule.name}」：{win.rule.summary()}")
    grab(win.win, "ui_config_second_rule.png")

    win.win.grab_release()
    win.win.destroy()
    app._quitting = True
    app.root.destroy()

    for suffix in ("_c.json", "_s.json", "_r.json"):
        p = TMP + suffix
        if os.path.exists(p):
            os.remove(p)
    print("\n完成")


if __name__ == "__main__":
    main()

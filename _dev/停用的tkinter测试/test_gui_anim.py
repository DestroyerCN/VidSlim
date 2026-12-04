# -*- coding: utf-8 -*-
"""
界面组件冒烟测试：单独测 StripedBar 与 FolderTable 的动画效果并截图。

刻意不走 VidSlimApp —— 它的 _tick 每 500ms 会用引擎快照覆盖掉模拟数据，
那样截出来的图永远是空列表。这里直接摆组件。

必须用 venv313（managed Python 没有 tkinter）。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tkinter as tk  # noqa: E402

from vidslim import gui  # noqa: E402

SHOT_DIR = r"./_dev\_shots"


def _grab(root, path):
    try:
        from PIL import ImageGrab
    except ImportError:
        print("  没有 PIL，跳过截图")
        return None
    root.update()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    w, h = root.winfo_width(), root.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    img.save(path)
    print(f"  {path}")
    return img


def make_rows(spinning: bool):
    return [
        {"path": r"./testvideo", "encode": "7", "skip": "1",
         "duration": "18:23:45", "size": "54.32 GB",
         "progress": "23/40", "progress_color": gui.FG,
         "path_color": gui.FG, "spinning": False},
        {"path": r"D:\素材\日剧 2024 合集", "encode": "—", "skip": "—",
         "duration": "—", "size": "—",
         "progress": "12/40", "progress_color": gui.FG_WARN,
         "path_color": gui.FG, "spinning": spinning},
        {"path": r"D:\素材\动画", "encode": "—", "skip": "—",
         "duration": "—", "size": "—",
         "progress": "38/670", "progress_color": gui.FG_WARN,
         "path_color": gui.FG, "spinning": spinning},
    ]


def main():
    os.makedirs(SHOT_DIR, exist_ok=True)

    root = tk.Tk()
    root.title("组件冒烟测试")
    root.geometry("780x330+80+80")
    root.configure(bg=gui.BG)

    tk.Label(root, text="总进度条（处理中 → 斜纹应向右流动）",
             bg=gui.BG, fg=gui.FG_DIM, font=gui.FONT_SMALL,
             anchor="w").pack(fill="x", padx=10, pady=(8, 2))
    bar_total = gui.StripedBar(root, height=14, fill=gui.ACCENT, stripe="#4aa8e0")
    bar_total.pack(fill="x", padx=10)

    line = tk.Frame(root, bg=gui.BG_PANEL)
    line.pack(fill="x", padx=10, pady=(8, 2))
    tk.Label(line, text="当前文件", bg=gui.BG_PANEL, fg=gui.FG_DIM,
             font=gui.FONT_SMALL).pack(side="left", padx=(0, 8))
    bar_file = gui.StripedBar(line, height=8, width=110,
                              fill="#4ec9b0", stripe="#8fe8d6")
    bar_file.pack(side="left")

    tk.Label(root, text="列表（扫描中的行应带转圈）",
             bg=gui.BG, fg=gui.FG_DIM, font=gui.FONT_SMALL,
             anchor="w").pack(fill="x", padx=10, pady=(10, 2))
    table = gui.FolderTable(root)
    table.pack(fill="both", expand=True, padx=10, pady=(0, 10))
    table.set_rows(make_rows(spinning=True))

    bar_total.set(0.575, animate=True)
    bar_file.set(0.62, animate=True)
    root.update()
    time.sleep(0.4)
    root.update()

    # 第 1 帧
    for _ in range(4):
        table.tick_spin()
        bar_total.tick()
        bar_file.tick()
    root.update()
    time.sleep(0.25)
    root.update()
    img_a = _grab(root, os.path.join(SHOT_DIR, "anim_a.png"))

    # 第 2 帧：再推进若干帧，斜纹位置和转圈角度都该变了
    for _ in range(7):
        table.tick_spin()
        bar_total.tick()
        bar_file.tick()
    root.update()
    time.sleep(0.25)
    root.update()
    img_b = _grab(root, os.path.join(SHOT_DIR, "anim_b.png"))

    # 验证「确实动了」：两张图的进度条区域像素必须不同
    if img_a is not None and img_b is not None:
        diff = sum(1 for pa, pb in zip(img_a.convert("L").getdata(),
                                       img_b.convert("L").getdata())
                   if abs(pa - pb) > 8)
        total = img_a.size[0] * img_a.size[1]
        print(f"  两帧差异像素：{diff} / {total}（{diff / total * 100:.2f}%）")
        assert diff > 200, "动画似乎没动 —— 两帧几乎一模一样"

    # 静止态：animate=False 时不该有斜纹
    bar_total.set(1.0, animate=False)
    bar_file.set(0.0, animate=False)
    root.update()
    time.sleep(0.2)
    root.update()
    _grab(root, os.path.join(SHOT_DIR, "anim_idle.png"))

    root.destroy()
    print("组件冒烟测试通过 ✓")


if __name__ == "__main__":
    main()

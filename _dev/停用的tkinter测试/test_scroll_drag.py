# -*- coding: utf-8 -*-
"""
真实拖动自绘滚动条：用合成鼠标事件驱动真控件，检查 moveto 是否线性。

为什么要跑真控件：这行逻辑以前「看着对」，错的是一处隐含假设
（moveto 收绝对比例，不是相对增量）。纯数学复算验证不了"事件真的这么走"。

用法：python _dev/test_scroll_drag.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tkinter as tk                          # noqa: E402

from vidslim.gui import SlimScrollbar         # noqa: E402

FAILS = []
COUNT = [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    print(("  [OK]   " if ok else "  [FAIL] ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def main():
    root = tk.Tk()
    root.geometry("200x420+80+80")
    root.update()

    calls = []

    def cmd(*args):
        calls.append(args)

    bar = SlimScrollbar(root, orient="vertical", command=cmd)
    bar.place(x=0, y=0, width=10, height=400)
    root.update()
    bar.set(0.0, 0.5)          # 内容一半可见 → 滑块占一半行程
    root.update()

    length, axis, head, t0, th = bar._span()
    print(f"\n几何：轴长 {length:.0f}  三角占位 {head:.0f}  "
          f"滑块起点 {t0:.1f} 长度 {th:.1f}")

    def drag(dy, steps=10):
        """按住滑块正中，向上/下挪 dy 像素（分 steps 次移动事件）。"""
        calls.clear()
        start_y = t0 + th / 2
        # 注意：合成事件必须自己带 state —— <B1-Motion> 靠 state 里的
        # Button1Mask(256) 来匹配，不传的话事件根本不会进 _on_motion。
        bar.event_generate("<Button-1>", x=5, y=int(start_y), state=256)
        for i in range(1, steps + 1):
            y = int(start_y + dy * i / steps)
            bar.event_generate("<B1-Motion>", x=5, y=y, state=256)
        bar.event_generate("<ButtonRelease-1>", x=5, y=int(start_y + dy))
        root.update()

    print("\n[A] 按下滑块再挪一点点")
    drag(20)
    movetos = [c[1] for c in calls if c[0] == "moveto"]
    check("有发出 moveto 指令", bool(movetos), f"{len(movetos)} 次")
    span = max(1.0, length - head * 2)
    room = span - th
    expect = (20 / room) * 0.5
    check("挪 20px → 只滚到预期位置（不是直接到底）",
          abs(movetos[-1] - expect) < 0.01,
          f"实际 {movetos[-1]:.3f}，应有 {expect:.3f}")
    check("全过程单调递增，没有跳跃", all(b >= a - 1e-9 for a, b in zip(movetos, movetos[1:])),
          f"首 {movetos[0]:.3f} → 末 {movetos[-1]:.3f}")
    check("中途没有冲到 1.0", max(movetos) < 0.99, f"最大 {max(movetos):.3f}")

    print("\n[B] 拖到滑块行程尽头")
    drag(room * 3)
    movetos = [c[1] for c in calls if c[0] == "moveto"]
    check("到最后时 moveto = 0.5（= 1 - 可见比例）",
          abs(movetos[-1] - 0.5) < 0.02, f"实际 {movetos[-1]:.3f}")

    print("\n[C] 点两端小三角 / 点轨道空档")
    calls.clear()
    bar.event_generate("<Button-1>", x=5, y=3)       # 顶部三角
    root.update()
    check("点顶部三角 → scroll -1 units", calls and calls[0] == ("scroll", -1, "units"),
          str(calls[:1]))
    calls.clear()
    bar.event_generate("<Button-1>", x=5, y=397)     # 底部三角
    root.update()
    check("点底部三角 → scroll 1 units", calls and calls[0] == ("scroll", 1, "units"),
          str(calls[:1]))

    print("\n[D] 滑块在中间时抓住它（不该跳）")
    bar.set(0.5, 0.75)          # 位于行程正中，可见比例 1/4
    root.update()
    _l, _a, _h, t0m, thm = bar._span()
    calls.clear()
    grab_pt = t0m + 30          # 抓在滑块靠上的位置
    bar.event_generate("<Button-1>", x=5, y=int(grab_pt), state=256)
    bar.event_generate("<B1-Motion>", x=5, y=int(grab_pt), state=256)
    root.update()
    moved = [c[1] for c in calls if c[0] == "moveto"]
    check("按住不动 → 位置不变（抓哪停哪）",
          moved and abs(moved[-1] - 0.5) < 0.002, f"实际 {moved[-1]:.4f} 应有 0.5000")
    bar.event_generate("<ButtonRelease-1>", x=5, y=int(grab_pt))

    root.destroy()

    print("\n" + "=" * 60)
    print(f"共 {COUNT[0]} 项，失败 {len(FAILS)} 项")
    for name in FAILS:
        print("  ✗ " + name)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())

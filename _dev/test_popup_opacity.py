# -*- coding: utf-8 -*-
"""
浮层不透明度的回归测试。

浮层（下拉菜单、右键菜单、取色器）的背景**必须不透明**。
提亮层（--lift-*）都带 alpha，拿它当浮层底色会把下层文字透出来 ——
2026-12-09 踩过：所有下拉菜单整片透明，菜单项和页面文字叠在一起。

本测试从 CSS 里静态检查：
  1. --popup 不带透明（不是 color-mix(...transparent) 也不是 rgba 带 alpha）
  2. 几个浮层选择器确实用 --popup
  3. hover 态仍用 --lift-*（悬停透亮是对的，别顺手改成实色）

用法：python _dev/test_popup_opacity.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS = os.path.join(ROOT, "vidslim", "web", "style.css")

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [OK]   " + name)
    else:
        FAIL += 1
        print("  [FAIL] " + name + "  " + str(detail))


def main():
    css = open(CSS, encoding="utf-8").read()

    print("[1] --popup 必须是不透明色")
    m = re.search(r"--popup:\s*([^;]+);", css)
    check("定义了 --popup", m is not None)
    if m:
        val = m.group(1).strip()
        print("       值：" + val)
        check("没有 transparent 关键字", "transparent" not in val, val)
        check("不是 rgba/rgb 带 alpha",
              not re.search(r"rgba\(", val), val)

    print("\n[2] 浮层选择器用 --popup")
    for sel in (".select-menu", ".ctx-menu", ".color-pop"):
        pat = re.escape(sel) + r"\{[^}]*background:var\(--popup\)"
        check("%s 背景是 --popup" % sel,
              re.search(pat, css) is not None,
              "没找到，或被改回透明层")

    print("\n[3] hover 态仍用提亮层（悬停透亮是对的）")
    hover_lift = re.findall(r"[^\n}]*:hover\{[^}]*background:var\(--lift-\d\)",
                            css)
    check("存在使用 --lift 的 hover 规则", len(hover_lift) > 0, len(hover_lift))
    # 反过来：不该有 hover 用了不透明的 --popup
    bad = re.findall(r"[^\n}]*:hover\{[^}]*background:var\(--popup\)", css)
    check("没有 hover 误用 --popup", len(bad) == 0, bad)

    print("\n[4] 提亮层本身确实是透明的（前提成立）")
    lifts = re.findall(r"--lift-\d:\s*([^;]+);", css)
    check("找到了提亮层定义", len(lifts) >= 3, len(lifts))
    check("提亮层都带 transparent",
          all("transparent" in v for v in lifts),
          [v for v in lifts if "transparent" not in v])

    print("\n" + "=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

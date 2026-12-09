# -*- coding: utf-8 -*-
"""
无边框窗口「收细边框」的回归测试。

背景：frameless 窗口补 WS_THICKFRAME 后，Windows 会留 8px 非客户区并刷成
深灰 (32,32,32)，彩色主题下就是四周一圈黑带。frameless.py 用
WM_NCCALCSIZE 把客户区各向内收 1px 解决。

本测试是**静态检查**（不启动窗口，可在 CI 里跑）：
  1. 关键常量对得上（GWL_STYLE / WS_THICKFRAME / WM_* 消息号）
  2. 回调对象有模块级引用（没保住引用 → 被 GC → 窗口一碰就崩）
  3. 用的是私有 WinDLL，不是 ctypes.windll（后者污染全进程函数表）
  4. 挂接点在 before_show（on_loaded 里挂会因跨线程失败）

启动窗口的实测见 docs/开发记录.md 的对应条目。

用法：python _dev/test_frameless.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = 0
FAIL = 0
SRC = os.path.join(ROOT, "vidslim", "frameless.py")
APP = os.path.join(ROOT, "vidslim", "web_app.py")


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [OK]   " + name)
    else:
        FAIL += 1
        print("  [FAIL] " + name + "  " + str(detail))


def main():
    src = open(SRC, encoding="utf-8").read()
    app = open(APP, encoding="utf-8").read()

    print("[1] 常量正确")
    from vidslim import frameless as F
    check("WM_NCCALCSIZE = 0x83", F.WM_NCCALCSIZE == 0x0083, hex(F.WM_NCCALCSIZE))
    check("WM_GETMINMAXINFO = 0x24", F.WM_GETMINMAXINFO == 0x0024)
    check("GWL_STYLE = -16", F.GWL_STYLE == -16)
    check("WS_THICKFRAME = 0x40000", F.WS_THICKFRAME == 0x00040000)
    check("WVR_REDRAW = 0x300", F.WVR_REDRAW == 0x0300)
    # 必须是 0：设成 1 会让每次最大化/还原缩小 2px（WinForms 按默认边框
    # 度量反算尺寸，改过 rgrc 后对不上，误差累积，踩过）
    check("收边宽度是 0（不能是 1，否则还原会漂移）", F.BORDER_PX == 0,
          "当前 " + str(F.BORDER_PX))

    print("\n[2] 回调对象必须保住引用（否则 GC 后一碰就崩）")
    check("有模块级变量持有回调", re.search(
        r"^_subclass_proc\s*=\s*None", src, re.M) is not None)

    print("\n[3] 必须用私有 WinDLL")
    check("使用 ctypes.WinDLL", "ctypes.WinDLL(" in src)
    # 只看代码行：注释里提到 ctypes.windll 是在解释为什么不用它
    code_lines = [ln for ln in src.splitlines()
                  if not ln.strip().startswith("#")
                  and not ln.strip().startswith('"""')]
    body = "\n".join(code_lines)
    check("代码里没有用 ctypes.windll", "ctypes.windll." not in body,
          "ctypes.windll 会改全进程共享函数表，破坏 SetWindowPos")

    print("\n[4] 挂接时机的选择有记录")
    check("web_app 挂在 before_show", "before_show" in app,
          "on_loaded 里挂 SetWindowSubclass 会因跨线程返回 False")

    print("\n[5] 只拦 WM_GETMINMAXINFO，不碰 WM_NCCALCSIZE")
    check("处理 WM_GETMINMAXINFO",
          "WM_GETMINMAXINFO" in src,
          "不处理的话最大化会越界并压住任务栏")
    # 一旦自己处理 WM_NCCALCSIZE，返回值和 rgrc 的语义就会影响
    # WebView2 子窗口定位 —— 拖窗口大小时内容乱画、只渲染一角（踩过多次）
    check("没有处理 WM_NCCALCSIZE",
          not re.search(r"if msg == WM_NCCALCSIZE", src),
          "窗口已经没有 WS_THICKFRAME，非客户区本就是 0，不该插手")

    print("\n[6] 不再加 WS_THICKFRAME")
    # 加它是为了系统缩放热区，代价是非客户区 + 子窗口定位异常。
    # 缩放已改成页面自绘（app.js 的 bindEdgeResize），不需要了。
    check("attach 里会清掉 WS_THICKFRAME",
          "style & ~WS_THICKFRAME" in src,
          "不应把 WS_THICKFRAME 加回去")
    check("代码里没有 return WVR_REDRAW",
          not re.search(r"return\s+WVR_REDRAW", src),
          "WVR_REDRAW 会导致 WebView2 内容错位")

    print("\n[7] 失败要能优雅退回")
    check("attach 有 try/except", "except Exception" in src)
    check("拿不到 native 时返回 False", "window.native" in src)

    print("\n[8] 后端窗口操作能真正跑起来（防 NameError）")
    # 上一版 win_toggle_max 里用了 ctypes 但 bridge.py 顶层没 import，
    # 点按钮直接 NameError、返回 ok:False，界面看着像"按钮坏了"。
    # 这类错误只有跑到那一行才暴露，静态检查靠 import 一致性兜住。
    br = open(os.path.join(ROOT, "vidslim", "bridge.py"),
              encoding="utf-8").read()
    top = br.split("\n\n", 3)[0] + br[:3000]
    check("bridge.py 顶层 import ctypes",
          re.search(r"^import ctypes$", br, re.M) is not None,
          "win_toggle_max / win_is_maximized 直接用 ctypes")

    # 真的调一遍，确认不抛异常（无窗口时应返回 ok:False，而不是崩）
    try:
        from vidslim import bridge as B
        b = B.Bridge.__new__(B.Bridge)
        b._window = None
        b._win_hwnd = 0
        r1 = b.win_toggle_max()
        r2 = b.win_is_maximized()
        check("win_toggle_max 可调用", isinstance(r1, dict), r1)
        check("win_is_maximized 可调用", isinstance(r2, dict), r2)
    except Exception as e:
        check("窗口操作可调用", False, repr(e))

    print("\n[9] 拖边缩放的两个接口在")
    check("有 window_rect", "def window_rect" in br)
    check("有 window_resize", "def window_resize" in br)
    # 撞到最小尺寸时必须补偿 x/y，否则从左边拖到最小后会整体平移
    try:
        seg = br[br.index("def window_resize"):]
        seg = seg[:seg.index("def remove_folder")]
        check("缩到最小会补偿 x/y",
              "x += (w - min_w)" in seg.replace(" ", " ")
              or "x += (w - min_w)" in seg,
              "不补偿的话窗口会整体漂移")
    except Exception as e:
        check("能定位 window_resize 方法体", False, repr(e))

    print("\n" + "=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

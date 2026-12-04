# -*- coding: utf-8 -*-
"""
拖放的"装卸保护"还管用吗（OLE 版）。

旧实现（挂窗口过程）要防的是那个致命错误：
    Fatal Python error: _PyThreadState_Attach: non-NULL old thread state
只要主线程拿着线程状态跑一个会派发 Windows 消息的 C 层循环（弹窗、
拖动窗口的模态循环），回调被系统调用就必崩 —— 实测拖窗口 8 轮崩 8 轮。

现在改用 OLE 拖放后，窗口过程链完全不动，那条死路不存在了。但"弹窗期间
撤掉登记、弹完装回来"这段逻辑还在用，所以要验的是它自己不能出岔子：

  A. 登记 / 重复登记（重复登记会拿到 E_ALREADYREGISTERED，必须当成成功）
  B. suspend（弹窗前撤掉）→ resume（弹完装回）
  C. 反复装卸不把登记名单弄丢
  D. 撤掉期间窗口照样活

用法：python _dev/test_drop_guard.py
"""

import os
import sys
import time

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import tkinter as tk

from vidslim import windrop

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  ✓ " if cond else "  ✗ ") + name + (f"　{extra}" if extra else ""))


def pump(root, n=3):
    for _ in range(n):
        root.update()
        time.sleep(0.02)


def main():
    root = tk.Tk()
    root.geometry("320x200+100+100")
    root.update()
    frame = tk.Frame(root, width=280, height=150)
    frame.pack(fill="both", expand=True)
    cv = tk.Canvas(frame, bg="#123456")
    cv.pack(fill="both", expand=True)
    btn = tk.Button(root, text="x")
    btn.pack()
    pump(root, 2)
    hwnd = int(root.winfo_id())
    print(f"窗口 hwnd={hwnd}")

    print("\n[A] 登记")
    ok = windrop.enable_file_drop(hwnd)
    check("拖放登记成功", ok)
    first = list(windrop._HWNDS)
    check("主窗口在登记名单里", hwnd in first, f"{len(first)} 个")
    check("子控件也登记了（OLE 不往父窗口找）", len(first) > 1,
          f"共 {len(first)} 个")

    print("\n[B] 重复登记不能把名单冲掉")
    windrop.enable_file_drop(hwnd)
    second = list(windrop._HWNDS)
    check("再登记一次，名单不缩水", len(second) >= len(first),
          f"{len(first)} → {len(second)}")
    check("再登记一次仍报成功（E_ALREADYREGISTERED 不算失败）",
          windrop.enable_file_drop(hwnd))

    print("\n[C] 弹窗保护：suspend → resume")
    windrop.suspend_drop()
    pump(root, 3)
    windrop.resume_drop()
    after = list(windrop._HWNDS)
    check("resume 之后名单还在（否则弹一次窗拖放就废了）",
          len(after) >= len(first), f"{len(first)} → {len(after)}")
    check("主窗口仍在名单里", hwnd in after)

    print("\n[D] 反复装卸 50 轮")
    for _ in range(50):
        windrop.suspend_drop()
        windrop.resume_drop()
    check("50 轮之后名单没丢", len(windrop._HWNDS) >= len(first),
          f"{len(windrop._HWNDS)} 个")
    pump(root, 2)
    check("50 轮之后窗口仍存活", True)

    print("\n[E] 撤掉登记后窗口照常活着")
    windrop.revoke_drop(clear=True)
    pump(root, 3)
    check("全部撤掉后窗口没事", True)
    check("clear=True 之后名单清空", windrop._HWNDS == [])
    # 撤掉之后还能重新登记回来
    check("撤掉后能重新登记", windrop.enable_file_drop(hwnd))

    windrop.revoke_drop(clear=True)
    root.destroy()
    print(f"\n===== 通过 {len(PASS)} 项，失败 {len(FAIL)} 项 =====")
    if FAIL:
        for f in FAIL:
            print("  失败：" + f)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

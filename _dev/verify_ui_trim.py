# -*- coding: utf-8 -*-
"""
2026-09-27 的两处界面调整，验收：

  1. 工具栏不再有「粘贴路径」「删除路径」；Ctrl+V 也不再绑着粘贴
  2. 「删除这个路径」进了路径行的右键菜单，且真的能删掉那一行
  3. 输出目录里不再有报告文件（引擎收尾不再落盘）
  4. 拖放登记照旧（剪贴板那条路删掉后不能把拖放带坏）

会顺手截一张工具栏的图放到 _dev\\_shots\\。

必须用 venv313（managed Python 没有 tkinter）。
用法：python _dev/verify_ui_trim.py
"""

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, config, gui, report, windrop  # noqa: E402

SHOT_DIR = r"./_dev\_shots"
OK = [0]
BAD = []


def check(name, ok, detail=""):
    OK[0] += 1
    if not ok:
        BAD.append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name
          + (f"  {detail}" if detail else ""))


def main():
    tmp = tempfile.mkdtemp(prefix="vidslim_trim_")
    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(os.path.join(tmp, "c.json")),
        state=cache.TaskState(os.path.join(tmp, "s.json")),
        enable_tray=False, restore=False)
    app.root.update()
    app.root.deiconify()
    app.root.update()
    time.sleep(0.3)

    print("\n[A] 工具栏按钮")
    toolbar = [b for b in (app.btn_add, getattr(app, "btn_paste", None),
                           getattr(app, "btn_remove", None),
                           app.btn_refresh, app.btn_start, app.btn_pause)
               if b is not None]
    labels = [b["text"] for b in toolbar]
    print(f"  实际按钮：{' | '.join(labels)}")
    check("「粘贴路径」按钮没了", not hasattr(app, "btn_paste"))
    check("「删除路径」按钮没了", not hasattr(app, "btn_remove"))
    check("按钮顺序是 添加路径 / 刷新", labels[:2] == ["添加路径", "刷新"],
          str(labels))

    print("\n[B] Ctrl+V 不再绑粘贴")
    binds = app.root.bind_all()
    v_binds = [b for b in binds if b.lower().endswith("-v>")]
    check("Ctrl+V 没被绑定", not v_binds, str(v_binds))
    check("windrop 里也没有剪贴板读路径了",
          not hasattr(windrop, "paths_from_clipboard")
          and not hasattr(windrop, "_parse_text_paths"))

    print("\n[C] 右键菜单里的「删除这个路径」")
    labels = []
    end = app.row_menu.index("end")
    for i in range(end + 1):
        if app.row_menu.type(i) == "command":
            labels.append(app.row_menu.entrycget(i, "label"))
    print(f"  菜单项：{' | '.join(labels)}")
    check("菜单里有「删除这个路径」", "删除这个路径" in labels)

    # 真加两个文件夹进去，删掉其中一个
    dirs = []
    for name in ("甲批", "乙批"):
        d = os.path.join(tmp, name)
        os.makedirs(d)
        with open(os.path.join(d, "片子.mp4"), "wb") as fh:
            fh.write(b"\x00" * 128)
        dirs.append(d)
    app._add_paths(dirs)
    for _ in range(30):                      # 等扫描线程把行填出来
        app.root.update()
        time.sleep(0.05)
    app._refresh_list()
    paths = [r["path"] for r in app.table.rows]
    check("两个路径都在列表里", len(paths) == 2, str(paths))

    target = dirs[0]
    app.table.select(target)                 # 右键会先做这一步，再弹菜单
    app._on_remove_folder()
    app.root.update()
    left = [j.path for j in app.engine.jobs]
    check("被右键的那个路径从引擎里删掉了", target not in left, str(left))
    check("另一个路径还在", dirs[1] in left, str(left))
    rows_after = [r["path"] for r in app.table.rows]
    check("列表也跟着少了一行", len(rows_after) == 1, str(rows_after))
    check("状态栏说明了删了哪个",
          os.path.basename(target) in app.lbl_status["text"],
          app.lbl_status["text"])
    again = app.engine.add_folder(target)
    check("删掉的路径还能加回来（缓存没被连带清掉）",
          again is not None and again.path == target)
    app.engine.remove_folder(target)

    print("\n[D] 输出目录里不再有报告")
    out = os.path.join(dirs[1], config.OUTPUT_DIR_NAME)
    os.makedirs(out, exist_ok=True)
    check("报告落盘的函数都删了",
          not hasattr(app.engine, "_write_reports")
          and not hasattr(report, "save_report")
          and not hasattr(config, "REPORT_FILE_NAME"))
    left_files = [f for f in os.listdir(out) if f.lower().endswith(".txt")]
    check("输出目录里没有 txt", not left_files, str(left_files))

    print("\n[E] 拖放仍然登记成功（剪贴板删掉不能牵连它）")
    check("拖放默认是开的", windrop.drop_enabled())
    check("窗口（含子控件）都登记过", len(windrop._HWNDS) > 1,
          f"{len(windrop._HWNDS)} 个")

    # 截一张工具栏
    os.makedirs(SHOT_DIR, exist_ok=True)
    try:
        from PIL import ImageGrab
        app.root.update()
        x, y = app.root.winfo_rootx(), app.root.winfo_rooty()
        w = app.root.winfo_width()
        img = ImageGrab.grab(bbox=(x, y, x + w, y + 52))
        p = os.path.join(SHOT_DIR, "ui_toolbar_trim.png")
        img.save(p)
        print(f"  工具栏截图：{p}")
    except Exception as exc:
        print(f"  （截图跳过：{exc}）")

    app._quitting = True
    app.root.destroy()
    shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n结果：{OK[0]} 项，失败 {len(BAD)} 项" + (f" → {BAD}" if BAD else ""))
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())

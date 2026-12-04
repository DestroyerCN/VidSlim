# -*- coding: utf-8 -*-
"""
GUI 冒烟测试：构建界面、灌入模拟数据、渲染、检查关键控件。

不进入 mainloop，构建完就截图式检查后退出。
用独立的缓存/状态文件，不干扰正在跑的任务。
"""

import os
import sys
import time

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, config, engine, gui, probe, rules  # noqa: E402

TMP_CACHE = r"./_dev\_gui_cache.json"
TMP_STATE = r"./_dev\_gui_state.json"


def main():
    for path in (TMP_CACHE, TMP_STATE):
        if os.path.exists(path):
            os.remove(path)

    print("构建界面...")
    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(TMP_CACHE),
        state=cache.TaskState(TMP_STATE),
        enable_tray=False,
        restore=False,
    )
    app.root.update()
    print(f"  ✓ 窗口 {config.WINDOW_W}x{config.WINDOW_H} 构建成功")
    print(f"  可缩放：{app.root.resizable()}")

    # 检查控件存在
    widgets = {
        # 早就从 Treeview 换成自绘的 FolderTable 了，名字是 table
        "路径列表": app.table.canvas,
        "总进度条": app.bar_total,
        "单文件进度条": app.bar_file,
        "进度文字": app.lbl_progress,
        "用时/预计": app.lbl_eta,
        "当前文件": app.lbl_current,
        "合计行": app.lbl_summary,
        "状态栏": app.lbl_status,
        "防休眠提示": app.lbl_sleep,
    }
    for name, widget in widgets.items():
        print(f"  ✓ {name}")

    # 列结构（自绘列表，列名在 FolderTable.COLUMNS 里）
    headings = [title for _k, title, _w, _a in app.table.COLUMNS]
    print(f"  列（{len(headings)} 个）：{' | '.join(headings)}")
    buttons = [b for b in (app.btn_add, app.btn_refresh,
                           app.btn_start, app.btn_pause) if b is not None]
    print(f"  按钮：{' '.join(b['text'] for b in buttons)}")
    # 2026-09-27 砍掉的两个按钮：粘贴路径（冗余）、删除路径（功能挪到右键菜单）
    gone = [n for n in ("btn_paste", "btn_remove") if hasattr(app, n)]
    print(f"  已移除的按钮：{'、'.join(gone) if gone else '粘贴路径、删除路径（已确认没有）'}")
    menu_labels = []
    try:
        end = app.row_menu.index("end")
        menu_labels = [app.row_menu.entrycget(i, "label")
                       for i in range(end + 1)
                       if app.row_menu.type(i) == "command"]
    except Exception as exc:
        print(f"  （读右键菜单失败：{exc}）")
    print(f"  右键菜单：{' | '.join(menu_labels)}")

    # ---- 灌入一个真实路径看渲染 ----
    print("\n灌入测试数据（fixtures 目录）...")
    job = app.engine.add_folder(r"./_dev\fixtures")
    if job:
        app.engine.scan_job(job)
        app._refresh_list()
        app.root.update()

        print(f"  列表行数：{len(app.table.rows)}")
        # 合计行换成了自绘的跑马灯（放不下会自己滚），文字存在 .text 上
        print(f"  合计行：{app.lbl_summary.text[:80]}")
        print(f"  提醒行：{app.lbl_nested['text'] or '（无）'}")
        if app.table.rows:
            first = app.table.rows[0]
            print(f"  第一行：{first['path']}　完成={first['progress']}"
                  f"　状态色={first.get('path_color')}")

    # ---- 模拟运行中的显示 ----
    print("\n模拟运行中状态...")
    fake = {
        "running": True, "paused": False, "cancelled": False,
        "jobs": [], "totals": {"estimated_seconds": 7200},
        "done": 86, "failed": 2, "total": 179, "progress": 0.49,
        "elapsed": 3600, "eta": 3661, "saved": 3 * 1024 ** 3,
        "current_file": "S01E05 - 一个很长很长的剧集文件名.mkv",
        "current_progress": 0.45, "active_count": 4,
    }
    app._refresh_progress(fake)
    app.root.update()
    print(f"  进度文字：{app.lbl_progress['text']}")
    print(f"  用时/预计：{app.lbl_eta['text']}")
    print(f"  当前文件：{app.lbl_current['text']}")
    # 进度条是自绘 Canvas，没有 ttk 的 -value，进度存在 _value 里
    print(f"  总进度条：{app.bar_total._value:.2f}")
    print(f"  单文件条：{app.bar_file._value:.2f}")
    print(f"  暂停按钮：{app.btn_pause['text']}")

    # 暂停态
    fake["paused"] = True
    fake["current_file"] = ""
    app._refresh_progress(fake)
    app.root.update()
    print(f"  暂停时按钮：{app.btn_pause['text']}，用时：{app.lbl_eta['text']}")

    # 完成态
    fake.update({"running": False, "paused": False, "done": 177, "failed": 2,
                 "progress": 1.0, "eta": 0})
    app._refresh_progress(fake)
    app.root.update()
    print(f"  完成时文字：{app.lbl_progress['text']}")

    # ---- 省略函数 ----
    print("\n路径省略显示：")
    long_path = r"D:\一个非常长的目录名称\里面还有很深的子目录结构\最终的视频文件夹"
    print(f"  原文 {len(long_path)} 字符 → {gui._ellipsis(long_path, 44)}")

    # ---- 防休眠 ----
    print("\n防休眠接口：")
    from vidslim import power
    ok = power.prevent_sleep()
    print(f"  锁定 {'✓ 成功' if ok else '✗ 失败（非 Windows 或权限不足）'}"
          f"　状态={power.is_active()}")
    power.allow_sleep()
    print(f"  恢复后状态={power.is_active()}")

    # ---- 托盘图标 ----
    print("\n托盘图标生成：")
    icon = app._make_icon_image()
    print(f"  {'✓ 生成成功' if icon else '✗ 失败'}"
          + (f"　尺寸 {icon.size}" if icon else ""))

    app._quitting = True
    app.root.destroy()
    print("\n✓ GUI 冒烟测试通过")


if __name__ == "__main__":
    main()

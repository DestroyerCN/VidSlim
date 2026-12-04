# -*- coding: utf-8 -*-
"""
界面视觉验收：把主界面摆成各种状态截图，人工看一眼。

覆盖：列表的四种状态色（未处理/已处理/正在处理/有子文件夹）、
      合计行的跑马灯、两条新滚动条、空列表时的进度行文案。

不进入 mainloop；engine.snapshot 被替换成构造好的假快照，
所以界面不会被真实扫描覆盖（否则截图永远是空的）。

必须用 venv313（managed Python 没有 tkinter）。
"""

import os
import sys
import time

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, gui  # noqa: E402

SHOT_DIR = r"./_dev\_shots"
os.makedirs(SHOT_DIR, exist_ok=True)   # 截图存档归档到任务目录后会被搬空，重跑时自动建回来
TMP_CACHE = r"./_dev\_shot_cache.json"
TMP_STATE = r"./_dev\_shot_state.json"


def job(path, status="ready", total=42, processed=0, subdirs=(),
        reuse_hint="", active=0):
    return {
        "path": path, "status": status, "error": "", "active": active,
        "files": total, "encode": max(0, total - 3), "skip": 3,
        "duration": 3 * 3600 + 25 * 60, "size": 12 * 1024 ** 3,
        "estimated": 3 * 1024 ** 3, "processed": processed,
        "scan_stage": "", "scan_done": 0, "scan_total": 0, "scan_current": "",
        "coarse_count": 0, "sample_count": 0, "out_dir": os.path.join(path, "vsOutput"),
        "has_subdirs": bool(subdirs), "subdir_names": list(subdirs),
        "has_output": False, "reused": 0, "temp_removed": 0,
        "resume_hint": reuse_hint,
    }


def snapshot(jobs, running=False, **over):
    done = sum(j["processed"] for j in jobs)
    total = sum(j["files"] for j in jobs)
    snap = {
        "running": running, "paused": False, "cancelled": False,
        "jobs": jobs,
        "totals": {
            "files": total,
            "encode": sum(j["encode"] for j in jobs),
            "skip": sum(j["skip"] for j in jobs),
            "duration": sum(j["duration"] for j in jobs),
            "size": sum(j["size"] for j in jobs),
            "estimated": sum(j["estimated"] for j in jobs),
            "estimated_seconds": 5 * 3600 + 700,
        },
        "done": done, "failed": 0, "total": total,
        "progress": (done / total) if total else 0.0,
        "elapsed": 0.0, "eta": 0.0,
        "saved": 0,
        "current_file": "", "current_path": "", "current_progress": 0.0,
        "active_count": 0,
    }
    snap.update(over)
    return snap


def grab(root, name, tags=None):
    from PIL import ImageGrab
    root.update()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    w, h = root.winfo_width(), root.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    path = os.path.join(SHOT_DIR, name)
    img.save(path)
    print(f"  {path}  {img.size}")
    if tags:
        for tag, box, scale in tags:
            crop = img.crop(box)
            crop = crop.resize((crop.width * scale, crop.height * scale),
                               1)  # NEAREST，看得清像素
            crop.save(os.path.join(SHOT_DIR, tag))
            print(f"    └ {tag}  放大 {scale}×")
    return img


def main():
    os.makedirs(SHOT_DIR, exist_ok=True)
    for p in (TMP_CACHE, TMP_STATE):
        if os.path.exists(p):
            os.remove(p)

    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(TMP_CACHE),
        state=cache.TaskState(TMP_STATE),
        enable_tray=False, restore=False)

    jobs = [
        job(r"D:\素材\日剧\2024春季档", processed=0),                       # 未处理 → 白
        job(r"D:\素材\动画\某长篇连载收藏", processed=42),                    # 已处理 → 灰
        job(r"D:\素材\纪录片\正在跑的这一批", processed=17, active=3),         # 正在处理 → 绿
        job(r"D:\素材\老片\DVD 转录", subdirs=["花絮", "字幕", "OST"],
            processed=0),                                                     # 有子文件夹 → 橙
        job(r"D:\素材\剧场版合集\蓝光原盘", subdirs=["Disc1", "Disc2"],
            processed=42),                                                    # 又完成又有子目录
    ]

    # 列表撑满（让纵向滚动条有得滚）
    jobs += [job(r"D:\素材\补档\第%02d批" % i, processed=0) for i in range(1, 8)]

    fake = snapshot(jobs, saved=2 * 1024 ** 3 + 200 * 1024 ** 2,
                    done=101, failed=1, progress=0.42, elapsed=1512.0,
                    current_file="S02E14 - 某个挺长的剧集文件名.HEVC.mkv",
                    current_path=r"D:\素材\纪录片\正在跑的这一批\S02E14.mkv",
                    current_progress=0.62, active_count=3, running=True)
    app.engine.snapshot = lambda: fake
    app._refresh_list(fake)
    app._refresh_progress(fake)
    app.root.update()
    time.sleep(0.3)

    print("1. 列表四种状态 + 长合计行（跑马灯）")
    grab(app.root, "ui_states.png",
         tags=[("ui_zoom_bar.png", (768, 88, 780, 400), 6),
               ("ui_zoom_marquee.png", (0, 300, 780, 380), 2)])

    print("2. 跑马灯真滚 3 秒（走真实事件循环，不是 sleep）")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 3.0:
        app.root.update()
        time.sleep(0.02)
    print(f"  偏移 = {app.lbl_summary._offset:.0f}px"
          f"（3 秒 × {gui.MarqueeLabel.SPEED:.0f}px/s ≈ "
          f"{3 * gui.MarqueeLabel.SPEED:.0f}px）")
    grab(app.root, "ui_marquee_moved.png",
         tags=[("ui_marquee_moved_zoom.png", (0, 368, 780, 392), 2)])

    print("2b. 鼠标悬停在滚动条上（应变浅灰）")
    app.table.ybar._on_enter()
    app.table.xbar._on_enter()
    app.root.update()
    time.sleep(0.2)
    app.root.update()
    grab(app.root, "ui_hover.png",
         tags=[("ui_zoom_bar_hover.png", (756, 40, 780, 370), 6)])
    app.table.ybar._on_leave()
    app.table.xbar._on_leave()

    print("3. 空列表（进度行不该出现「已省」，状态栏残留的进度文案也要清掉）")
    app._set_status("压缩完成")          # 模拟"上一批跑完留下的状态栏文案"
    fake2 = snapshot([], saved=0)
    app.engine.snapshot = lambda: fake2
    app._refresh_list(fake2)
    app._refresh_progress(fake2)
    app.root.update()
    time.sleep(0.2)
    print(f"  状态栏 = 「{app.lbl_status['text']}」（应为空）"
          f"　进度行 = 「{app.lbl_progress['text']}」")
    grab(app.root, "ui_empty.png",
         tags=[("ui_zoom_bar_empty.png", (756, 40, 780, 370), 6)])

    app._quitting = True
    app.root.destroy()
    print("截图完成 ✓")


if __name__ == "__main__":
    main()

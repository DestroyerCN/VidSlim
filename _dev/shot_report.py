# -*- coding: utf-8 -*-
"""
报告窗口的视觉验收：造一批各状态的假任务，打开报告窗口截图。

文字排版能靠测试断言，颜色和观感只能看。跑完去 _dev/_shots/ 看图。
必须用 venv313（managed Python 没有 tkinter）。
"""

import os
import sys
import time

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import tkinter as tk                        # noqa: E402
from PIL import ImageGrab                   # noqa: E402

from vidslim import cache, gui, report      # noqa: E402
from vidslim.engine import FileTask, FolderJob, Status  # noqa: E402

SHOT_DIR = r"./_dev\_shots"
os.makedirs(SHOT_DIR, exist_ok=True)   # 截图存档归档到任务目录后会被搬空，重跑时自动建回来
TMP_CACHE = r"./_dev\_shot_cache.json"
TMP_STATE = r"./_dev\_shot_state.json"

FOLDER = r"G:\Videos\folder-c"


def task(name, status, src=1_754_000_000, out=225_400_000, err="", note="",
         stage=""):
    t = FileTask(src_path=os.path.join(FOLDER, name), folder=FOLDER,
                 out_dir=os.path.join(FOLDER, "vsOutput"))
    t.status = status
    t.src_size = src
    t.out_size = out
    t.error = err
    t.note = note
    t.stage = stage
    if stage:
        t.detail = os.path.join("D:\\VidSlim\\logs\\失败详情",
                                name.replace(".mp4", "") + "_a1b2c3.txt")
    t.vmaf = 96.4 if status == Status.DONE and "巨乳" in name else None
    return t


def main():
    os.makedirs(SHOT_DIR, exist_ok=True)

    job = FolderJob(path=FOLDER)
    job.tasks = [
        task("巨乳ちゃんと過ごす日常 第01話 1080p HEVC.mp4", Status.DONE,
             src=2_500_000_000, out=310_000_000),
        task("OVA 巨乳JK和大叔 进行湿湿黏黏的下流爱爱#1-2.mp4", Status.DONE),
        # 压不动：跳过 → 保留原文件，所以处理后体积 == 处理前（0%）
        task("為了沒有兩對巨乳就無法勃起的丈夫帶友人一起的妻子01_1.mp4",
             Status.SKIPPED, out=1_754_000_000,
             note="源已够紧凑，AV1 压不小（压完还大了 3.8 MB），原文件已保留"),
        # 真的失败：带阶段 + 可能的原因
        task("不潔之星・紫.mp4", Status.FAILED, out=0, stage="encode",
             err="编码　ffmpeg 退出码 -1073741819"
                 "（看起来是显卡编码器忙不过来"
                 "（同时压的路数太多，或显卡驱动需要重启））"),
        # 失败但原因不长：状态和体积格照常画
        task("读不出来的一个.mp4", Status.FAILED, out=0, stage="probe",
             err="探测　无法读出视频信息"),
        task("鄉下幾乎沒有娛樂活動 2.mp4", Status.SKIPPED, out=1_754_000_000,
             note="输出目录里已有成品，直接复用"),
        task("刻晴NTR日记9.mp4", Status.SKIPPED, out=1_754_000_000,
             note="上次已完成"),
        task("还没轮到的一集.mp4", Status.PENDING, out=0),
        task("被取消的那一集.mp4", Status.CANCELLED, out=0),
    ]

    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(TMP_CACHE),
        state=cache.TaskState(TMP_STATE),
        enable_tray=False, restore=False)

    rows = report.build_rows([job], 3725.0, title=f"处理报告　{FOLDER}")
    text = report.render_text(rows)
    print("\n".join(text.splitlines()[:12]))
    app._open_report_window(FOLDER, rows, text)
    app.root.update()
    time.sleep(0.4)

    win = next((w for w in app.root.winfo_children()
                if isinstance(w, tk.Toplevel)), None)
    if win is None:
        print("没找到报告窗口")
        return 1
    # 截图是抓屏幕区域，窗口必须真的在最前面（否则抓到的是别的程序）
    win.lift()
    win.attributes("-topmost", True)
    win.update()
    time.sleep(0.6)
    x, y = win.winfo_rootx(), win.winfo_rooty()
    w, h = win.winfo_width(), win.winfo_height()
    shot = os.path.join(SHOT_DIR, "report_new.png")
    ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(shot)
    print("截图:", shot)

    # 再抓一张滚到底的，看失败明细段（那部分在窗口下方）
    text_widget = None
    stack = [win]
    while stack:
        node = stack.pop()
        if isinstance(node, tk.Text):
            text_widget = node
            break
        stack.extend(node.winfo_children())
    if text_widget is not None:
        # 中间那条也抓一张，不然卡片多的时候中间段看不到
        text_widget.yview_moveto(0.32)
        win.update()
        time.sleep(0.4)
        shot_mid = os.path.join(SHOT_DIR, "report_mid.png")
        ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(shot_mid)
        print("截图:", shot_mid)

        text_widget.yview_moveto(1.0)
        win.update()
        time.sleep(0.4)
        shot2 = os.path.join(SHOT_DIR, "report_bottom.png")
        ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(shot2)
        print("截图:", shot2)
    app.root.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

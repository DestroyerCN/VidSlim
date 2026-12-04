# -*- coding: utf-8 -*-
"""
给底行（硬件占用 + 当前文件 + 防休眠）截三张图：空闲 / 运行中 / 操作提示。

为了让数字是真的，脚本会真的起两路 ffmpeg 慢编码并把 PID 登记进
procstat —— 采样线程采到的 CPU / 内存就是这两个进程的真实占用，
不是编出来的。
"""

import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import tkinter as tk  # noqa: E402
from PIL import ImageGrab  # noqa: E402

from vidslim import cache, engine, gui, logger, power, procstat  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.join(ROOT, "_dev", "_shots")
os.makedirs(SHOTS, exist_ok=True)      # 截图存档归档后目录会被搬空，重跑时自动建回来
FF = os.path.join(ROOT, "bin", "ffmpeg.exe")
SRC = os.path.join(ROOT, "_dev", "_hw_src.mp4")
FOLDER = r"G:\Videos\folder-b"


def ensure_src() -> None:
    if not os.path.exists(SRC):
        subprocess.run(
            [FF, "-y", "-f", "lavfi",
             "-i", "testsrc=size=640x360:rate=30:duration=60",
             "-c:v", "libx264", "-preset", "ultrafast", SRC],
            capture_output=True, timeout=180)


def shot(win, name: str, pad_bottom: int = 120) -> str:
    """截窗口底部 pad_bottom 像素（底行 + 进度区都在这块）。"""
    win.update()
    win.update_idletasks()
    time.sleep(0.35)
    x, y = win.winfo_rootx(), win.winfo_rooty()
    w, h = win.winfo_width(), win.winfo_height()
    path = os.path.join(SHOTS, name)
    ImageGrab.grab(bbox=(x, y + h - pad_bottom, x + w, y + h)).save(path)
    print("  截图:", path)
    return path


def main() -> int:
    ensure_src()
    logger.init("shot")     # GPU 数据来自 logger 的采样线程，得先起它

    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(os.path.join(SHOTS, "_hw_c.json")),
        state=cache.TaskState(os.path.join(SHOTS, "_hw_s.json")),
        enable_tray=False, restore=False)
    app.root.update()
    app.root.deiconify()
    app.root.update()
    time.sleep(0.5)

    # ---- 1) 空闲：数值全是 "-"，右侧灰色「● 当前空闲中」----
    app._tick()
    shot(app.root, "bottom_idle.png")

    # ---- 2) 运行中：真起两路 ffmpeg，采真实占用 ----
    # 4 路并发、**产品实际参数**（AV1 硬编）、素材由 lavfi 直出且够长 ——
    # 这样截图那一刻四个 ffmpeg 都活着，采到的就是真实生产环境的数值。
    procs = []
    for i in range(4):
        p = subprocess.Popen(
            [FF, "-y", "-f", "lavfi",
             "-i", "testsrc=size=1920x1080:rate=30,format=yuv420p",
             "-t", "240",
             "-c:v", "av1_nvenc", "-cq", "34", "-preset", "p4",
             "-tune", "uhq",
             os.path.join(SHOTS, f"_hw_out{i}.mp4")],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procstat.track(p.pid)
        procs.append(p)

    # 造一个"正在压缩"的快照：让引擎以为有个任务在跑（截图用，不真压）
    job = engine.FolderJob(path=FOLDER)
    job.scan_stage = ""
    app.engine.jobs = [job]
    app.engine._running = True
    task = engine.FileTask(
        src_path=os.path.join(FOLDER, "sample-06 中文字幕.mp4"),
        folder=FOLDER, out_dir=os.path.join(FOLDER, "vsOutput"))
    task.status = engine.Status.ENCODING
    task.src_size = 2_500_000_000
    task.out_size = 610_000_000
    job.tasks = [task]
    power.prevent_sleep()

    # 等采样线程拿到真值（5 秒一轮，多等一会儿）
    # CPU/内存第一轮就有；GPU 要等 logger 那边采完（它 3 秒一轮），
    # 再等本线程下一轮（5 秒）才拿得到 —— 所以判据里必须带上 gpu。
    deadline = time.time() + 40
    while time.time() < deadline:
        app.root.update()
        app._tick()
        hw = app._hw or {}
        # 四个数值都拿到、且 CPU 明显不是"进程刚起/刚停"的 0，才截图
        if (hw.get("cpu") and hw.get("gpu") and hw.get("mem")
                and not hw.get("cpu", "0").startswith("0")
                and hw.get("mem") != "0M"):
            break
        time.sleep(0.4)
    print("  硬件采样:", app._hw)
    print("  当前文件行:", repr(app.lbl_current.cget("text")))
    shot(app.root, "bottom_running.png")

    # ---- 3) 操作提示临时顶掉硬件 ----
    app._set_status("已从列表去掉：G:\\Videos\\未分类（采样缓存保留，加回来不用重扫）")
    app._tick()
    shot(app.root, "bottom_hint.png")

    # ---- 4) 超长路径：中间省略，文件名一个不少 ----
    app._status_at = 0.0                      # 收回提示，让硬件条露出来
    app.lbl_status.configure(text="")
    task.src_path = (r"G:\Videos\folder-c"
                     r"\BDrip 1080p 内封字幕\第01-12话全"
                     r"\sample-06 中文字幕.mp4")
    app._tick()
    print("  超长路径行:", repr(app.lbl_current.cget("text")))
    shot(app.root, "bottom_longpath.png")

    # 先保证四个 ffmpeg **真的死了**再删产物：Windows 上进程没退出时
    # 文件还被锁着，os.remove 会失败。以前用 except 把失败吞了，
    # 结果每次跑完 _shots 里都留下 4 个 _hw_out*.mp4（踩过）。
    for p in procs:
        try:
            p.kill()
            p.wait(timeout=10)
        except Exception:
            pass
        procstat.untrack(p.pid)
    for p in procs:                       # 兜底：等到句柄真释放
        for _ in range(20):
            if p.poll() is not None:
                break
            time.sleep(0.25)
    power.allow_sleep()
    app.root.destroy()

    # 截图用的临时编码产物别留着（_shots 里只该有 png）
    left = []
    for f in os.listdir(SHOTS):
        if f.startswith("_hw_"):
            try:
                os.remove(os.path.join(SHOTS, f))
            except OSError as exc:        # 不许静默，留不下就报出来
                left.append(f"{f}（{exc}）")
    if os.path.exists(SRC):
        try:
            os.remove(SRC)
        except OSError as exc:
            left.append(f"{os.path.basename(SRC)}（{exc}）")
    if left:
        print("  ⚠ 临时产物没删干净：" + "、".join(left))
    return 0


if __name__ == "__main__":
    sys.exit(main())

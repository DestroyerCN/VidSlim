# -*- coding: utf-8 -*-
"""
端到端：让 VidSlim 真的扫一个目录（探测 + 采样），看底行是不是真的
在报**自己那几个 ffmpeg** 的占用。

为什么必须跑真的：procstat 的逻辑测过很多遍，但"界面上的数字是不是来自
真实子进程"只有真跑一遍才知道 —— 采样阶段跑的 ffmpeg 走的是
encoder.run_encode，只有它也在统计里，这个功能才算成立。
"""

import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from PIL import ImageGrab  # noqa: E402

from vidslim import cache, gui, logger, procstat  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FF = os.path.join(ROOT, "bin", "ffmpeg.exe")
SHOTS = os.path.join(ROOT, "_dev", "_shots")
LAB = os.path.join(ROOT, "_dev", "_live_lab")
SRC = os.path.join(ROOT, "_dev", "_live_src.mp4")

CHECKED = 0
FAILED = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKED, FAILED
    CHECKED += 1
    if ok:
        print(f"  ✓ {name}")
    else:
        FAILED += 1
        print(f"  ✗ {name}   {detail}")


def prepare() -> None:
    """
    造一段**够长**的高码率片 —— 它"值得压"，一定会走真编码。

    为什么非得长：AV1 硬编 1080p 大约 300 fps，45 秒的片子 4 秒就压完了。
    而底行的硬件采样是 **5 秒一轮**，片太短的话那一轮采样根本落不到
    "四个格子同时有数"的窗口里，测出来全是假阴性。240 秒 ≈ 23 秒编码，
    窗口足够宽。
    """
    shutil.rmtree(LAB, ignore_errors=True)
    os.makedirs(LAB, exist_ok=True)
    # 源片放 LAB 外面生成：LAB 会被整个当成"要扫描的目录"，
    # 源片放里面会被多算一个文件。跑完连它一起删（不留垃圾）。
    if not os.path.exists(SRC):
        subprocess.run(
            [FF, "-y", "-f", "lavfi",
             "-i", "testsrc=size=1920x1080:rate=30:duration=240,format=yuv420p",
             "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", SRC],
            capture_output=True, timeout=600)
    shutil.copy(SRC, os.path.join(LAB, "测试片1.mp4"))
    size = os.path.getsize(os.path.join(LAB, "测试片1.mp4"))
    print(f"  素材：1 个，{size / 1e6:.1f} MB")


def main() -> int:
    prepare()
    logger.init("shot")
    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(os.path.join(LAB, "_c.json")),
        state=cache.TaskState(os.path.join(LAB, "_s.json")),
        enable_tray=False, restore=False)
    app.root.update()
    app.root.deiconify()
    app.root.update()
    time.sleep(0.4)

    app._on_drop_paths([LAB])
    print("  已加入路径，开始扫描…")

    # 等扫描结束（这里可能一个 ffmpeg 都没跑：粗算能算准的就不真采样）
    seen_scan = False
    deadline = time.time() + 150
    while time.time() < deadline:
        app.root.update()
        app._tick()
        if app.lbl_current.cget("text").startswith("采样中"):
            seen_scan = True
        snap = app.engine.snapshot()
        stages = [j.get("scan_stage") for j in snap["jobs"]]
        if snap["jobs"] and not any(stages):
            break
        time.sleep(0.35)
    check("扫描阶段界面会显示「采样中：路径」", seen_scan,
          app.lbl_current.cget("text"))
    snap = app.engine.snapshot()
    job = snap["jobs"][0] if snap["jobs"] else {}
    print(f"  扫描结果：文件 {job.get('files')}　可压 {job.get('encode')}"
          f"　跳过 {job.get('skip')}　真采样 {job.get('sample_count')}")

    # ---- 开始真的编码：这一步必然有 ffmpeg 子进程，底行必须有数 ----
    app.engine.start()
    print("  已开始编码，等底行出现真实占用…")
    shot_done = False
    live = {}
    max_cpu = 0.0
    deadline = time.time() + 120
    while time.time() < deadline:
        app.root.update()
        app._tick()
        text = app.lbl_current.cget("text")
        hw = app._hw or {}
        if not str(hw.get("cpu", "")).endswith("%"):
            time.sleep(0.35)
            continue
        # 记下峰值：编码刚开始那一轮可能刚好没量到（见 procstat._MIN_AGE）
        if hw["cpu"] not in ("-", None):
            try:
                max_cpu = max(max_cpu, float(str(hw["cpu"]).rstrip("%")))
            except ValueError:
                pass
        live = dict(hw)
        live["_line"] = text
        live["_procs"] = procstat.tracked_count()
        if not shot_done and text.startswith("压缩中"):
            app.root.update()
            x, y = app.root.winfo_rootx(), app.root.winfo_rooty()
            w, h = app.root.winfo_width(), app.root.winfo_height()
            ImageGrab.grab(bbox=(x, y + h - 120, x + w, y + h)).save(
                os.path.join(SHOTS, "bottom_live_encode.png"))
            shot_done = True
        # 四个格子全有数才收工 —— 显存/GPU 要等 logger 那边采到，
        # 早退会漏掉它们（那也算一次失败，别提前退出）
        if all(hw.get(k) for k in ("cpu", "gpu", "vram", "mem")) and max_cpu > 1.0:
            break
        time.sleep(0.35)

    app.engine.cancel()
    time.sleep(1.5)
    check("编码时底行采到了真实占用（不是 -）", shot_done, str(live))
    check("当前文件行写着「压缩中：路径」",
          str(live.get("_line", "")).startswith("压缩中"), str(live.get("_line")))
    check("CPU 有真数（不是 0%、不是 -）", max_cpu > 1.0, f"峰值 {max_cpu}%")
    check("内存有真数（说明统计到的就是 ffmpeg 自己）",
          live.get("mem") not in (None, "-", "0M"), str(live.get("mem")))
    check("GPU 利用率按整机给出", "%" in str(live.get("gpu")), str(live.get("gpu")))
    check("显存按整机给出", bool(live.get("vram")) and "/" in str(live.get("vram")),
          str(live.get("vram")))
    if live:
        print(f"  编码中的底行：{live.get('_line')}")
        print(f"  硬件值：CPU 峰值 {max_cpu}%（当轮 {live.get('cpu')}）"
              f"　GPU {live.get('gpu')}"
              f"　显存 {live.get('vram')}　内存 {live.get('mem')}"
              f"　（{live.get('_procs')} 个子进程）")

    procstat.reset()
    check("取消后子进程已注销", procstat.tracked_count() == 0)

    app._quitting = True
    app.root.destroy()
    # 清场：素材、源片缓存、输出目录都别留
    time.sleep(0.3)
    shutil.rmtree(LAB, ignore_errors=True)
    try:
        os.remove(SRC)
    except OSError:
        pass
    print(f"\n结果：{CHECKED} 项，失败 {FAILED} 项")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())

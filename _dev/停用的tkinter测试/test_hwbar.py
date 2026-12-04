# -*- coding: utf-8 -*-
"""
底行改造的回归测试：硬件占用条 + 当前文件行 + 防休眠文案。

重点盯两条容易退化的：
  1. **宽度恒定** —— 数值从 3% 跳到 100%，格子的左右边界一个像素都不能动。
     这条靠"数值右对齐到算死的坐标"保证，谁改成居中/左对齐就会挂。
  2. **只统计自己起的 ffmpeg** —— 拿真子进程跑一遍，确认 PID 登记、
     CPU 差值、注销都работа（不是编出来的数）。
"""

import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import tkinter as tk  # noqa: E402

from vidslim import cache, engine, gui, power, procstat  # noqa: E402

CHECKED = 0
FAILED = 0
FFMPEG = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "bin", "ffmpeg.exe")


def check(name: str, ok: bool, detail: str = "") -> bool:
    global CHECKED, FAILED
    CHECKED += 1
    if ok:
        print(f"  ✓ {name}")
    else:
        FAILED += 1
        print(f"  ✗ {name}   {detail}")
    return bool(ok)


def bbox_right(canvas: tk.Canvas, item: int) -> int:
    box = canvas.bbox(item)
    return box[2] if box else -1


def main() -> int:
    tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_hw")
    os.makedirs(tmp, exist_ok=True)

    root = tk.Tk()
    root.geometry("780x120")
    root.update()
    bar = gui.HardwareBar(root)
    bar.pack(side="left", fill="x", expand=True)
    root.update()

    print("\n[A] 宽度恒定：数值位数变化时，格子边界纹丝不动")
    bar.set_values({"enc": "7%", "dec": "2%", "io": "3.1 MB/s", "speed": "1.2x"})
    root.update()
    small = {k: (bbox_right(bar, item), bar.bbox(item)[0])
             for k, item in bar._items.items()}
    bar.set_values({"enc": "100%", "dec": "86%", "io": "128.4 MB/s",
                    "speed": "12.3x"})
    root.update()
    big = {k: (bbox_right(bar, item), bar.bbox(item)[0])
           for k, item in bar._items.items()}
    for key in small:
        check(f"{key} 格右端不动", small[key][0] == big[key][0],
              f"{small[key][0]} → {big[key][0]}")
    labels = [int(bar.coords(i)[0]) for i in bar._labels]
    check("标签左端也不动", len(set(labels)) == len(labels) and labels[0] == 0,
          str(labels))
    check("标签位置整体靠左、互不重叠",
          all(labels[i] < labels[i + 1] for i in range(len(labels) - 1)),
          str(labels))

    print("\n[B] 空闲 / 有值 / 只有部分数据")
    bar.set_values(None)
    root.update()
    texts = [bar.itemcget(i, "text") for i in bar._items.values()]
    colors = [bar.itemcget(i, "fill") for i in bar._items.values()]
    check("空闲时四个值都是 -", texts == ["-"] * 4, str(texts))
    check("空闲时是灰字", all(c == gui.FG_DIM for c in colors), str(colors))
    bar.set_values({"enc": "37%"})
    root.update()
    got = [bar.itemcget(i, "text") for i in bar._items.values()]
    check("只给 NVENC 时其余仍是 -", got == ["37%", "-", "-", "-"], str(got))
    check("有值的格子是亮字",
          bar.itemcget(bar._items["enc"], "fill") == gui.FG)

    print("\n[C] 操作提示覆盖硬件条")
    long_hint = ("已从列表去掉：" + "G:\\一个很长很长很长很长很长的路径\\" * 6
                 + "（采样缓存保留，加回来不用重扫）")
    bar.show_hint(long_hint)
    root.update()
    hidden = [bar.itemcget(i, "state") for i in bar._items.values()]
    check("提示出现时硬件值被藏起来", all(s == "hidden" for s in hidden),
          str(hidden))
    check("提示项是可见的", bar.itemcget(bar._hint, "state") == "normal")
    shown = bar.itemcget(bar._hint, "text")
    check("超长提示确实被截了（否则这下面是空跑）", len(shown) < len(long_hint),
          f"{len(shown)} vs {len(long_hint)}")
    check("超长提示被截断到画布宽度内",
          bar._font.measure(shown) <= bar.winfo_width(),
          f"{bar._font.measure(shown)} > {bar.winfo_width()}")
    check("截断后带省略号", shown.endswith("…"), shown[-12:])
    bar.show_hint("")
    root.update()
    check("收回提示后硬件恢复可见",
          all(bar.itemcget(i, "state") == "normal"
              for i in bar._items.values()))
    check("收回后提示文字也清空",
          bar.itemcget(bar._hint, "text") == "")

    print("\n[D] 路径中间省略（按像素，不按字符数）")
    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(os.path.join(tmp, "c.json")),
        state=cache.TaskState(os.path.join(tmp, "s.json")),
        enable_tray=False, restore=False)
    app.root.update()
    app._fit_path("x", 100)          # 触发字体懒加载
    font = app._path_font
    long_path = (r"G:\Videos\folder-c\剧场版\未分类"
                 r"\这是一个非常长的文件夹名字用来测试\sample-06 中文字幕.mp4")
    short_path = r"G:\a\b.mp4"
    check("短路径原样返回", app._fit_path(short_path, 620) == short_path)
    for avail in (620, 480, 360, 260, 180, 120, 60):
        got = app._fit_path(long_path, avail)
        check(f"avail={avail} 不超宽", font.measure(got) <= avail,
              f"{font.measure(got)}px → {got[-24:]}")
    wide = app._fit_path(long_path, 620)
    narrow = app._fit_path(long_path, 300)
    check("长路径被省略时保留文件名",
          os.path.basename(wide) in narrow, narrow)
    check("省略号出现在中间（不是尾部截断）",
          "…" in narrow and not narrow.endswith("…"), narrow)
    check("窄到极限时退化成尾部截断",
          app._fit_path(long_path, 80).endswith("…"))

    print("\n[E] 只统计自己起的子进程（跑真 ffmpeg）")
    # 这里刻意用 ffmpeg 而不是 python 子进程：某些受限环境（CI 沙箱）里
    # python 子进程的 CPU 时间恒为 0（把 python -c 起出来是 4.8MB 的"僵尸"
    # 状态），测出来全是假阴性。而本工具真正要统计的就是 ffmpeg —— 用它测
    # 既真实又稳。
    procstat.reset()
    check("清空后是 0 个", procstat.tracked_count() == 0)
    ff = FFMPEG
    if not os.path.exists(ff):
        check("找得到 bin\\ffmpeg.exe（没它这段没法测）", False, ff)
    else:
        procs = []
        for i in range(2):
            p = subprocess.Popen(
                [ff, "-y", "-f", "lavfi",
                 "-i", "testsrc=size=1280x720:rate=30", "-t", "40",
                 "-c:v", "libx264", "-preset", "veryslow", "-crf", "12",
                 os.path.join(tmp, f"_hw_test{i}.mp4")],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            procstat.track(p.pid)
            procs.append(p)
        check("登记了 2 个 PID", procstat.tracked_count() == 2)
        young = procstat.sample()
        check("刚起不到 1 秒的进程不报 0.0%（宁可不报）",
              young["count"] == 0 and young["cpu"] == 0.0, str(young))
        check("但年轻进程的内存照样算（工作集随时准）",
              young["mem_mb"] > 0, str(young["mem_mb"]))
        time.sleep(1.5)
        first = procstat.sample()
        check("刚起的进程第一轮就有数（走创建时间兜底）",
              first["cpu"] is not None and first["count"] == 2, str(first))
        time.sleep(5.0)
        second = procstat.sample()
        check("差值法给出的 CPU 在合理区间",
              0.0 <= second["cpu"] <= 1600.0, str(second["cpu"]))
        check("两个 ffmpeg 都在烧 CPU（>1%）", second["cpu"] > 1.0,
              str(second["cpu"]))
        check("内存合计算进来了", second["mem_mb"] > 0, str(second["mem_mb"]))
        check("总占用不会超过核数上限",
              second["cpu"] <= 100.0 * (os.cpu_count() or 1),
              str(second["cpu"]))
        for p in procs:
            p.kill()
            p.wait(timeout=5)
            procstat.untrack(p.pid)
        gone = procstat.sample()
        check("注销后不再统计",
              gone["count"] == 0 and procstat.tracked_count() == 0, str(gone))

    print("\n[F] 底行整合（跑一遍真 tick）")
    check("刷新间隔是 5 秒（用户定的）", gui.HW_SAMPLE_SECONDS == 5.0,
          str(gui.HW_SAMPLE_SECONDS))
    check("提示停留 5 秒", gui.HINT_SECONDS == 5.0)
    check("防休眠两句话等长",
          app.root.tk.call("font", "measure",
                           (gui.FONT_FAMILY, gui.UI_FONT_SMALL_SIZE),
                           "● 已阻止睡眠")
          == app.root.tk.call("font", "measure",
                              (gui.FONT_FAMILY, gui.UI_FONT_SMALL_SIZE),
                              "● 当前空闲中"))

    # 造一个"正在采样"的 job，让底行判定为忙
    job = engine.FolderJob(path=r"G:\Videos\folder-b")
    job.scan_stage = "采样"
    job.scan_current = r"G:\Videos\folder-b\sample-06 中文字幕.mp4"
    app.engine.jobs = [job]
    app._hw = {"enc": "66%", "dec": "6%", "io": "12.0 MB/s", "speed": "4.1x"}
    app._tick()
    app.root.update()
    check("忙的时候硬件值上屏",
          bar_texts(app.hw) == ["66%", "6%", "12.0 MB/s", "4.1x"],
          str(bar_texts(app.hw)))
    check("当前文件行写着「采样中：完整路径」",
          app.lbl_current.cget("text").startswith("采样中：")
          and "sample-06" in app.lbl_current.cget("text"),
          app.lbl_current.cget("text"))

    # 只测 _fit_path 会漏掉「压缩中：」这 5 个字的宽 —— 预算没扣它的话，
    # 拼出来的整行会长出 55px，Tk 直接把尾巴裁掉（尾巴正好是文件名）。
    job.scan_current = (r"G:\Videos\folder-c\剧场版\未分类"
                        + r"\这是一个非常长的文件夹名字用来测试" * 4
                        + r"\sample-06 中文字幕.mp4")
    app._tick()
    app.root.update()
    line = app.lbl_current.cget("text")
    budget = app._line2.winfo_width() - 110 - 8
    check("整行（含前缀）不超宽，不会被裁",
          app._text_px(line) <= budget,
          f"{app._text_px(line)}px > {budget}px：{line}")
    check("长路径时文件名仍完整保留",
          line.endswith("sample-06 中文字幕.mp4") and "…" in line, line)
    check("空闲时右侧是灰色「● 当前空闲中」",
          app.lbl_sleep.cget("text") == "● 当前空闲中"
          and app.lbl_sleep.cget("fg") == gui.FG_DIM,
          app.lbl_sleep.cget("text"))
    power.prevent_sleep()
    app._tick()
    app.root.update()
    check("防休眠生效时变绿「● 已阻止睡眠」",
          app.lbl_sleep.cget("text") == "● 已阻止睡眠"
          and app.lbl_sleep.cget("fg") == gui.FG_GOOD,
          app.lbl_sleep.cget("text"))
    power.allow_sleep()

    app._set_status("已从列表去掉：某路径")
    app._tick()
    app.root.update()
    check("有提示时硬件被顶掉",
          app.hw.itemcget(app.hw._items["enc"], "state") == "hidden")
    app._status_at = time.monotonic() - (gui.HINT_SECONDS + 1)
    app._tick()
    app.root.update()
    check("提示过期后自动让位给硬件",
          app.hw.itemcget(app.hw._items["enc"], "state") == "normal"
          and app.lbl_status["text"] == "",
          app.lbl_status["text"])

    app.engine.jobs = []
    app._hw = None
    app._tick()
    app.root.update()
    check("没有任务时硬件显示 -",
          bar_texts(app.hw) == ["-"] * 4, str(bar_texts(app.hw)))
    check("当前文件行清空", app.lbl_current.cget("text") == "")

    app._quitting = True
    app.root.destroy()
    root.destroy()

    # 自己扫尾：跑完不留 mp4 / json（这类残留最容易越攒越多）
    shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n结果：{CHECKED} 项，失败 {FAILED} 项")
    return 1 if FAILED else 0


def bar_texts(bar) -> list:
    return [bar.itemcget(i, "text") for i in bar._items.values()]


if __name__ == "__main__":
    sys.exit(main())

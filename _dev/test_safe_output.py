# -*- coding: utf-8 -*-
"""
「只有确认成功才给正式文件名」回归（2026-11-27 用户提的风险）。

用户的习惯：把 vsOutput 里的成品整批剪切回源目录**覆盖**同名源文件。
如果留下"同名、有体积、播不了"的文件，这一覆盖就会永久毁掉原片。
实测证据：关机中断的 4 个文件只有 ftyp+mdat、没有 moov。

本测试验三件事：
  A. is_playable_video 的判据（大小/时长/分辨率/可解析）
  B. _place_output：校验不过 → 正式名不出现，临时文件被清掉
  C. 源文件本身坏了 → 兜底复制也不给正式名

用法：python _dev/test_safe_output.py
"""

import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache as cm, config, encoder, engine, presets  # noqa: E402
from vidslim import runtime, verify  # noqa: E402

PASS = 0
FAIL = 0
WORK = tempfile.mkdtemp(prefix="vslim_safe_")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FFMPEG = os.path.join(ROOT, "bin", "ffmpeg.exe")

# 失败详情改到临时目录：本测试**故意**放坏源，不重定向的话
# 会往用户真实的 logs\failures 里写假失败。
from vidslim import logger as _log  # noqa: E402
_log.FAILURE_DIR = os.path.join(WORK, "failures")


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f"　{detail}" if detail else ""))


def make_good(path: str, seconds: int = 2) -> bool:
    """生成一个正常可播放的 mp4。"""
    r = subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=25:duration={seconds}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", path],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    return r.returncode == 0 and os.path.isfile(path) and os.path.getsize(path) > 0


def make_broken_like_shutdown(path: str) -> None:
    """
    造一个"关机中断"形态的文件：ftyp + mdat，没有 moov。

    这正是用户那 4 个文件的样子 —— 有体积、文件名正常、但播不了。
    """
    with open(path, "wb") as fh:
        fh.write(b"\x00\x00\x00\x1cftypisom\x00\x00\x02\x00isomiso2mp41")
        fh.write(b"\x00\x00\x00\x01mdat")
        fh.write(b"\x00" * 4096)          # 假装有很多"视频数据"


try:
    os.makedirs(WORK, exist_ok=True)

    # ------------------------------------------------------------------
    print("\n[A] 可播放判据")
    # ------------------------------------------------------------------
    good = os.path.join(WORK, "good.mp4")
    check("能造出正常视频（测试前提）", make_good(good))

    broken = os.path.join(WORK, "broken.mp4")
    make_broken_like_shutdown(broken)
    check("关机形态的文件确实有体积", os.path.getsize(broken) > 1000,
          str(os.path.getsize(broken)))

    ok, why = verify.is_playable_video(good)
    check("正常视频判为可播放", ok, why)
    ok, why = verify.is_playable_video(broken)
    check("没有 moov 的判为不可播放", not ok, why)
    check("给出的原因能看懂", bool(why) and "无效" not in why[:2], why)

    empty = os.path.join(WORK, "empty.mp4")
    open(empty, "wb").close()
    ok, why = verify.is_playable_video(empty)
    check("空文件判为不可播放", not ok, why)

    missing = os.path.join(WORK, "nope.mp4")
    ok, _ = verify.is_playable_video(missing)
    check("不存在的文件判为不可播放", not ok)

    # ------------------------------------------------------------------
    print("\n[B] _place_output：确认成功才给正式名")
    # ------------------------------------------------------------------
    eng = engine.Engine(
        sample_cache=cm.SampleCache(os.path.join(WORK, "c.json")),
        state=cm.TaskState(os.path.join(WORK, "s.json")),
        rule_store=presets.RuleStore(os.path.join(WORK, "r.json")),
        runtime_store=runtime.RuntimeStore(os.path.join(WORK, "rt.json")))

    dst = os.path.join(WORK, "out", "成品.mp4")
    os.makedirs(os.path.dirname(dst), exist_ok=True)

    # 1) 写入成功且能播 → 给正式名
    ok, size, err = eng._place_output(
        good, dst, lambda t: eng._copy_to(good, t))
    check("正常产物拿到正式名", ok and os.path.isfile(dst), err)
    check("正式名内容可播放", verify.is_playable_video(dst)[0])
    check("临时文件已消失",
          not os.path.exists(encoder.temp_output_path(dst)))

    # 2) 写入成功但不可播放 → 正式名不能出现
    dst2 = os.path.join(WORK, "out", "坏的.mp4")
    ok, size, err = eng._place_output(
        broken, dst2, lambda t: eng._copy_to(broken, t))
    check("坏产物不拿正式名", not ok, err)
    check("磁盘上没有正式名文件", not os.path.exists(dst2), dst2)
    check("临时文件也被清掉（不留垃圾）",
          not os.path.exists(encoder.temp_output_path(dst2)))

    # 3) writer 自己报错 → 同样不给正式名
    dst3 = os.path.join(WORK, "out", "写失败.mp4")

    def boom(tmp):
        with open(tmp, "wb") as fh:
            fh.write(b"x" * 100)
        return False, 0, "写入失败"

    ok, _, err = eng._place_output(good, dst3, boom)
    check("writer 报错不拿正式名", not ok and not os.path.exists(dst3))

    # 4) 已取消 → 不给正式名
    import threading
    dst4 = os.path.join(WORK, "out", "取消.mp4")
    evt = threading.Event()
    evt.set()
    ok, _, err = eng._place_output(
        good, dst4, lambda t: eng._copy_to(good, t), cancel_evt=evt)
    check("已取消不拿正式名", not ok and not os.path.exists(dst4))

    # ------------------------------------------------------------------
    print("\n[C] 失败一律不产出文件（不管源文件好坏）")
    # ------------------------------------------------------------------
    job_dir = os.path.join(WORK, "job")
    out_dir = os.path.join(job_dir, config.OUTPUT_DIR_NAME)
    os.makedirs(out_dir, exist_ok=True)
    src_broken = os.path.join(job_dir, "坏源.mp4")
    make_broken_like_shutdown(src_broken)

    t = engine.FileTask(src_path=src_broken, folder=job_dir, out_dir=out_dir,
                        info=None, src_size=os.path.getsize(src_broken))
    t.out_path = os.path.join(out_dir, "坏源.mp4")
    t.plan = None
    eng._fail(t, "编码　退出码 1", stage="encode")

    check("失败任务状态是 FAILED",
          t.status == engine.Status.FAILED, str(t.status))
    check("坏源：输出目录里没有正式名",
          not os.path.exists(os.path.join(out_dir, "坏源.mp4")),
          str(os.listdir(out_dir)))
    check("坏源：也没有临时名残留",
          not any(n.startswith(encoder.TEMP_PREFIX)
                  for n in os.listdir(out_dir)), str(os.listdir(out_dir)))
    check("坏源：out_written 保持 False", not getattr(t, "out_written", False))
    check("坏源：提示里写了失败原因", bool(t.note), t.note)

    # 源文件正常、但压缩失败 → 同样不产出文件（2026-11-27 用户定的）
    src_good = os.path.join(job_dir, "好源.mp4")
    make_good(src_good)
    t2 = engine.FileTask(src_path=src_good, folder=job_dir, out_dir=out_dir,
                         info=None, src_size=os.path.getsize(src_good))
    t2.out_path = os.path.join(out_dir, "好源.mp4")
    t2.plan = None
    eng._fail(t2, "编码　退出码 1", stage="encode")
    check("好源：失败也不产出文件",
          not os.path.exists(os.path.join(out_dir, "好源.mp4")),
          str(os.listdir(out_dir)))
    check("好源：out_written 保持 False", not getattr(t2, "out_written", False))
    check("好源：输出目录整体为空",
          os.listdir(out_dir) == [], str(os.listdir(out_dir)))
    check("好源：源文件本身没被动过",
          os.path.isfile(src_good) and os.path.getsize(src_good) > 0)

finally:
    shutil.rmtree(WORK, ignore_errors=True)

print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)

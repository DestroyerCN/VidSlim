"""
生成测试素材到 _dev/fixtures/。

为什么要有这个脚本：fixtures 是 7 个短视频（共 16MB），
不便放进 git（对象会永久留在历史里）。换一台机器克隆下来
只跑 `python _dev/make_fixtures.py` 就能补齐，不用手动拷。

七个素材各覆盖一种边界，改之前先看清每个是干什么的：

  f_already_slim.mp4   已经很小（低码率），用来验证"压不动就跳过"
  f_cover_mp4.mp4      带内嵌封面（封面是单独一路视频流）
  f_cover_mkv.mkv      MKV 容器 + 封面，验证容器差异
  f_interlaced.ts      隔行扫描 + TS 容器
  f_nonsquare.avi      非方形像素（SAR≠1），验证显示宽高比
  f_rotate90.mp4       带旋转元数据（手机竖拍），验证自动转正
  f_surround.mkv       5.1 声道，验证音频降混

用法：python _dev/make_fixtures.py
已有文件不会覆盖，除非加 --force。
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "fixtures")


def ff(args):
    """调 ffmpeg，失败就抛，别静默跳过。"""
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"] + args
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg 失败：\n" + (r.stderr or "")[-800:])


def _find_ffmpeg():
    sys.path.insert(0, os.path.dirname(HERE))
    from vidslim import config
    if not os.path.isfile(config.FFMPEG):
        raise SystemExit(
            "找不到 ffmpeg：%s\n"
            "先把 ffmpeg 放到 <项目>/bin/ 下（或装进系统 PATH）再跑。" % config.FFMPEG)
    return config.FFMPEG


FFMPEG = None

# 通用视频源：6 秒 30fps 测试图，自带运动和时间码，肉眼能看出有没有卡帧
def _src(w=1280, h=720, fps=30, sec=6):
    return ["-f", "lavfi", "-i",
            "testsrc2=size=%dx%d:rate=%d:duration=%d" % (w, h, fps, sec)]


def _make_cover(path):
    """画一张 320x240 的封面图，给两个带封面的素材用。"""
    ff(["-f", "lavfi", "-i", "color=c=red:s=320x240:d=1",
        "-frames:v", "1", path])


def _audio(sec=6, layout="stereo"):
    return ["-f", "lavfi", "-i",
            "sine=frequency=440:duration=%d" % sec if layout == "stereo"
            else "aevalsrc=sin(440*2*PI*t)|sin(554*2*PI*t)|sin(659*2*PI*t)"
                 "|sin(880*2*PI*t)|sin(1108*2*PI*t)|sin(1318*2*PI*t):d=%d" % sec]


def make_all(force=False):
    os.makedirs(OUT, exist_ok=True)
    jobs = []

    # 1. 已经很小：低码率 + 低分辨率，压缩后省不下多少
    jobs.append(("f_already_slim.mp4",
                 _src(1280, 720) + _audio() + [
                     "-c:v", "libx264", "-preset", "veryslow", "-crf", "40",
                     "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart"]))

    # 2 / 3. 带封面。封面先单独画成图片再嵌进去 ——
    # 直接拿 lavfi 的 color 当第二路视频，时长和帧率跟主画面不一致时
    # ffmpeg 会报 "Stream map '' matches no streams"，先落成图最稳。
    cover = os.path.join(OUT, "_cover.jpg")
    _make_cover(cover)

    # 输入顺序：0=画面源、1=封面图、2=音频。
    # 音频必须排在封面之后，否则 -map 1:v 会指到音频流上。
    jobs.append(("f_cover_mp4.mp4",
                 _src() + ["-i", cover] + _audio() + [
                     "-map", "0:v", "-map", "1:v", "-map", "2:a",
                     "-c:v:0", "libx264", "-crf", "18",
                     "-c:v:1", "mjpeg",
                     "-disposition:v:1", "attached_pic",
                     "-c:a", "aac", "-b:a", "128k", "-shortest"]))

    jobs.append(("f_cover_mkv.mkv",
                 _src() + ["-i", cover] + _audio() + [
                     "-map", "0:v", "-map", "1:v", "-map", "2:a",
                     "-c:v:0", "libx264", "-crf", "18",
                     "-c:v:1", "mjpeg",
                     "-disposition:v:1", "attached_pic",
                     "-c:a", "aac", "-shortest"]))

    # 4. 隔行扫描 + TS 容器：老电视素材的典型形态
    jobs.append(("f_interlaced.ts",
                 _src(720, 576, 25) + _audio() + [
                     "-vf", "tinterlace=interleave_top",
                     "-c:v", "libx264", "-crf", "20", "-flags", "+ildct+ilme",
                     "-c:a", "aac"]))

    # 5. 非方形像素：SAR 显示时会横向拉伸，验证宽高比换算
    jobs.append(("f_nonsquare.avi",
                 _src(720, 480, 25) + _audio() + [
                     "-vf", "setsar=16/15",
                     "-c:v", "libx264", "-crf", "20", "-c:a", "aac"]))

    # 6. 旋转元数据：手机竖拍常见，播放时应当自动转正
    jobs.append(("f_rotate90.mp4",
                 _src() + _audio() + [
                     "-c:v", "libx264", "-crf", "18", "-c:a", "aac",
                     "-metadata:s:v", "rotate=90"]))

    # 7. 5.1 声道：验证音频降混成双声道
    jobs.append(("f_surround.mkv",
                 _src() + [
                     "-f", "lavfi", "-i",
                     "aevalsrc=sin(440*2*PI*t)|sin(554*2*PI*t)|sin(659*2*PI*t)"
                     "|sin(880*2*PI*t)|sin(1108*2*PI*t)|sin(1318*2*PI*t):d=6:c=5.1",
                     "-map", "0:v", "-map", "1:a",
                     "-c:v", "libx264", "-crf", "18",
                     "-c:a", "aac", "-ac", "6", "-shortest"]))

    made = skipped = 0
    for name, args in jobs:
        dest = os.path.join(OUT, name)
        if os.path.exists(dest) and not force:
            print("  跳过（已存在）%s" % name)
            skipped += 1
            continue
        print("  生成 %s ..." % name, end="", flush=True)
        ff(args + [dest])
        size = os.path.getsize(dest) / 1024
        print(" %.0f KB" % size)
        made += 1

    print()
    print("完成：新生成 %d 个，跳过 %d 个" % (made, skipped))
    total = sum(os.path.getsize(os.path.join(OUT, f))
                for f in os.listdir(OUT)) / 1048576
    print("fixtures 共 %.1f MB" % total)
    return 0


def main():
    global FFMPEG
    if "--force" in sys.argv:
        force = True
    else:
        force = False
    try:
        FFMPEG = _find_ffmpeg()
    except SystemExit as exc:
        print(exc)
        return 1
    return make_all(force)


if __name__ == "__main__":
    sys.exit(main())

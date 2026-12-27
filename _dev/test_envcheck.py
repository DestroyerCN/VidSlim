# -*- coding: utf-8 -*-
"""环境检查模块的回归测试（2026-12-27）。

覆盖：
  · check() 返回结构完整、有 i18n 键
  · 「移除安装文件」只删 ffmpeg.exe / ffprobe.exe，不动 bin/ 下其它文件
    —— 用户 2026-12-27 明确要求：删整个 bin/ 等于把用户自己的东西也删了
  · _collect_exes 能在 gyan 那种打包结构里找到两个 exe
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from _dev._tutil import Result  # noqa: E402
from vidslim import config, envcheck  # noqa: E402


def main():
    r = Result("test_envcheck")

    # ---- check() 结构 ----
    res = envcheck.check()
    keys = [it["key"] for it in res["items"]]
    for want in ("webview2", "ffmpeg", "ffprobe", "encoders_hw",
                 "encoders_sw", "filters", "mov_text"):
        r.ok(f"items 含 {want}", want in keys)
    r.ok("items 非空", bool(res["items"]))
    if res["items"]:
        r.ok("首项含 label_key", bool(res["items"][0].get("label_key")))
    r.ok("返回含 download 块", isinstance(res.get("download"), dict))

    # ---- 选项 B：移除只清安装残留，不碰 bin 里的依赖本体 ----
    import glob as _glob
    tmp = tempfile.mkdtemp(prefix="vidslim-envtest-")
    old_bin = config.BIN_DIR
    try:
        config.BIN_DIR = tmp
        # 模拟「依赖已装好」：bin/ 下有 exe，且用户还放了别的文件
        for name in ("ffmpeg.exe", "ffprobe.exe", "keep_me.txt"):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as fh:
                fh.write("x")
        rm = envcheck.remove_installed_files()
        r.ok("移除返回 ok", bool(rm.get("ok")))
        r.ok("ffmpeg.exe 必须还在（依赖本体不能删）",
             os.path.exists(os.path.join(tmp, "ffmpeg.exe")))
        r.ok("ffprobe.exe 必须还在",
             os.path.exists(os.path.join(tmp, "ffprobe.exe")))
        r.ok("keep_me.txt 还在", os.path.exists(os.path.join(tmp, "keep_me.txt")))
    finally:
        config.BIN_DIR = old_bin
        shutil.rmtree(tmp, ignore_errors=True)

    # 残留目录（vidslim-dl-*）能被清掉，且不影响 bin
    left = tempfile.mkdtemp(prefix="vidslim-dl-test-")
    try:
        with open(os.path.join(left, "ffmpeg.7z"), "w", encoding="utf-8") as fh:
            fh.write("x")
        r.ok("残留目录存在时 has_install_leftover = True",
             envcheck.has_install_leftover())
        rm2 = envcheck.remove_installed_files()
        r.ok("残留清理 ok", bool(rm2.get("ok")))
        r.ok("残留目录已删", not os.path.exists(left))
    finally:
        shutil.rmtree(left, ignore_errors=True)

    # ---- 解压后找 exe（gyan 结构）----
    tmp2 = tempfile.mkdtemp(prefix="vidslim-envtest2-")
    try:
        d = os.path.join(tmp2, "ffmpeg-9.1-full_build", "bin")
        os.makedirs(d)
        for name in ("ffmpeg.exe", "ffprobe.exe", "README.txt"):
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write("x")
        found = envcheck._collect_exes(tmp2)
        names = sorted(n for _src, n in found)
        r.ok("找到 ffmpeg.exe", "ffmpeg.exe" in names)
        r.ok("找到 ffprobe.exe", "ffprobe.exe" in names)
        r.ok("不把 README 算进来", "README.txt" not in names)
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())

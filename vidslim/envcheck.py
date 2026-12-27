# -*- coding: utf-8 -*-
"""
运行环境检查 + 依赖下载引导。

「界面已经能打开」之后的环境问题都归这里：
  · ffmpeg / ffprobe 是否可执行
  · 编码器 / 滤镜 / 字幕能力是否齐全（影响哪些功能）
  · 一键下载安装（到 <程序目录>/bin/）与移除安装文件

设计约束（2026-12-27 定）：
  · 检测结果给界面逐项显示，缺什么、影响什么、怎么补
  · 下载只走 Python 后端（urllib），前端只负责点按钮与看进度
  · 「移除安装文件」只删 ffmpeg.exe / ffprobe.exe 两个文件，不动 bin/ 里
    其它东西 —— bin/ 是用户的，删目录等于删依赖
  · 不引入额外网络依赖：只用标准库 urllib；解压用 py7zr（已随包）
"""

import hashlib
import os
import shutil
import tempfile
import subprocess
import threading
import time
import traceback
import urllib.request
from typing import Any, Dict, List, Optional

from . import config
from . import ffmpeg as ffmpeg_mod
from . import logger

# --------------------------------------------------------------------------
# 检查项
# --------------------------------------------------------------------------

# 硬件编码器候选（与 encoder.ENCODER_CANDIDATES 同源，但这里只做「有没有」）
_HW_CODECS = (
    "av1_nvenc", "av1_amf", "av1_qsv",
    "hevc_nvenc", "hevc_amf", "hevc_qsv",
    "h264_nvenc", "h264_amf", "h264_qsv",
)
_SW_CODECS = ("libsvtav1", "libx265", "libx264")
_FILTERS = ("libvmaf", "scale", "bwdif")


def _run_version(path: str) -> str:
    """跑 `-version`，成功返回首行；失败返回空串。"""
    try:
        proc = subprocess.run([path, "-version"], capture_output=True,
                              timeout=20, creationflags=_NO_WINDOW)
        if proc.returncode != 0:
            return ""
        out = ffmpeg_mod.decode_output(proc.stdout or b"")
        return (out.splitlines()[0].strip() if out.strip() else "OK")
    except Exception:
        return ""


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _ffmpeg_output(args: List[str]) -> str:
    """跑一条 ffmpeg 子命令，返回 stdout；失败返回空串。"""
    try:
        proc = subprocess.run([config.FFMPEG] + args, capture_output=True,
                              timeout=30, creationflags=_NO_WINDOW)
        return ffmpeg_mod.decode_output(proc.stdout or b"")
    except Exception:
        return ""


def detect_webview2() -> str:
    """已安装的 WebView2 运行时版本号；找不到返回空串（从 web_app 转发）。"""
    try:
        from . import web_app
        return web_app.detect_webview2()
    except Exception:
        return ""


def check() -> Dict[str, Any]:
    """一次性检查所有环境项，返回给界面显示的结构。

    每项给 label_key / detail_key（i18n 键）+ detail_args（占位符参数），
    前端用 t() 按当前语言翻译；label / detail 仍保留中文兜底
    （i18n 缺键时直接显示，不至于空白）。

    返回：
      {
        "ok": bool,
        "items": [
          {"key": "ffmpeg", "label_key": "...", "label": "ffmpeg / ffprobe",
           "ok": bool, "detail_key": "...", "detail": "...",
           "detail_args": {...}, "level": "fatal"|"warn"}, ...
        ],
        "ffmpeg_installed": bool,
        "download": {...},
      }
    """
    items: List[Dict[str, Any]] = []

    # 1. WebView2 运行时（只报状态；缺了界面根本打不开）
    wv = detect_webview2()
    items.append({
        "key": "webview2",
        "label_key": "web.settings.env.item.webview2",
        "label": "WebView2 运行时",
        "ok": bool(wv),
        "detail_key": "" if wv else "web.settings.env.d.not_installed",
        "detail": wv if wv else "未安装",
        "detail_args": {},
        "level": "fatal",
    })

    # 2. ffmpeg / ffprobe
    ffm = _run_version(config.FFMPEG)
    ffp = _run_version(config.FFPROBE)
    items.append({
        "key": "ffmpeg",
        "label_key": "web.settings.env.item.ffmpeg",
        "label": "ffmpeg",
        "ok": bool(ffm),
        "detail_key": "" if ffm else "web.settings.env.d.missing",
        "detail": ffm if ffm else "未找到",
        "detail_args": {},
        "level": "fatal",
    })
    items.append({
        "key": "ffprobe",
        "label_key": "web.settings.env.item.ffprobe",
        "label": "ffprobe",
        "ok": bool(ffp),
        "detail_key": "" if ffp else "web.settings.env.d.missing",
        "detail": ffp if ffp else "未找到",
        "detail_args": {},
        "level": "fatal",
    })

    encoders = ""
    filters = ""
    if ffm:
        encoders = _ffmpeg_output(["-hide_banner", "-encoders"])
        filters = _ffmpeg_output(["-hide_banner", "-filters"])

    # 3. 编码器（缺 = 警告；只要有一个软件兜底，至少能压）
    hw_present = [c for c in _HW_CODECS if c in encoders]
    sw_present = [c for c in _SW_CODECS if c in encoders]
    items.append({
        "key": "encoders_hw",
        "label_key": "web.settings.env.item.encoders_hw",
        "label": "硬件编码器",
        "ok": bool(hw_present),
        "detail_key": "" if hw_present else "web.settings.env.d.missing_hw",
        "detail": ", ".join(hw_present) if hw_present else "未找到（将使用软件编码）",
        "detail_args": {},
        "level": "warn",
    })
    items.append({
        "key": "encoders_sw",
        "label_key": "web.settings.env.item.encoders_sw",
        "label": "软件编码器",
        "ok": bool(sw_present),
        "detail_key": "" if sw_present else "web.settings.env.d.missing",
        "detail": ", ".join(sw_present) if sw_present else "未找到",
        "detail_args": {},
        "level": "warn",
    })

    # 4. 滤镜（libvmaf 影响画质校验；scale / bwdif 影响缩放与去隔行）
    missing_flt = [f for f in _FILTERS if f not in filters]
    items.append({
        "key": "filters",
        "label_key": "web.settings.env.item.filters",
        "label": "滤镜（画质校验等）",
        "ok": not missing_flt,
        "detail_key": ("web.settings.env.d.all_ok" if not missing_flt
                       else "web.settings.env.d.missing_filters"),
        "detail": ("全部可用" if not missing_flt
                   else "缺少：" + ", ".join(missing_flt)),
        "detail_args": {"list": ", ".join(missing_flt)} if missing_flt else {},
        "level": "warn",
    })

    # 5. 字幕编码器
    mt = "mov_text" in encoders
    items.append({
        "key": "mov_text",
        "label_key": "web.settings.env.item.mov_text",
        "label": "字幕（mov_text）",
        "ok": mt,
        "detail_key": "web.settings.env.d.ok" if mt else "web.settings.env.d.missing",
        "detail": "已内置" if mt else "未找到",
        "detail_args": {},
        "level": "warn",
    })

    installed = _bin_exe_state()
    fatal_ok = all(it["ok"] for it in items if it["level"] == "fatal")
    return {
        "ok": fatal_ok,
        "items": items,
        "ffmpeg_installed": installed,
        # 有没有可清理的安装残留（决定「移除安装文件」按钮是否可用）
        "has_leftover": has_install_leftover(),
        "download": dict(_DOWNLOAD),
    }


def _bin_exe_state() -> bool:
    """bin/ 下是否两个 exe 都在（我们装的 / 用户放的都算）。"""
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        if not os.path.isfile(os.path.join(config.BIN_DIR, name)):
            return False
    return True


# --------------------------------------------------------------------------
# 下载与安装
# --------------------------------------------------------------------------

# 下载进度状态（单线程写、界面线程读；dict 读多写少，GIL 下够用）
_DOWNLOAD: Dict[str, Any] = {
    "active": False,
    "got": 0,
    "total": 0,
    "state": "idle",     # idle / downloading / extracting / done / error
    "message": "",
}
_DL_LOCK = threading.Lock()
_DL_THREAD: Optional[threading.Thread] = None


def download_state() -> Dict[str, Any]:
    return dict(_DOWNLOAD)


def install_async() -> Dict[str, Any]:
    """开始后台下载 + 解压 + 安装。立刻返回；进度看 download_state()。"""
    global _DL_THREAD
    with _DL_LOCK:
        if _DL_THREAD and _DL_THREAD.is_alive():
            return {"ok": True, "started": False, "active": True}
        _DOWNLOAD.update({"active": True, "got": 0, "total": 0,
                          "state": "downloading", "message": ""})
        _DL_THREAD = threading.Thread(target=_install_worker,
                                      name="vidslim-env-dl", daemon=True)
        _DL_THREAD.start()
    return {"ok": True, "started": True, "active": True}


def _install_worker() -> None:
    """下载 gyan full 7z → 解压 → 拷两个 exe 到 bin/ → 清理临时文件。"""
    import tempfile
    work = tempfile.mkdtemp(prefix="vidslim-dl-")
    archive = os.path.join(work, "ffmpeg.7z")
    extract_dir = os.path.join(work, "x")
    try:
        _DOWNLOAD["state"] = "downloading"
        _download_file(config.FFMPEG_DOWNLOAD_URL, archive)
        _DOWNLOAD["state"] = "extracting"
        _extract_7z(archive, extract_dir)
        copied = _collect_exes(extract_dir)
        if not copied:
            raise RuntimeError("压缩包里没有找到 ffmpeg.exe / ffprobe.exe")
        os.makedirs(config.BIN_DIR, exist_ok=True)
        for src, name in copied:
            dst = os.path.join(config.BIN_DIR, name)
            shutil.copy2(src, dst)
        # config 的路径在 import 时算好了，装完必须重算，否则还是旧值
        refresh_paths()
        _DOWNLOAD.update({"state": "done", "active": False,
                          "message": ""})
        logger.event("ffmpeg installed", names=",".join(n for _, n in copied))
    except Exception as exc:
        msg = str(exc) or type(exc).__name__
        logger.warn("ffmpeg 下载安装失败：" + msg)
        _DOWNLOAD.update({"state": "error", "active": False,
                          "message": msg[:200]})
    finally:
        try:
            shutil.rmtree(work, ignore_errors=True)
        except Exception:
            pass


def _download_file(url: str, dst: str) -> None:
    """流式下载到 dst，边下边更新 _DOWNLOAD 进度。"""
    req = urllib.request.Request(url, headers={"User-Agent": "VidSlim"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        _DOWNLOAD["total"] = total
        got = 0
        with open(dst, "wb") as fh:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                got += len(chunk)
                _DOWNLOAD["got"] = got
    _DOWNLOAD["got"] = got
    if total and got < total:
        raise RuntimeError("下载不完整：%d / %d" % (got, total))


def _extract_7z(archive: str, out_dir: str) -> None:
    """用 py7zr 解压 7z 到 out_dir。"""
    import py7zr
    os.makedirs(out_dir, exist_ok=True)
    with py7zr.SevenZipFile(archive, mode="r") as z:
        z.extractall(path=out_dir)


def _collect_exes(root: str) -> List[tuple]:
    """在解压目录里找 ffmpeg.exe / ffprobe.exe，返回 [(路径, 文件名), ...]。

    gyan 的 7z 结构是 ffmpeg-<ver>-full_build/bin/ffmpeg.exe，
    所以递归找，取最浅的那个（避免命中带调试符号的副本）。
    """
    found: Dict[str, tuple] = {}
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            low = f.lower()
            if low in ("ffmpeg.exe", "ffprobe.exe") and low not in found:
                found[low] = (os.path.join(dirpath, f), f)
    return list(found.values())


# --------------------------------------------------------------------------
# 安装残留（2026-12-27 用户定：选项 B）
# --------------------------------------------------------------------------
# 「移除安装文件」只清安装过程留下的临时文件（下载的 7z、解压中间产物），
# **绝不碰 bin/ 下的 ffmpeg.exe / ffprobe.exe** —— 那是依赖本体，删了软件
# 就不能压缩了。
# 只有走过 VidSlim 自己的下载安装才会留下残留（下载中途失败 / 程序崩溃时
# 临时目录还在）；用户自己把 ffmpeg 放到 bin/ 的，没有残留 -> 按钮不可用。

def _install_tmp_root() -> str:
    return os.path.join(tempfile.gettempdir(), "vidslim-dl-")


def _leftover_dirs() -> List[str]:
    """列出残留的安装临时目录（vidslim-dl-*）。"""
    import glob as _glob
    try:
        return [d for d in _glob.glob(os.path.join(
            tempfile.gettempdir(), "vidslim-dl-*")) if os.path.isdir(d)]
    except Exception:
        return []


def has_install_leftover() -> bool:
    """是否存在可清理的安装残留（决定「移除安装文件」按钮是否可用）。"""
    return bool(_leftover_dirs())


def remove_installed_files() -> Dict[str, Any]:
    """清理安装残留（选项 B）：只删临时目录里的下载包/解压产物。

    不删 bin/ffmpeg.exe、bin/ffprobe.exe：那是依赖本体，不是安装包。
    返回 removed 为删掉的路径列表。

    下载进行中（_DOWNLOAD.active）不删 —— 那个临时目录正被下载线程用着，
    删了会把下载搞坏。界面在下载中也会禁用这个按钮，这里再兜一道。
    """
    if _DOWNLOAD.get("active"):
        return {"ok": False, "removed": [], "failed": ["正在下载，稍后再试"]}
    removed: List[str] = []
    failed: List[str] = []
    for d in _leftover_dirs():
        try:
            shutil.rmtree(d, ignore_errors=False)
            removed.append(os.path.basename(d))
        except OSError as exc:
            failed.append("%s: %s" % (os.path.basename(d), exc))
    if removed:
        logger.event("install leftovers removed", names=",".join(removed))
    return {"ok": not failed, "removed": removed, "failed": failed}


def refresh_paths() -> None:
    """安装完成后刷新 config 里的 FFMPEG / FFPROBE 路径。

    config 的路径在 import 时就算好了 —— 下载安装完 bin/ 里有了新文件，
    但 config.FFMPEG 还指着旧值（可能是 PATH 里的 ffmpeg 或裸文件名），
    所以要重算一次。只改 config 模块的两个变量。
    """
    config.FFMPEG = config._resolve_binary("ffmpeg")
    config.FFPROBE = config._resolve_binary("ffprobe")

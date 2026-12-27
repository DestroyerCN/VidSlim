# -*- coding: utf-8 -*-
"""
问题上报用的诊断包。

用户反馈问题时，常见障碍有两个：不清楚需要提供哪些信息，以及提供的信息不完整。
因此本功能不要求用户自行挑选内容 —— 点击一次即可生成 zip 并保存至桌面，
用户将该文件拖放至反馈渠道即可。

**本模块最关键的约定是包里包含与不包含的内容**：

包含：
  · session.log      运行记录（含版本、编码器、关键事件）
  · stderr.log       底层报错，程序异常退出时的主要线索
  · heartbeat.json   最近一次心跳，用于判断程序是正常退出还是被强制终止
  · crash_*.log      最近几次异常退出的归档
  · 环境摘要         系统版本、显卡、Python 版本、程序版本

不包含：
  · 素材路径、文件名 —— 属于用户隐私，仅统计数量，不记录名称
  · 缓存与配置全文 —— 体积较大且含路径，仅提取与压缩无关的少数项
  · 任何账号、密钥 —— 本程序本身不保存这些信息；此处明确列出是为了防止后续新增

**包生成于桌面**（`~/Desktop`），文件名带时间戳，用户发送后可自行删除。
若桌面被 OneDrive 重定向，则通过 `DesktopPath()` 获取真实桌面路径。
"""

import datetime
import os
import platform
import sys
import zipfile
from typing import Any, Dict, List, Optional

from . import config, logger

# 单个日志文件超过这个大小就只取尾部，避免包里塞进几十兆
MAX_LOG_BYTES = 512 * 1024

# 闪退归档最多带上最近几个
MAX_CRASH_FILES = 5


def _desktop_dir() -> str:
    """
    取桌面路径。

    优先用 Windows 的 Known Folder 接口 —— 它认得 OneDrive 重定向后的真实桌面。
    取不到就退回 `~/Desktop`，再不行退回用户主目录（至少是个能写的地方）。
    """
    try:
        import ctypes
        from ctypes import wintypes

        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        # CSIDL_DESKTOPDIRECTORY = 0x0010
        hr = ctypes.windll.shell32.SHGetFolderPathW(
            None, 0x0010, None, 0, buf)
        if hr == 0 and buf.value and os.path.isdir(buf.value):
            return buf.value
    except Exception:
        pass

    home = os.path.expanduser("~")
    for cand in (os.path.join(home, "Desktop"),
                 os.path.join(home, "OneDrive", "Desktop")):
        if os.path.isdir(cand):
            return cand
    return home


def _read_tail(path: str, limit: int = MAX_LOG_BYTES) -> bytes:
    """读文件尾部，超长只保留最后 limit 字节。"""
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        if size > limit:
            fh.seek(size - limit)
            data = fh.read()
            # 截断处可能落在多字节字符中间，丢掉第一行
            nl = data.find(b"\n")
            if nl > 0:
                data = data[nl + 1:]
            return b"[... \xe5\x89\x8d\xe6\xae\xb5\xe5\xb7\xb2\xe7\x9c\x81\xe7\x95\xa5 ...]\n" + data
        return fh.read()


def environment_summary() -> Dict[str, Any]:
    """
    环境摘要：用户不必自己描述机器，这里直接取。

    只取会影响压缩结果的项 —— 显卡、驱动、系统版本。不取用户名、计算机名。
    """
    from . import __version__

    info: Dict[str, Any] = {
        "version": __version__,
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "arch": platform.machine(),
    }

    try:
        from . import gpu
        cap = gpu.detect() or {}
        if cap.get("name"):
            info["gpu"] = cap.get("name")
            info["gpu_caps"] = {
                k: bool(cap.get(k)) for k in ("av1", "hevc", "h264") if k in cap
            }
            info["gpu_reason"] = cap.get("reason", "")
    except Exception:
        pass

    try:
        info["encoder"] = config.ACTIVE_ENCODER
    except Exception:
        pass

    return info


def _format_summary(info: Dict[str, Any]) -> str:
    """把摘要排成人能读的样子，用户手打时也能照着抄。"""
    lines = [
        "VidSlim 问题反馈",
        "=" * 40,
        "",
        "版本　　%s" % info.get("version", "-"),
        "系统　　%s" % info.get("os", "-"),
        "架构　　%s" % info.get("arch", "-"),
        "Python　%s" % info.get("python", "-"),
        "编码器　%s" % info.get("encoder", "-"),
    ]

    if info.get("gpu"):
        caps = info.get("gpu_caps") or {}
        able = "、".join(k.upper() for k, v in caps.items() if v) or "无"
        lines.append("显卡　　%s" % info["gpu"])
        lines.append("硬编能力　%s" % able)

    lines += [
        "",
        "请在这行下面描述遇到的问题：",
        "-" * 40,
        "",
        "",
        "",
        "请附上压缩时用的画质档位与源文件的大致情况（分辨率、编码格式）。",
    ]
    return "\n".join(lines)


def build_package(note: str = "") -> Dict[str, Any]:
    """
    打一个诊断包到桌面，返回路径。

    参数 note 是用户填的描述，会写成 report.txt 放进包里 ——
    用户忘了在聊天里说，我们也能从包里看到。
    """
    info = environment_summary()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = "VidSlim-反馈-%s.zip" % stamp
    dest = os.path.join(_desktop_dir(), name)

    log_dir = logger.LOG_DIR
    included: List[str] = []

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        # 1. 用户描述
        text = _format_summary(info)
        if note.strip():
            text = text.replace(
                "请在这行下面描述遇到的问题：\n" + "-" * 40 + "\n\n\n",
                "用户描述：\n" + "-" * 40 + "\n" + note.strip() + "\n")
        zf.writestr("report.txt",
                    text.encode("utf-8-sig"))  # BOM：Windows 记事本才不会乱码
        included.append("report.txt")

        # 2. 固定几个日志
        for fname in ("session.log", "stderr.log", "heartbeat.json"):
            path = os.path.join(log_dir, fname)
            if not os.path.isfile(path):
                continue
            try:
                zf.writestr(fname, _read_tail(path))
                included.append(fname)
            except OSError:
                pass

        # 3. 最近的闪退归档
        try:
            crashes = sorted(
                (f for f in os.listdir(log_dir)
                 if f.startswith("crash_") and f.endswith(".log")),
                key=lambda f: os.path.getmtime(os.path.join(log_dir, f)),
                reverse=True)[:MAX_CRASH_FILES]
            for fname in crashes:
                try:
                    zf.writestr("crash/" + fname,
                                _read_tail(os.path.join(log_dir, fname)))
                    included.append("crash/" + fname)
                except OSError:
                    pass
        except OSError:
            pass

    size = os.path.getsize(dest)
    return {
        "ok": True,
        "path": dest,
        "name": name,
        "size": size,
        "included": included,
    }


def copy_summary_text(note: str = "") -> str:
    """
    纯文字版摘要，给"一键复制"用。

    有些用户宁愿粘贴到聊天窗口也不愿传文件，这条路径成本最低。
    不含日志正文，只有环境信息 + 用户描述。
    """
    text = _format_summary(environment_summary())
    if note.strip():
        text = text.replace(
            "请在这行下面描述遇到的问题：\n" + "-" * 40 + "\n\n\n",
            "用户描述：\n" + "-" * 40 + "\n" + note.strip() + "\n")
    return text

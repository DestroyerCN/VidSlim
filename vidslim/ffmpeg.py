# -*- coding: utf-8 -*-
"""
ffmpeg / ffprobe 的底层调用封装。

要点：
  - 全程使用参数数组（列表）传参，绝不拼 shell 字符串
    —— 文件名里有空格、括号、& 、中文等都能正确处理
  - 打包成 --noconsole 的 exe 后，调用子进程会弹出黑窗口，
    必须用 CREATE_NO_WINDOW 抑制
  - 统一 UTF-8 解码，避免中文路径乱码
"""

import json
import os
import subprocess
import sys
import threading
from typing import Any, Dict, List, Optional, Sequence

from . import config, procstat

# Windows 下隐藏子进程控制台窗口
# （打包成 --noconsole 的 exe 后，不设这个会为每次 ffmpeg 调用弹出黑窗口）
_NO_WINDOW = 0
if os.name == "nt":
    _NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

# 供其它模块使用
NO_WINDOW = _NO_WINDOW


class FFmpegError(RuntimeError):
    """ffmpeg / ffprobe 调用失败。"""

    def __init__(self, message: str, cmd: Optional[Sequence[str]] = None,
                 returncode: Optional[int] = None, stderr: str = ""):
        super().__init__(message)
        self.cmd = list(cmd) if cmd else []
        self.returncode = returncode
        self.stderr = stderr


def _decode(raw: bytes) -> str:
    """稳健解码子进程输出（ffmpeg 在中文 Windows 上可能输出 GBK）。"""
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def decode_output(raw: bytes) -> str:
    """公开别名：稳健解码子进程输出。"""
    return _decode(raw)


def run(
    args: Sequence[str],
    timeout: Optional[float] = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    """
    执行一条命令，返回 CompletedProcess（stdout/stderr 已是 str）。

    args 第一项必须是可执行文件路径，其余为参数。
    """
    proc = subprocess.run(
        list(args),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
        timeout=timeout,
    )
    out = _decode(proc.stdout or b"")
    err = _decode(proc.stderr or b"")
    result = subprocess.CompletedProcess(list(args), proc.returncode, out, err)

    if check and proc.returncode != 0:
        raise FFmpegError(
            f"命令执行失败（退出码 {proc.returncode}）",
            cmd=args, returncode=proc.returncode, stderr=err.strip()[-2000:],
        )
    return result


# --------------------------------------------------------------------------
# ffprobe
# --------------------------------------------------------------------------

def ffprobe_json(path: str, extra_args: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """对文件跑 ffprobe，返回解析后的 JSON。文件不可读时抛 FFmpegError。"""
    args: List[str] = [
        config.FFPROBE,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
    ]
    if extra_args:
        args.extend(extra_args)
    args.append(path)

    try:
        res = run(args, timeout=120)
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(f"ffprobe 超时：{os.path.basename(path)}") from exc

    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        raise FFmpegError(
            f"ffprobe 返回不是合法 JSON：{os.path.basename(path)}",
            cmd=args, stderr=res.stdout[:500],
        ) from exc


# --------------------------------------------------------------------------
# ffmpeg 执行（支持中止）
# --------------------------------------------------------------------------

class FFmpegProcess:
    """
    一个可中止的 ffmpeg 进程。

    用于需要"立即终止"的场景（退出程序时）。正常的暂停不需要杀进程
    —— 让当前任务跑完再停，避免产生损坏文件。
    """

    def __init__(self, args: Sequence[str]):
        self.args = list(args)
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._cancelled = False

    def run(self, timeout: Optional[float] = None) -> subprocess.CompletedProcess:
        """同步执行直到结束。被 cancel() 中断时抛 FFmpegError。"""
        with self._lock:
            if self._cancelled:
                raise FFmpegError("任务已被取消")
            self._proc = subprocess.Popen(
                self.args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                creationflags=_NO_WINDOW,
            )
            proc = self._proc

        # 登记 PID：底部硬件占用只算本程序自己起的 ffmpeg / ffprobe
        procstat.track(proc.pid)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise FFmpegError("ffmpeg 执行超时", cmd=self.args)
        finally:
            procstat.untrack(proc.pid)

        with self._lock:
            self._proc = None
            cancelled = self._cancelled

        if cancelled:
            raise FFmpegError("任务已被取消", cmd=self.args,
                              returncode=proc.returncode)
        if proc.returncode != 0:
            raise FFmpegError(
                f"ffmpeg 执行失败（退出码 {proc.returncode}）",
                cmd=self.args, returncode=proc.returncode,
                stderr=_decode(err or b"").strip()[-2000:],
            )
        return subprocess.CompletedProcess(
            self.args, proc.returncode, _decode(out or b""), _decode(err or b"")
        )

    def cancel(self) -> None:
        """立即终止进程（会产生不完整输出，调用方负责清理）。"""
        with self._lock:
            self._cancelled = True
            proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    @property
    def cancelled(self) -> bool:
        with self._lock:
            return self._cancelled


# --------------------------------------------------------------------------
# 自检
# --------------------------------------------------------------------------

def self_check() -> Dict[str, Any]:
    """
    环境自检：确认 ffmpeg / ffprobe 可用、AV1 与 HEVC 硬件编码器可用、VMAF 滤镜可用。

    返回 {'ok': bool, 'details': {项目: (是否通过, 说明)}}
    """
    details: Dict[str, Any] = {}

    def record(key: str, ok: bool, note: str) -> None:
        details[key] = {"ok": ok, "note": note}

    # 1. ffmpeg / ffprobe 可执行
    for name, binary in (("ffmpeg", config.FFMPEG), ("ffprobe", config.FFPROBE)):
        try:
            res = run([binary, "-version"], timeout=30)
            first = res.stdout.splitlines()[0] if res.stdout else ""
            record(name, True, first.strip() or "可用")
        except (FFmpegError, OSError, subprocess.TimeoutExpired) as exc:
            record(name, False, f"不可用：{exc}")

    # 2. 编码器清单
    encoders = ""
    try:
        res = run([config.FFMPEG, "-hide_banner", "-encoders"], timeout=30)
        encoders = res.stdout
    except (FFmpegError, OSError, subprocess.TimeoutExpired):
        pass

    for prof_name, prof in config.ENCODER_PROFILES.items():
        codec = prof["codec"]
        record(f"编码器 {prof_name} ({codec})", codec in encoders,
               "已内置" if codec in encoders else "未找到")

    # 3. 滤镜（VMAF、缩放）
    filters = ""
    try:
        res = run([config.FFMPEG, "-hide_banner", "-filters"], timeout=30)
        filters = res.stdout
    except (FFmpegError, OSError, subprocess.TimeoutExpired):
        pass
    for flt in ("libvmaf", "scale", "bwdif"):
        record(f"滤镜 {flt}", flt in filters,
               "已内置" if flt in filters else "未找到")

    # 4. 字幕编码器
    record("字幕 mov_text", "mov_text" in encoders,
           "已内置" if "mov_text" in encoders else "未找到")

    # 5. 硬件编码器实测（列表里有不等于真能跑）
    try:
        _probe_encode("av1_nvenc", "-cq", "40")
        record("AV1 硬件编码实测", True, "可正常编码")
    except (FFmpegError, OSError, subprocess.TimeoutExpired) as exc:
        note = str(exc)
        if hasattr(exc, "stderr") and getattr(exc, "stderr", ""):
            note = exc.stderr.splitlines()[-1] if exc.stderr.splitlines() else note
        record("AV1 硬件编码实测", False, note[:160])

    ok = all(v["ok"] for v in details.values())
    return {"ok": ok, "details": details}


def _probe_encode(codec: str, cq_flag: str, cq_value: str) -> None:
    """用 lavfi 合成源试编 2 秒，验证编码器真能跑。"""
    run([
        config.FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
        "-c:v", codec, cq_flag, cq_value, "-f", "null", "-",
    ], timeout=120)

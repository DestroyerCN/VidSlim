# -*- coding: utf-8 -*-
"""
全部任务完成后自动关机。

两个约束（2026-11-27 用户定的）：

1. **倒计时可取消**：触发前给 25 秒，期间随时取消。
2. **触发即复位**：真关过一次就把开关关掉，避免用户忘了、下次开机跑完
   一批静悄悄又关机。这个复位在"确认要关机"那一刻就写盘，不是等关机后 ——
   关机之后进程就没了，没机会再写。

退出流程复用主窗口的 `_shutdown()`，不另起一条路 —— 两条退出路径会让
进程与单实例守卫对不上（详见开发记录 §0 的重启双窗口条目）。

下次启动时若发现"上次是自动关机收尾的"，弹一次报告（只出现一次）。

用法（主窗口侧）：
    self._auto_off = AutoShutdown(self)
    ...
    self._auto_off.maybe_schedule(snapshot)   # 每次 tick 调，内部自己判重
"""

import os
import subprocess
import time
from typing import Any, Dict, Optional

from . import i18n, logger

# 倒计时秒数（用户定的 25 秒）
COUNTDOWN_SECONDS = 25

# 上一次是"自动关机收尾"的标记文件（重启后弹报告用）
MARKER_FILE = "auto_shutdown.json"


def _marker_path() -> str:
    """
    标记文件放 logs 下，和其它运行记录在一起。

    不放软件根目录：那里用户会当成"程序文件"，清理软件目录时容易连它一起删
    （删了只是不弹报告，没有副作用，可以接受）。
    """
    return os.path.join(logger.LOG_DIR, MARKER_FILE)


def _read_json(path: str) -> Dict[str, Any]:
    import json
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: str, data: Dict[str, Any]) -> bool:
    import json
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def write_marker(elapsed: float, count: int) -> bool:
    """
    记一笔"这次是自动关机收尾的"，下次启动弹一次报告。

    `elapsed` 是压缩时长（秒，已排除暂停），`count` 是这批处理了几个文件。
    写不进去也不影响关机 —— 报告是附加信息，不是必须的。
    """
    return _write_json(_marker_path(), {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed": round(float(elapsed), 1),
        "count": int(count),
        "acknowledged": False,
    })


def take_pending_report() -> Optional[Dict[str, Any]]:
    """
    取一份"待展示"的自动关机报告，**取完就删掉标记**。

    只出现一次：用户点确定之后就不再提。即使他直接杀进程，
    标记也已经被删了 —— 报告是告知，不是必须确认的事务。
    """
    path = _marker_path()
    data = _read_json(path)
    if not data or data.get("acknowledged"):
        return None
    try:
        os.remove(path)
    except OSError:
        pass
    return data


def shutdown_system(delay: int = 0) -> bool:
    """
    让 Windows 关机。

    用 `shutdown /s /t 0`：它走正常的关机流程（会通知各程序），
    比直接调 ExitWindowsEx 更规矩，也更容易被系统的"有程序阻止关机"
    保护拦下 —— 拦下比硬关安全。
    """
    try:
        subprocess.Popen(
            ["shutdown", "/s", "/t", str(max(0, int(delay)))],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        logger.event("system shutdown requested", delay=delay)
        return True
    except Exception as exc:
        logger.warn("shutdown command failed", error=str(exc)[:120])
        return False


class AutoShutdown:
    """
    盯着"这批跑完了没"，跑完就倒计时关机。

    状态机很浅：`armed`（等批次跑完）→ 跑完 → `counting`（倒计时）
    → 到点 → 关机。中途取消回到 `armed=False`。
    """

    def __init__(self, app) -> None:
        # 不 import gui：那边反过来要用本模块，形成环
        self._app = app
        self._armed = False          # 这一批跑完后要不要关机
        self._counting = False
        self._deadline = 0.0
        self._after_id = None
        self._was_running = False

    # ---- 对外 ----

    @property
    def counting(self) -> bool:
        """正在倒计时（主窗口据此把「全部暂停」变成「取消关机」）。"""
        return self._counting

    @property
    def enabled(self) -> bool:
        """开关现在是不是打开着。以配置为准（用户可能刚在设置里改过）。"""
        try:
            return bool(self._app.engine.run.auto_shutdown)
        except Exception:
            return False

    def cancel(self, why: str = "user") -> None:
        """取消倒计时（不关开关：用户可能只是这次不想关）。"""
        if not self._counting:
            return
        self._counting = False
        self._deadline = 0.0
        token, self._after_id = self._after_id, None
        if token:
            try:
                self._app.root.after_cancel(token)
            except Exception:
                pass
        try:
            logger.event("auto shutdown cancelled", by=why)
        except Exception:
            pass
        self._app._set_status(i18n.t("autoshutdown.cancelled"))
        self._refresh_hint()

    def maybe_schedule(self, snapshot: Dict[str, Any]) -> None:
        """
        每次界面刷新调一次。这里只在"真正跑完"的那一下触发一次。

        判据与「压缩完成」提示一致：上一帧在跑、这一帧不跑、没被取消、
        而且文件数齐了。否则暂停也会被当成"完成"。
        """
        running = bool(snapshot.get("running"))
        total = int(snapshot.get("total") or 0)
        finished = (total > 0
                    and (int(snapshot.get("done") or 0)
                         + int(snapshot.get("failed") or 0)) >= total)

        just_finished = bool(
            self._was_running and not running
            and not snapshot.get("cancelled") and finished)
        self._was_running = running

        if not just_finished:
            return
        if not self.enabled or self._counting:
            return
        self._begin_countdown(snapshot)

    def tick_text(self) -> str:
        """状态栏那一行文字（没在倒计时就返回空串）。"""
        if not self._counting:
            return ""
        left = max(0, int(round(self._deadline - time.monotonic())))
        return i18n.t("autoshutdown.counting", n=left)

    # ---- 内部 ----

    def _begin_countdown(self, snapshot: Dict[str, Any]) -> None:
        self._counting = True
        self._deadline = time.monotonic() + COUNTDOWN_SECONDS
        elapsed = float(snapshot.get("elapsed") or 0.0)
        count = int(snapshot.get("done") or 0) + int(snapshot.get("failed") or 0)
        self._pending = (elapsed, count)

        # 开关**立刻**复位并写盘：万一接下来关机被系统拦下、
        # 或者用户直接把进程杀了，下次开机也不会又关一次。
        try:
            self._app.engine.set_auto_shutdown(False)
        except Exception:
            pass
        try:
            logger.event("auto shutdown armed",
                         seconds=COUNTDOWN_SECONDS, elapsed=round(elapsed, 1))
        except Exception:
            pass

        self._app._set_status(i18n.t("autoshutdown.started",
                                     n=COUNTDOWN_SECONDS))
        self._tick()

    def _tick(self) -> None:
        if not self._counting:
            return
        left = self._deadline - time.monotonic()
        self._refresh_hint()
        if left > 0:
            self._after_id = self._app.root.after(250, self._tick)
            return
        self._counting = False
        self._after_id = None
        self._do_shutdown()

    def _refresh_hint(self) -> None:
        """倒计时提示交给界面自己画。

        原来这里有段 `from .gui import FG_WARN` 直接改 tkinter 控件的
        text/fg —— tkinter 版删掉后那行会 ImportError。
        现在改成调界面提供的钩子（若有），不存在的界面直接跳过。
        """
        text = self.tick_text()
        if not text:
            return
        hook = getattr(self._app, "show_autoshutdown_hint", None)
        if hook is None:
            return
        try:
            hook(text)
        except Exception:
            pass

    def _do_shutdown(self) -> None:
        """
        到点了：先写报告标记、再走统一退出流程、最后调系统关机。

        **顺序不能反**：`_shutdown()` 会把窗口销毁、单实例守卫释放，
        之后再想写文件就可能因为进程退出而中断。所以标记先落盘。
        """
        elapsed, count = getattr(self, "_pending", (0.0, 0))
        try:
            write_marker(elapsed, count)
        except Exception:
            pass

        try:
            self._app._set_status(i18n.t("autoshutdown.going"))
            self._app.root.update_idletasks()
        except Exception:
            pass

        # 复用统一退出流程（会 cancel 引擎、清临时文件、存进度）
        try:
            self._app._shutdown()
        except Exception:
            pass

        # 退出流程走完再请系统关机；进程可能马上就会消失
        shutdown_system()

# -*- coding: utf-8 -*-
"""
全部任务完成后自动关机。

两项约束（2026-11-27 确定）：

1. **倒计时可取消**：触发前提供 25 秒，期间可随时取消。
2. **触发即复位**：按确认关机后即关闭该开关，避免用户遗忘后下次开机又
   在无提示的情况下自动关机。复位在"确认要关机"时立即落盘，而非等到关机后 ——
   关机后进程已退出，没有再次写入的机会。

退出流程复用主窗口的 `_shutdown()`，不另建路径 —— 两条退出路径会使
进程状态与单实例守卫不一致（详见 CHANGELOG.md 附录 A0 的重启双窗口条目）。

下次启动时若发现"上次为自动关机收尾"，弹一次报告（仅出现一次）。

用法（界面侧）：
    self._auto_off = AutoShutdown(self)
    ...
    self._auto_off.maybe_schedule(snapshot)   # 每次刷新调用，内部自行判重

界面侧需提供的成员（均为可选，缺失时使用保守默认值）：
    engine.run.auto_shutdown      开关状态（读写都走引擎配置）
    engine.set_auto_shutdown(x)   关闭开关
    _shutdown_quietly()           执行正常退出流程（不弹窗）
    show_autoshutdown_hint(text)  将倒计时文字显示到界面

早期版本直接绑定 tkinter（`root.after` / `_set_status` / `lbl_progress`），
2026-12-05 切换为 WebView2 界面后改为上述回调，两套界面均可使用。
"""

import os
import subprocess
import threading
import time
from typing import Any, Dict, Optional

from . import i18n, logger

# 倒计时秒数（既定值 25 秒）
COUNTDOWN_SECONDS = 25

# 标记文件：记录上次为"自动关机收尾"（重启后用于提示报告）
MARKER_FILE = "auto_shutdown.json"


def _marker_path() -> str:
    """
    标记文件置于 logs 目录，与其他运行记录放在一起。

    不置于软件根目录：该位置会被用户视作"程序文件"，清理软件目录时容易被一并删除
    （删除后仅不再弹出报告，无其他副作用，可以接受）。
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
    取出一份"待展示"的自动关机报告，**取出后即删除标记**。

    仅出现一次：用户确认后不再提示。即使强制结束进程，
    标记也已被删除 —— 该报告仅用于告知，不是必须确认的事务。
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
        # 定时器线程自己会看到 _counting 变 False 然后退出，不用显式取消
        self._after_id = None
        try:
            logger.event("auto shutdown cancelled", by=why)
        except Exception:
            pass
        self._notify(i18n.t("autoshutdown.cancelled"))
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

    def shutdown_now(self, why: str = "user") -> None:
        """用户点击「立即关机」：跳过倒计时，直接执行关机流程。

        进入此分支说明浮窗已显示、用户已确认，
        因此不再二次确认 —— 该浮窗本身即为确认环节。
        """
        was_counting = self._counting
        self._counting = False
        self._after_id = None
        try:
            logger.event("auto shutdown now", by=why, from_countdown=was_counting)
        except Exception:
            pass
        self._do_shutdown()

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

        self._notify(i18n.t("autoshutdown.started", n=COUNTDOWN_SECONDS))
        # **必须起线程**：_tick 是个 while 循环，同步调会把调用方
        # （bridge 的推送循环）卡住 25 秒，期间界面完全不刷新。
        threading.Thread(target=self._tick, name="vidslim-countdown",
                         daemon=True).start()

    def _tick(self) -> None:
        """倒计时循环，跑在独立线程里。

        用线程而不是 `root.after`：WebView2 界面没有 tkinter 事件循环。
        每轮都重新读 `_counting`，`cancel()` 把它置 False 后下一轮自然退出。
        """
        while self._counting:
            left = self._deadline - time.monotonic()
            if left <= 0:
                self._counting = False
                self._after_id = None
                self._do_shutdown()
                return
            self._refresh_hint()
            # 把剩余时间一并推给界面（界面自己更新倒计时文字）
            self._push_state(left)
            time.sleep(0.25)
        self._after_id = None

    # ---- 界面回调（都做成可选，缺了就静默跳过）----

    def _notify(self, text: str) -> None:
        """在界面状态栏说一句话。"""
        hook = getattr(self._app, "show_status_line", None)
        if hook is None:
            return
        try:
            hook(text)
        except Exception:
            pass

    def _push_state(self, seconds_left: float) -> None:
        """把倒计时剩余秒数推给界面。"""
        hook = getattr(self._app, "show_autoshutdown_countdown", None)
        if hook is None:
            return
        try:
            hook(int(max(0, round(seconds_left))))
        except Exception:
            pass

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

        self._notify(i18n.t("autoshutdown.going"))
        self._push_state(0)

        # 复用统一退出流程（会 cancel 引擎、清临时文件、存进度）
        for name in ("_shutdown_quietly", "_shutdown"):
            fn = getattr(self._app, name, None)
            if fn is None:
                continue
            try:
                fn()
                break
            except Exception:
                pass

        # 退出流程走完再请系统关机；进程可能马上就会消失
        shutdown_system()

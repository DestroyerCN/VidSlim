"""
前端桥接层：把 Engine 的状态喂给 WebView2 里的界面，并接住界面发来的操作。

为什么单独一层
--------------
pywebview 的 js_api 对象里只能放"能被 JS 直接调"的方法，参数和返回值都要
能 JSON 序列化。把 Engine 直接暴露给 JS 会带来三个问题：
1. Engine 上有几十个方法，JS 能调到不该调的（如 cancel）
2. 返回值里有 dataclass / 浮点 NaN，JSON 化会失败
3. 线程：pywebview 的 JS 调用跑在它自己的线程里，碰 Engine 要小心

所以这里只暴露**一组窄接口**，并且把数据整理成纯 dict/list 再返回。

数据流
------
    引擎状态变化 ──► snapshot() ──► 整理 ──► JS: window.VS.onSnapshot(data)
    界面操作     ──► VS.xxx()  ──► Engine  ──► 立即回一份快照

刷新策略：引擎每次 on_change 都会触发，但界面不能跟着每次重绘（采样阶段
一秒能触发几十次）。所以用一个"合并推送"的定时器：收到变化只置脏标记，
由 UI 线程按固定间隔取一次。
"""

import ctypes
import json
import os
import threading
import time
import traceback
from typing import Any, Dict, List, Optional

from . import encoder as encoder_mod
from . import config
from . import engine as engine_mod
from . import hwstats
from . import i18n
from . import jobstore
from . import logger
from . import presets
from . import probe
from . import procstat
from . import report as report_mod

# 推送间隔。界面每秒刷 4 次足够顺滑，再快只会白烧 CPU。
_PUSH_INTERVAL = 0.25


def _num(value: Any, ndigits: int = 1) -> float:
    """转成 JSON 安全的数字（NaN / inf 都当 0）。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return 0.0
    if f != f or f in (float("inf"), float("-inf")):
        return 0.0
    return round(f, ndigits)


def _state_of(task_status: str) -> str:
    """
    后端 6 个状态 → 前端 5 种徽章。

    cancelled 归到 skip：用户主动取消不算失败，显示成"已跳过"比显示
    "失败"更符合事实。前端的 STATE_TEXT 里也没有 cancelled。
    """
    if task_status == engine_mod.Status.ENCODING:
        return "run"
    if task_status == engine_mod.Status.DONE:
        return "ok"
    if task_status == engine_mod.Status.SKIPPED:
        return "skip"
    if task_status == engine_mod.Status.CANCELLED:
        return "skip"
    if task_status == engine_mod.Status.FAILED:
        return "err"
    return "pending"


def _human_size(num_bytes: float) -> str:
    """字节 → "653.5 MB"。前端只负责显示，不做换算。"""
    if not num_bytes or num_bytes <= 0:
        return "—"
    mb = num_bytes / (1024 * 1024)
    if mb >= 10240:
        return f"{mb / 1024:.1f} GB"
    return f"{mb:.1f} MB"


def _human_duration(seconds: float) -> str:
    """秒 → "5:19"。超过一小时用 "1:02:03"。"""
    if not seconds or seconds <= 0:
        return "—"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _human_eta(seconds: float) -> str:
    """"1 分 12 秒" / "23 秒" / "—"。"""
    if not seconds or seconds <= 0:
        return "—"
    total = int(round(seconds))
    if total < 60:
        return f"{total} 秒"
    m, s = divmod(total, 60)
    if m < 60:
        return f"{m} 分 {s} 秒" if s else f"{m} 分"
    h, m = divmod(m, 60)
    return f"{h} 小时 {m} 分"


# 规则页允许改的字段。不在表里的字段界面上没有入口，也不该被写。
# 刻意排除：preset / tune（固定项）、no_upscale / fps_mode（永远不变）、
# coarse（粗算判定，属工程调优）。
_RULE_EDITABLE = {
    "name",
    "encoder", "encoder_mode",
    "quality", "custom_cq_av1", "custom_cq_hevc", "custom_cq_h264",
    "short_side", "fps_cap",
    "audio_bitrate", "audio_channels", "subtitle",
    "skip_factor", "min_saving", "skip_action",
    "sample_clips", "sample_duration", "sample_positions", "sample_custom",
    "sample_preset", "custom_clips", "custom_positions",
    "vmaf_every", "retries",
    "output_mode", "output_dir",
}


def _split_custom_sample(rule):
    """属于「自定义」那一份的点数/点位，以及是否已存档。

    规律：sample_custom=True 时 sample_* 就是自定义那份（与存档同步）；
    在预设下 sample_* 是预设点位，自定义那份在 custom_clips / custom_positions。
    存档为空表示从未自定义过，调用方以当前点数与点位为起点。
    """
    if bool(rule.sample_custom):
        return int(rule.sample_clips), [float(p) for p in (rule.sample_positions or [])], True
    clips = int(getattr(rule, "custom_clips", 0) or 0)
    pos = [float(p) for p in (getattr(rule, "custom_positions", None) or [])]
    if pos:
        return clips, pos, True
    return int(rule.sample_clips), [float(p) for p in (rule.sample_positions or [])], False


def _save_custom_sample(rule) -> None:
    """把当前点数/点位存进自定义存档（切去预设前调用）。

    已在预设下且已有存档时不动存档 —— 存档是「自定义自己的」，预设不覆盖它。
    """
    if bool(rule.sample_custom):
        rule.custom_clips = int(rule.sample_clips)
        rule.custom_positions = [float(p) for p in (rule.sample_positions or [])]
        return
    clips = int(getattr(rule, "custom_clips", 0) or 0)
    pos = getattr(rule, "custom_positions", None) or []
    if pos:
        return
    rule.custom_clips = int(rule.sample_clips)
    rule.custom_positions = [float(p) for p in (rule.sample_positions or [])]


def _apply_custom_sample(rule) -> None:
    """把自定义存档写回规则（切回自定义时调用）；没有存档则沿用当前。"""
    clips = int(getattr(rule, "custom_clips", 0) or 0)
    pos = [float(p) for p in (getattr(rule, "custom_positions", None) or [])]
    if pos:
        rule.sample_clips = clips if clips >= 1 else len(pos)
        rule.sample_positions = list(pos)
    rule.sample_custom = True


class Bridge:
    """界面与引擎之间的唯一通道。"""

    # 编辑中规则的"磁盘原值"快照，用来判断保存按钮该不该亮。
    # 用户把值改回去之后应该熄灭 —— 光比较"上一次的值"做不到这一点。
    _saved_snapshot: Dict[str, str] = {}

    def __init__(self, engine: engine_mod.Engine,
                 autoshutdown: Any = None) -> None:
        self.engine = engine
        self._autoshutdown = autoshutdown
        self._window = None
        # 主窗口句柄。attach_window 里填，这里是兜底初值 ——
        # win_toggle_max / win_is_maximized 会用到，不能等到那时才存在。
        self._win_hwnd = 0
        self._dirty = threading.Event()
        self._stop = threading.Event()
        self._pusher: Optional[threading.Thread] = None

        # 勾选状态不再单独维护一份：统一存在 QueueTask.checked 里，
        # 前端、统计条、刷新都读同一个字段（以前两套并存出过不一致）。

        # 底行硬件占用。空闲时一次都不采 —— 每采一次要起 nvidia-smi 和
        # 读进程表，空闲时白烧 CPU，而界面那时候本来就显示 "-"。
        self._hw: Optional[Dict[str, Any]] = None
        self._hw_thread: Optional[threading.Thread] = None

        engine.on_change = self._mark_dirty

    @property
    def hw_stats(self):
        """硬件统计实例归属引擎（批次收尾要落盘），这里只是转发。"""
        return self.engine.hw_stats

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def attach(self, window) -> None:
        self._window = window

    def start_push(self) -> None:
        """起一个线程，按固定间隔把快照推给界面。"""
        if self._pusher and self._pusher.is_alive():
            return
        self._stop.clear()
        self._pusher = threading.Thread(target=self._push_loop,
                                        name="vidslim-push", daemon=True)
        self._pusher.start()
        self._hw_thread = threading.Thread(target=self._hw_loop,
                                           name="vidslim-hw", daemon=True)
        self._hw_thread.start()

    def stop_push(self) -> None:
        self._stop.set()

    def _mark_dirty(self) -> None:
        self._dirty.set()

    def _push_loop(self) -> None:
        while not self._stop.is_set():
            if self._dirty.wait(timeout=_PUSH_INTERVAL):
                self._dirty.clear()
                self.push_now()
            # 也要按间隔推一次：进度条 / 耗时是连续变化的，不一定触发 on_change
            time.sleep(_PUSH_INTERVAL)

    def _eval_js(self, code: str) -> None:
        if not self._window:
            return
        try:
            self._window.evaluate_js(code)
        except Exception:
            # 窗口正在关闭时 evaluate_js 会抛，属正常，不刷日志
            pass

    def _hw_loop(self) -> None:
        """硬件占用采样：跑任务时每 5 秒一次，空闲不采。"""
        last = 0.0
        while not self._stop.is_set():
            time.sleep(1.0)
            try:
                raw = self.engine.snapshot()
                busy = bool(raw.get("running")) or any(
                    j.get("scan_stage") for j in raw.get("jobs") or [])
                if not busy:
                    if self._hw is not None:
                        self._hw = None
                        self._mark_dirty()
                    last = 0.0
                    continue
                now = time.monotonic()
                if now - last < 5.0:
                    continue
                last = now

                s = procstat.sample()
                gpu = (logger.res_snapshot() or {}).get("gpu") or {}
                io_w = s.get("io_write")
                speed = float(raw.get("avg_speed") or 0.0) or float(
                    raw.get("current_speed") or 0.0)

                # 四项与 tkinter 版底行一致：NVENC / NVDEC / 磁盘写 / 倍速。
                # 取不到就给 "—"，不要给 0% —— 0% 会被读成"在跑但没效率"，
                # 实际含义是"这一轮没在编码"（换文件、收尾、采样滞后）。
                self._hw = {
                    "enc": self._pct(gpu.get("enc")),
                    "dec": self._pct(gpu.get("dec")),
                    "io": (f"{io_w:.1f} MB/s" if io_w is not None
                           and s.get("count") else "—"),
                    "speed": (f"{speed:.1f}x" if speed > 0 else "—"),
                }
                # 同一份采样喂给报告统计（峰值/谷值/平均）。
                # 传**原始数值**不传格式化字符串：统计要算 min/max，
                # "12%" 这种带单位的字符串没法比大小。
                # 拿不到的项传 None，add() 会跳过而不是记 0 —
                # 记 0 会把谷值拉到底（首轮写入速率就是这样）。
                # at = 距批次起点的秒数（排除暂停）；折线图的横轴靠它
                # 折算成进度百分比。取不到就给 None（由 add 按 5 秒步进推）。
                #
                # 2026-12-24 起多采显卡的 dec / 温度 / 功耗 / 显存 ——
                # 只进详细小窗（悬停时看），不进曲线。
                # 取不到就是 None，前端据此少显示那几行而不是打 "—"。
                try:
                    at = self.engine.elapsed_seconds()
                except Exception:
                    at = None
                num = (lambda v: float(v) if isinstance(v, (int, float)) else None)
                self.hw_stats.add(
                    enc=num(gpu.get("enc")),
                    io=(float(io_w) if io_w is not None
                        and s.get("count") else None),
                    speed=(speed if speed > 0 else None),
                    dec=num(gpu.get("dec")),
                    temp=num(gpu.get("temp")),
                    power=num(gpu.get("power")),
                    vram=num(gpu.get("mem_used_mb")),
                    at=at,
                )
                self._mark_dirty()
            except Exception:
                logger.warn("hw sample failed: " + traceback.format_exc(limit=2))

    @staticmethod
    def _pct(value: Any) -> str:
        """数值 → "31%"，取不到就是 "—"（不能显示 0%，那是"没在跑"）。"""
        if not isinstance(value, (int, float)):
            return "—"
        return f"{int(round(value))}%"

    def push_now(self) -> None:
        """立刻推一份快照。"""
        try:
            snap = self.snapshot()
            self._eval_js(f"window.VS && VS.onSnapshot({self._json(snap)})")
            self._check_autoshutdown(snap)
        except Exception:
            logger.warn("push snapshot failed: " + traceback.format_exc(limit=2))

    def _check_autoshutdown(self, snap: Dict[str, Any]) -> None:
        """每次推送后问一句"这批跑完了没"。

        判定逻辑在 autoshutdown.maybe_schedule 里，这里只负责把它关心的
        字段转过去。`cancelled` 用它自己的口径（上一帧在跑、这一帧不跑、
        没被取消、文件数齐了），所以暂停不会被误判成完成。
        """
        owner = self._autoshutdown
        if owner is None:
            return
        prog = snap.get("progress") or {}
        try:
            owner.maybe_schedule({
                "running": snap.get("running"),
                "total": prog.get("total") or 0,
                "done": prog.get("done") or 0,
                "failed": prog.get("failed") or 0,
                "cancelled": False,
                "elapsed": 0.0,
            })
        except Exception:
            logger.warn("autoshutdown check failed: "
                        + traceback.format_exc(limit=2))

    @staticmethod
    def _json(obj: Any) -> str:
        import json
        return json.dumps(obj, ensure_ascii=False)

    # ------------------------------------------------------------------
    # 数据整理
    # ------------------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        """引擎快照 → 界面直接能用的结构。"""
        raw = self.engine.snapshot()
        jobs = [self._job(j, raw) for j in self.engine.jobs_snapshot()]
        # 引擎里没有、但 state.json 里有完成记录的路径也要列出来 ——
        # 报告页是"翻历史"的地方，不能因为重启丢了内存对象就一片空白
        # 。
        jobs.extend(self._ghost_jobs(jobs, raw))

        totals = raw.get("totals") or {}
        total_files = raw.get("total") or 0
        done = raw.get("done") or 0
        progress = raw.get("progress") or 0

        # 统计条上的"合计 N 路径"只数勾选的 —— 没勾选的是等待排队，
        # 不参与执行，数进去和下面的"可压缩/预计耗时"对不上。
        store = self.engine.job_store
        checked_paths = {
            t.path for t in store.tasks if getattr(t, "checked", True)
        }
        counted_jobs = [j for j in jobs if j.get("path") in checked_paths]

        return {
            "jobs": jobs,
            "totals": {
                "paths": len(counted_jobs),
                "paths_all": len(jobs),
                "files": totals.get("files", 0),
                "encode": totals.get("encode", 0),
                "skip": totals.get("skip", 0),
                "duration": _human_duration(totals.get("duration", 0)),
                "size": _human_size(totals.get("size", 0)),
                "estimated": _human_size(totals.get("estimated", 0)),
                "eta": _human_eta(totals.get("estimated_seconds", 0)),
            },
            "progress": {
                # 按**本批次**算：engine 的 batch_done / total 都是批次口径。
                # 用全量会让用户没开始就看到 49/54（2026-12-11 改）
                "done": raw.get("batch_done", 0),
                "total": raw.get("total", 0),
                "failed": raw.get("failed", 0),
                "percent": int(round(progress * 100)),
            },
            "running": bool(raw.get("running")),
            "paused": bool(raw.get("paused")),
            "sleep_blocked": bool(raw.get("sleep_blocked")),
            # 「在动」= 跑批 or 某条路径还在扫描/探测。
            # 底栏的正在压缩/正在采样据此显示，都不动时两块一起隐藏。
            "busy": bool(raw.get("running")) or any(
                j.get("scan_stage") for j in raw.get("jobs") or []),
            # 底栏「正在压缩 / 正在采样」用的正在处理的文件列表。
            # active_files 是并发中的全部；sampling_files 是各条路径
            # 当前正在探测/采样的文件（job.scan_current）。
            "active_files": raw.get("active_files") or [],
            "sampling_files": [
                j.get("scan_current")
                for j in raw.get("jobs") or []
                if j.get("scan_current")
            ],
            "saved": _human_size(raw.get("saved", 0)),
            "hw": self._hw or {},
            "auto_shutdown": bool(getattr(self.engine.run, "auto_shutdown", False)),
            # 每条路径最后一次完成时间，报告列表显示用。
            # 一次遍历整个 completed 表算好，别在 _job 里逐文件查（48 个×N 条路径）。
            "last_done_at": self._last_done_index(),
            # 草稿区 + 任务队列一起带过来，省一次往返
            "queue": self.queue(),
            # 环境检查结果（2026-12-27）：缺 ffmpeg 时界面照常开，靠这个
            # 给「环境检查」卡片和「开始压缩」禁用判断用。
            "env": self._env_state(),
            "rules": [{"id": r.id,
                       "name": r.name,
                       # 内置规则的名字由系统起，界面按语言显示
                       "name_key": "web.rules.default_name" if r.builtin else "",
                       # 默认规则是内建的那条，id 固定为 presets.DEFAULT_ID
                       "is_default": r.id == presets.DEFAULT_ID}
                      for r in self.engine.rules.rules],
        }

    def _env_state(self) -> Dict[str, Any]:
        """环境检查的轻量状态：只回答「能不能开始压缩」+ 下载进度。

        完整检查（逐项明细）走 env_check()，只在打开设置页 / 点重检时才跑。
        这里每帧都推，所以只放最便宜的计算 —— ffmpeg/ffprobe 是否可用，
        结果按 10 秒缓存，别每帧起两个子进程。
        """
        now = time.monotonic()
        cache = getattr(self, "_env_cache", None)
        if cache and now - cache[0] < 10.0:
            ready = cache[1]
        else:
            try:
                from . import envcheck
                # 用 -version 真实探一次（PATH 里的也算），不能只看 bin/ 下有没有文件
                ready = bool(envcheck._run_version(config.FFMPEG)
                             and envcheck._run_version(config.FFPROBE))
            except Exception:
                ready = False
            self._env_cache = (now, ready)
        from . import envcheck
        dl = envcheck.download_state()
        return {
            "ready": bool(ready),
            "download": dl,
        }

    def _ghost_jobs(self, existing: List[Dict[str, Any]],
                    raw: Dict) -> List[Dict[str, Any]]:
        """
        给"有历史记录但引擎里没有对应任务"的批次造只读行。

        用途：报告页要能翻历史。self.jobs 是内存对象，重启即空，
        而报告数据是持久的 —— 只列 jobs 的话重启之后报告页就只剩空的
        。

        数据源两级：
        1. **batches**（首选）：每批带耗时和硬件指标，同路径跑两次是两行
           （重复压缩时间不一样，可以区分）
        2. **completed 按目录聚合**（兜底）：2026-12-13 之前跑的批次没有
           batches 记录，用逐文件记录反推 —— 有时长和计数，但没有指标

        id 用批次 id（或路径），点进去走 _report_from_state。
        ghost=True 供前端区分：不参与勾选、不许开始。
        """
        have = {j.get("path") for j in existing}
        out: List[Dict[str, Any]] = []

        # ---- 1. 批次记录（有耗时 + 指标）----
        batches = []
        try:
            batches = self.engine.state.batch_list()
        except Exception:
            batches = []
        for b in batches:
            path = b.get("path") or ""
            if not path:
                continue
            # 这条路径已经在 existing（本轮引擎里还真有 job）里了 →
            # 不能再造一条 ghost，否则同一个路径在报告列表出现两行。
            # 以前只在下面 completed 聚合分支做了这个判断，batch 分支漏了
            # 。
            if path in have:
                continue
            out.append({
                "id": b.get("id") or path,
                "path": path,
                "checked": False,
                "expanded": False,
                "files_count": b.get("files") or 0,
                "encode": 0,
                "skip": b.get("skip") or 0,
                "duration": _human_duration(b.get("elapsed") or 0) or "—",
                "size": "—",
                "rule_id": "",
                "done": (b.get("ok") or 0) + (b.get("skip") or 0),
                "total": b.get("files") or 0,
                "active": 0,
                "scanning": False,
                "scan_done": 0,
                "scan_total": 0,
                "error": "",
                "last_done_at": b.get("when") or "",
                "ok_count": b.get("ok") or 0,
                "skip_count2": b.get("skip") or 0,
                "err_count": b.get("err") or 0,
                "elapsed": b.get("elapsed") or 0,
                "hw": b.get("hw") or {},
                "batch": True,
                "ghost": True,
                "files": [],
            })

        # 已经由 batches 覆盖的路径，不再从 completed 反推一遍
        covered = {b.get("path") for b in batches}

        # ---- 2. 兜底：只按 completed 聚合（老数据）----
        try:
            recs = list(self.engine.state.completed.items())
        except Exception:
            recs = []

        agg: Dict[str, Dict[str, Any]] = {}
        for src, rec in recs:
            rec = rec or {}
            folder = os.path.dirname(src)
            if not folder or folder in have or folder in covered:
                continue
            item = agg.setdefault(folder, {
                "files": 0, "ok": 0, "skip": 0, "err": 0,
                "last": "", "size": 0,
            })
            item["files"] += 1
            action = rec.get("action") or ""
            if action in ("ok", "encoded"):
                item["ok"] += 1
            elif action == "skipped":
                item["skip"] += 1
            elif action == "failed":
                item["err"] += 1
            item["size"] += int(rec.get("src_size") or 0)
            when = rec.get("when") or ""
            if when > item["last"]:
                item["last"] = when

        for folder, it in agg.items():
            out.append({
                "id": folder,
                "path": folder,
                "checked": False,
                "expanded": False,
                "files_count": it["files"],
                "encode": 0,
                "skip": it["skip"],
                "duration": "—",
                "size": _human_size(it["size"]),
                "rule_id": "",
                "done": it["ok"] + it["skip"],
                "total": it["files"],
                "active": 0,
                "scanning": False,
                "scan_done": 0,
                "scan_total": 0,
                "error": "",
                "last_done_at": it["last"],
                # 前端据此把它当"历史记录"：不参与勾选/开始，只用来打开报告
                "ghost": True,
                # 历史路径不携带逐文件明细（那要读几十条记录），
                # 直接给统计好的计数，前端优先用这几个数
                "ok_count": it["ok"],
                "skip_count2": it["skip"],
                "err_count": it["err"],
                "files": [],
            })
        # 最近的排前面
        out.sort(key=lambda j: j.get("last_done_at") or "", reverse=True)
        return out

    def _last_done_index(self) -> Dict[str, str]:
        """
        {文件夹路径: 该路径下最晚的完成时间}。

        报告列表要显示"这份报告什么时候生成的"，数据源是 state.json 的
        completed 表（每个文件一条 {when: "2026-12-12 19:41:06"}）。
        取每条路径下最大的 when 就是整批收尾的时刻。

        when 是 "YYYY-MM-DD HH:MM:SS" 定长格式，字符串比较即时间比较，
        不必解析成 datetime（快且不会因时区出错）。
        """
        try:
            recs = list(self.engine.state.completed.items())
        except Exception:
            return {}
        best: Dict[str, str] = {}
        for src, rec in recs:
            folder = os.path.dirname(src)
            when = (rec or {}).get("when") or ""
            if not when:
                continue
            if when > best.get(folder, ""):
                best[folder] = when
        return best

    def _job(self, job: engine_mod.FolderJob, raw: Dict) -> Dict[str, Any]:
        """单条路径 → 前端路径行 + 子行。"""
        files = []
        for t in job.tasks:
            files.append({
                "name": t.filename,
                "size": _human_size(t.src_size),
                "size_bytes": t.src_size,          # 前端排序用
                "state": _state_of(t.status),
                "progress": _num(t.progress, 3),
                "error": t.error or "",
                "detail": t.detail or "",
            })
        # 前端按 "active>0" 判断这条路径正在跑（job.status 里没有 running）
        active = sum(1 for t in job.tasks if t.status == engine_mod.Status.ENCODING)
        done = sum(1 for t in job.tasks
                   if t.status in (engine_mod.Status.DONE, engine_mod.Status.SKIPPED))

        return {
            "id": job.path,
            "path": job.path,
            # 勾选状态只有一个来源：队列任务的 checked。
            # 以前这里用 _checked 集合（前端另同步一份），两套并存时
            # 出现过"界面勾了、统计没算"的不一致。
            "checked": self._is_checked(job.path),
            "expanded": False,                      # 展开状态归前端管
            "files_count": job.total_files,
            "encode": job.encode_count,
            "skip": job.skip_count,
            "duration": _human_duration(job.total_duration),
            "size": _human_size(job.total_size),
            "rule_id": self._rule_of(job),
            "done": done,
            "total": len(job.tasks),
            "active": active,
            "scanning": bool(job.scan_stage),
            "scan_done": job.scan_done,
            "scan_total": job.scan_total,
            "error": job.error or "",
            # 这条路径最后一次处理完成的时间（报告列表显示用）。
            # 取该路径下所有文件完成记录里最晚的 when —— 那就是"这份报告
            # 是什么时候生成的"。没有记录就是空串（还没跑过）。
            # 调试样例（debugtools）不落盘、没有 completed 记录，
            # 它自己带 debug_done_at，这里优先用。
            "last_done_at": (getattr(job, "debug_done_at", "")
                             or (raw.get("last_done_at") or {}).get(job.path, "")),
            "files": files,
        }

    def _rule_of(self, job: engine_mod.FolderJob) -> str:
        """
        这条路径实际用哪条规则（界面下拉显示这个）。

        以扫描时拍下的快照为准：扫描之后用户又切了全局规则，
        这条路径已经扫好的方案不会跟着变，下拉也该显示它真正用的那条。
        """
        snap = getattr(job.rule, "id", "")
        return snap or job.rule_id or self.engine.rules.active_id or ""

    # ------------------------------------------------------------------
    # 界面可调用的操作
    # ------------------------------------------------------------------

    def _is_checked(self, path: str) -> bool:
        """这条路径在队列里是否被勾选（没进队列就算勾选，兼容老界面）。"""
        store = self.engine.job_store
        task = next((t for t in store.tasks if t.path == path), None)
        return True if task is None else getattr(task, "checked", True)

    def set_checked(self, paths: List[str]) -> None:
        """批量设置勾选：写进队列任务，和行内勾选走同一个字段。"""
        wanted = set(paths or [])
        store = self.engine.job_store
        changed = False
        for t in store.tasks:
            want = t.path in wanted
            if getattr(t, "checked", True) != want:
                t.checked = want
                changed = True
        if changed:
            store.save()
            self._mark_dirty()

    def pick_folder(self) -> Dict[str, Any]:
        """
        弹出文件夹选择框，**支持多选**。

        返回 {"paths": [...], "path": 第一个或 ""}。
        path 字段保留是为了兼容旧调用点，新代码用 paths。

        allow_multiple 必须显式给 True：pywebview 默认单选，
        必须显式传 True，否则一次只能选一个文件夹。
        """
        if not self._window:
            return {"paths": [], "path": ""}
        try:
            wv = __import__("webview")
            # FileDialog.FOLDER 是新 API；FOLDER_DIALOG 已废弃（pywebview 会打警告）
            kind = getattr(getattr(wv, "FileDialog", None), "FOLDER", None)
            if kind is None:
                kind = wv.FOLDER_DIALOG
            result = self._window.create_file_dialog(
                kind, allow_multiple=True)
        except Exception:
            logger.warn("pick_folder 失败: "
                        + traceback.format_exc(limit=2))
            return {"paths": [], "path": ""}
        if not result:
            return {"paths": [], "path": ""}
        if isinstance(result, (list, tuple)):
            paths = [str(p) for p in result if p]
        else:
            paths = [str(result)] if result else []
        return {"paths": paths, "path": paths[0] if paths else ""}

    def pick_output_dir(self) -> Dict[str, Any]:
        """
        给「输出到指定目录」挑一个目录。**单选**。

        和 pick_folder 分开是因为语义不同：那个是往队列里加路径，
        这个是选成品存放位置，多选没有意义。
        返回 {"ok": bool, "path": str}；用户取消时 ok=False。
        """
        if not self._window:
            return {"ok": False, "path": ""}
        try:
            wv = __import__("webview")
            kind = getattr(getattr(wv, "FileDialog", None), "FOLDER", None)
            if kind is None:
                kind = wv.FOLDER_DIALOG
            result = self._window.create_file_dialog(
                kind, allow_multiple=False)
        except Exception:
            logger.warn("pick_output_dir 失败: "
                        + traceback.format_exc(limit=2))
            return {"ok": False, "path": ""}
        if not result:
            return {"ok": False, "path": ""}
        if isinstance(result, (list, tuple)):
            path = str(result[0]) if result else ""
        else:
            path = str(result)
        if not path or not os.path.isdir(path):
            return {"ok": False, "path": ""}
        return {"ok": True, "path": os.path.abspath(path)}

    def probe_subdirs(self, path: str) -> Dict[str, Any]:
        """
        选中文件夹后判断要不要弹"选择子目录"的窗口。

        任何方式添加路径时都先看一遍 ——
        下面如果有含视频的子目录（不含 vsOutput）就弹窗，否则直接添加。

        返回 needs_pick=False 时调用方直接 add_folder，不要多弹一个窗。
        """
        from . import subdirs as subdirs_mod
        path = os.path.abspath((path or "").strip())
        if not os.path.isdir(path):
            return {"ok": False, "needs_pick": False,
                    "message": i18n.t("tip.path_missing")}

        try:
            need = subdirs_mod.has_subdir_videos(path)
        except Exception:
            logger.warn("probe_subdirs failed: " + traceback.format_exc(limit=2))
            need = False

        if not need:
            # 整棵树（含根层）都没有视频 → 空文件夹 / 没有可压的东西。
            # 拖入时前端据此直接红字提示、不建草稿行。
            try:
                empty = not subdirs_mod.has_any_video(path)
            except Exception:
                empty = False
            return {"ok": True, "needs_pick": False, "root": path,
                    "empty": empty}

        data = subdirs_mod.list_video_dirs(path)
        data["needs_pick"] = True
        return data

    def add_folders(self, paths: List[str]) -> Dict[str, Any]:
        """
        批量添加（子目录选择窗的"确定"用）。

        逐个走 add_folder，重复的跳过并计数 —— 用户勾了 20 个里
        已经有 3 个在列表里，不该整体失败，只加新的那几个。
        """
        added = 0
        skipped = 0
        for p in paths or []:
            r = self.add_folder(p)
            if r.get("ok"):
                added += 1
            else:
                skipped += 1
        return {"ok": True, "added": added, "skipped": skipped}

    def handle_drop(self, paths: List[str]) -> Dict[str, Any]:
        """
        窗口拖放的总入口（pywebview 拿到真实路径后调这里）。

        三种情况：
          · 全是文件夹       → 走 add_folder + 子目录弹窗（与「添加文件夹」一致）
          · 全是视频文件     → 通知前端弹「是否直接创建任务」
          · 混合 / 跨文件夹  → 拒绝，提示原因
        """
        paths = [p for p in (paths or []) if p]
        if not paths:
            return {"ok": False, "kind": ""}

        dirs = [p for p in paths if os.path.isdir(p)]
        files = [p for p in paths if os.path.isfile(p)]

        if dirs and not files:
            # 文件夹：和点「添加文件夹」同一条路
            self._eval_js("window.VSACT && VSACT.onFoldersDropped(%s)"
                          % self._json(dirs))
            return {"ok": True, "kind": "folders", "n": len(dirs)}

        if files:
            # ① 文件夹 + 文件混拖：拒绝（要么全是文件夹，要么全是文件）
            if dirs:
                self._drop_reject("mixed")
                return {"ok": False, "kind": "mixed", "n": len(files)}
            # ② 全是文件但混了非视频（txt 等）：拒绝
            bad = [f for f in files if not probe.is_video_file(f)]
            if bad:
                self._drop_reject("not_video")
                return {"ok": False, "kind": "not_video",
                        "n": len(files), "bad": len(bad)}
            # 必须来自同一个文件夹（Windows 一次拖拽只会来自一个窗口，
            # 这里再兜一道 —— 有人用别的工具构造拖放就绕过去了）
            parents = {os.path.abspath(os.path.dirname(f)).lower()
                       for f in files}
            if len(parents) != 1:
                self._drop_reject("multi_folder")
                return {"ok": False, "kind": "multi-folder", "n": len(files)}
            self._eval_js("window.VSACT && VSACT.onFilesDropped(%s)"
                          % self._json(files))
            return {"ok": True, "kind": "files", "n": len(files)}

        return {"ok": False, "kind": ""}

    def _drop_reject(self, kind: str) -> None:
        """拖放被拒绝时通知前端弹提示（否则用户拖了毫无反应）。"""
        try:
            self._eval_js("window.VSACT && VSACT.onDropRejected(%s)"
                          % self._json(kind))
        except Exception:
            pass

    def add_folder(self, path: str) -> Dict[str, Any]:
        """
        加一条路径到**草稿区**，不扫描。

        队列化之后扫描由「加入压缩任务」显式触发：加路径时用户还没选好
        规则，这时扫描既没用（规则一改就要重扫）也浪费采样。
        """
        path = (path or "").strip()
        if not path:
            return {"ok": False, "message": ""}
        path = os.path.abspath(path)
        # 草稿里已有、或队列里已有，都算重复
        if self.engine.job_store.get_draft(path):
            return {"ok": False, "message": i18n.t("tip.duplicate")}
        if self.engine.job_store.has_task_for(path):
            return {"ok": False, "message": i18n.t("tip.queued_already")}

        job = self.engine.add_folder(path, scan=False)
        if not job:
            return {"ok": False, "message": i18n.t("tip.add_failed")}
        self.engine.job_store.add_draft(path)
        self.engine.job_store.save()
        self._mark_dirty()
        return {"ok": True, "message": ""}

    def open_folder(self, path: str, kind: str = "source") -> Dict[str, Any]:
        """
        在资源管理器里打开文件夹。

        kind="output" 时打开输出目录（路径下的 vsOutput），不存在就
        打开源目录把它露出来 —— 用户点的那个菜单项得有个结果，
        不能什么都没发生。
        """
        import subprocess
        path = (path or "").strip()
        if not path:
            return {"ok": False}
        target = path
        if kind == "output":
            # 输出目录可能不在路径下面（规则选了指定目录），
            # 所以先问引擎这条路径的 job —— 它有 out_dir 属性。
            out = ""
            try:
                for job in self.engine.jobs_snapshot():
                    if job.path == path:
                        out = job.out_dir
                        break
            except Exception:
                out = ""
            if not out:
                out = os.path.join(path, config.OUTPUT_DIR_NAME)
            if os.path.isdir(out):
                target = out
        if not os.path.isdir(target):
            return {"ok": False, "message": i18n.t("tip.path_missing")}
        try:
            subprocess.Popen(["explorer", os.path.normpath(target)])
            return {"ok": True}
        except Exception:
            logger.warn("open_folder failed: " + traceback.format_exc(limit=2))
            return {"ok": False}

    # ---- 关于页 ------------------------------------------------------
    # 三件事：读版本、打开用户说明、生成反馈包。
    # 都做成"点了就有结果"，不让用户自己去翻目录找文件。

    def about_info(self) -> Dict[str, Any]:
        """版本与环境信息，给「关于」页显示。"""
        from . import __version__, __version_label__
        from . import diagnostics

        info: Dict[str, Any] = {
            "version": __version__,
            "version_label": __version_label__,
            # 渠道信息也由后端给，HTML 里不写死 —— 换邮箱只改 config.py
            "mail": config.CONTACT_MAIL,
            "issue_url": config.ISSUE_URL,
            # 赞助渠道（2026-12-25）：二维码走前端内联图片，链接给这里。
            # 空串 = 还没开通，界面置灰不可点。
            "sponsor_github": getattr(config, "SPONSOR_GITHUB", ""),
            "sponsor_afdian": getattr(config, "SPONSOR_AFDIAN", ""),
        }
        try:
            env = diagnostics.environment_summary()
            info["gpu"] = env.get("gpu", "")
            info["os"] = env.get("os", "")
            info["encoder"] = env.get("encoder", "")
        except Exception:
            logger.warn("about_info failed: " + traceback.format_exc(limit=2))
        return info

    def open_user_guide(self) -> Dict[str, Any]:
        """打开使用说明。

        优先打开 .md（内容最新）；打包版里若只带了 .txt 也认。
        两种情况都找不到就提示用户，不静默失败。
        """
        import subprocess
        for name in ("USER_GUIDE.md", "使用说明.txt"):
            path = os.path.join(config.APP_DIR, name)
            if os.path.isfile(path):
                try:
                    os.startfile(path)      # noqa: S606 — 打开文档，不是执行
                    return {"ok": True}
                except Exception:
                    try:
                        subprocess.Popen(["notepad.exe", path])
                        return {"ok": True}
                    except Exception:
                        pass
        return {"ok": False, "message": "找不到使用说明文件"}

    def open_issue_page(self) -> Dict[str, Any]:
        """在浏览器里打开 Issue 页面。

        用系统默认浏览器，不走 pywebview 的窗口 —— 那是程序自己的界面，
        跳过去会把用户当前的操作界面顶掉。
        """
        import webbrowser
        try:
            webbrowser.open(config.ISSUE_URL)
            return {"ok": True}
        except Exception:
            logger.warn("open_issue_page failed: "
                        + traceback.format_exc(limit=2))
            return {"ok": False}

    def open_url(self, url: str = "") -> Dict[str, Any]:
        """在系统默认浏览器里打开一个网址（赞助链接等）。

        只认 http/https，别的 scheme 一律拒绝 —— 这个值来自前端，
        不能被拼成 file:// 或 javascript: 之类的东西。
        """
        import webbrowser
        u = str(url or "").strip()
        if not (u.lower().startswith("http://")
                or u.lower().startswith("https://")):
            return {"ok": False, "message": "仅支持 http/https 链接"}
        try:
            webbrowser.open(u)
            return {"ok": True}
        except Exception:
            logger.warn("open_url failed: " + traceback.format_exc(limit=2))
            return {"ok": False}

    # ---- 环境检查（2026-12-27）-----------------------------------------
    # 启动时在 web_app 里已经查过一次（缺 ffmpeg 不再弹窗退出，界面照常开）。
    # 这里给界面提供「重新检查 / 下载安装 / 移除安装文件」三个动作。

    def env_check(self) -> Dict[str, Any]:
        """返回环境检查结果（各检查项 + 安装状态 + 下载进度）。"""
        from . import envcheck
        try:
            return envcheck.check()
        except Exception:
            logger.warn("env_check failed: " + traceback.format_exc(limit=2))
            return {"ok": False, "items": [], "ffmpeg_installed": False,
                    "download": dict(envcheck._DOWNLOAD)}

    def env_download(self) -> Dict[str, Any]:
        """开始后台下载安装 ffmpeg（到 bin/）。立刻返回；进度走 env_check。"""
        from . import envcheck
        try:
            return envcheck.install_async()
        except Exception:
            logger.warn("env_download failed: " + traceback.format_exc(limit=2))
            return {"ok": False, "message": "无法开始下载"}

    def env_remove(self) -> Dict[str, Any]:
        """移除 bin/ 下的 ffmpeg.exe / ffprobe.exe（只删这两个文件）。"""
        from . import envcheck
        try:
            return envcheck.remove_installed_files()
        except Exception:
            logger.warn("env_remove failed: " + traceback.format_exc(limit=2))
            return {"ok": False, "removed": [], "failed": ["未知错误"]}

    def build_feedback_package(self, note: str = "") -> Dict[str, Any]:
        """把日志打成 zip 放桌面，并打开所在文件夹。

        用户只需将该文件拖放至反馈渠道即可。不发邮件、不联网 ——
        本程序不进行任何自动上报，避免在用户不知情时上传日志。
        """
        from . import diagnostics
        try:
            result = diagnostics.build_package(note or "")
        except Exception as exc:
            logger.warn("build_feedback_package failed: "
                        + traceback.format_exc(limit=3))
            return {"ok": False, "message": str(exc)}

        # 打开所在目录并选中该文件，省用户自己找
        try:
            import subprocess
            subprocess.Popen(["explorer", "/select,",
                              os.path.normpath(result["path"])])
        except Exception:
            pass
        return result

    def copy_feedback_text(self, note: str = "") -> Dict[str, Any]:
        """纯文字摘要，给「一键复制」用（不想传文件的用户走这条）。"""
        from . import diagnostics
        try:
            text = diagnostics.copy_summary_text(note or "")
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        return {"ok": True, "text": text}

    def open_logs(self) -> Dict[str, Any]:
        """打开日志目录。"""
        import subprocess
        try:
            subprocess.Popen(["explorer", logger.LOG_DIR])
            return {"ok": True}
        except Exception:
            return {"ok": False}

    def reveal_task_folder(self, task_id: str) -> Dict[str, Any]:
        """任务行右键：定位到任务对应的源文件夹。"""
        task = self.engine.job_store.get_task(task_id)
        if task is None:
            return {"ok": False}
        return self.open_folder(task.path, "source")

    def folder_files(self, path: str, probe_media: bool = False) -> Dict[str, Any]:
        """
        展开一条草稿路径时列出它的文件。

        只列当前层的视频文件 —— 和真正扫描的口径一致，用户看到什么就会压什么。

        **分两步取**，避免展开要等：
          probe_media=False（默认）：只 scandir，几毫秒出结果。
              文件名/类型/大小 都有，分辨率和时长先给 "-"。
          probe_media=True：再补 ffprobe 探到的分辨率与时长。

        为什么拆两步：ffprobe 单个约 200ms，9 个文件并发也要 0.5 秒多。
        用户点箭头后干等半秒就是"点了没反应"。现在先展开、先看文件名，
        探完了前端再换掉那几个 "-"。
        """
        path = (path or "").strip()
        if not path or not os.path.isdir(path):
            return {"ok": False, "files": [], "message": i18n.t("tip.path_missing")}

        files = []
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    try:
                        if not entry.is_file():
                            continue
                        if not probe.is_video_file(entry.name):
                            continue
                        st = entry.stat()
                    except OSError:
                        continue
                    files.append({
                        "name": entry.name,
                        "size": st.st_size,
                        "size_text": _human_size(st.st_size),
                        "ext": os.path.splitext(entry.name)[1].lstrip(".").upper(),
                        "width": 0, "height": 0, "dur_sec": 0,
                        # 空串 = 尚未探测（前端显示"获取中"）；
                        # "-"  = 已探测但无法读取。两者不可混用，否则
                        # 展开后立即显示大量横杠，易被误判为全部无法读取。
                        "res_text": "", "dur_text": "",
                        "_full": entry.path,
                    })
        except OSError:
            return {"ok": False, "files": []}

        # 分辨率与时长要探测视频才知道（读容器 moov 元数据，不解码整片）。
        # 草稿和任务是互斥的（进队列时 remove_draft 摘掉草稿），所以
        # 草稿列表里的路径永远没扫过，没有可复用的 MediaInfo，只能现探。
        if probe_media and files:
            from concurrent.futures import ThreadPoolExecutor

            def work(item):
                try:
                    return probe.probe(item["_full"])
                except Exception:
                    return None

            # 8 路并发；这一个探测阶段结束后，凡是仍为空的都标成 "-"
            # —— 那就是真的读不出来了，不能再一直显示"获取中"。
            with ThreadPoolExecutor(max_workers=8) as pool:
                for item, info in zip(files, pool.map(work, files)):
                    if info is not None:
                        self._fill_media(item, info)

            for f in files:
                if not f["res_text"]:
                    f["res_text"] = "-"
                if not f["dur_text"]:
                    f["dur_text"] = "-"

        for f in files:
            f.pop("_full", None)
        total = sum(f["size"] for f in files)
        return {"ok": True, "files": files,
                "count": len(files), "total_text": _human_size(total)}

    @staticmethod
    def _fill_media(f: Dict[str, Any], info) -> None:
        """把探测结果填进列表项；读不到的字段留 "-"，不报错。"""
        if info is None or info.video is None:
            return
        w, h = info.video.width or 0, info.video.height or 0
        if w and h:
            f["width"] = w
            f["height"] = h
            f["res_text"] = f"{w}×{h}"
        if info.duration and info.duration > 0:
            f["dur_sec"] = info.duration
            f["dur_text"] = _human_duration(info.duration)

    # ------------------------------------------------------------------
    # 无边框窗口的移动
    # ------------------------------------------------------------------

    def _hwnd(self) -> int:
        """
        取 Win32 窗口句柄。

        只在 bridge 内部用（窗口拖动），主窗口那个在 web_app 里。
        按标题查找的退路须**排除托盘窗口** —— pystray 的窗口标题同样为
        VidSlim，误选它会导致窗口无法拖动（历史问题）。
        """
        # 主窗口句柄由 web_app 在窗口建好后存进来（见 attach_window）
        h = getattr(self, "_win_hwnd", 0)
        if h:
            return int(h)
        try:
            h = int(self._window.gui.hwnd)   # type: ignore[attr-defined]
            if h:
                self._win_hwnd = h
                return h
        except Exception:
            pass
        return 0

    def attach_window(self, app) -> None:
        """
        把主窗口的句柄交给 bridge。

        pywebview 的 window.gui 上没有 hwnd；按标题枚举会撞到托盘窗口
        （两者类名都是 WindowsForms10.Window.8.app.*，标题都是 VidSlim）。
        区分办法：主窗口是屏幕上那个可见的、有实际尺寸的大窗口，
        托盘窗口是隐藏的一小块。按「可见 + 宽度 > 400」筛。
        """
        self._win_hwnd = 0
        try:
            import ctypes
            u = ctypes.windll.user32
            best = []

            W = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p,
                                   ctypes.c_void_p)

            def cb(h, _):
                buf = ctypes.create_unicode_buffer(256)
                u.GetWindowTextW(h, buf, 256)
                if buf.value != "VidSlim" or not u.IsWindowVisible(h):
                    return 1
                r = (ctypes.c_long * 4)()
                u.GetWindowRect(h, ctypes.byref(r))
                w = r[2] - r[0]
                # 托盘窗口宽高都是 0 或很小
                if w >= 400:
                    best.append((w, h))
                return 1

            u.EnumWindows(W(cb), 0)
            if best:
                # 取最宽的那个（主窗口一定比托盘大）
                best.sort(reverse=True)
                self._win_hwnd = int(best[0][1])
        except Exception:
            self._win_hwnd = 0

        if not self._win_hwnd:
            # 退路：用 web_app 自己那套
            try:
                self._win_hwnd = int(app._hwnd())
            except Exception:
                self._win_hwnd = 0

    def window_pos(self) -> Dict[str, Any]:
        """当前窗口左上角坐标。拖动开始时取一次基准。"""
        try:
            if self._window:
                return {"ok": True, "x": int(self._window.x),
                        "y": int(self._window.y)}
        except Exception:
            pass
        return {"ok": False, "x": 0, "y": 0}

    def window_move(self, x: int, y: int) -> Dict[str, Any]:
        """
        把窗口移到 (x, y)。

        走 win32 SetWindowPos 而不是 pywebview 的 move：后者在无边框
        窗口上会重新计算 DPI 和边框，拖动时能看出抖动。SetWindowPos
        是纯粹的"放到这个位置"。
        """
        try:
            hwnd = self._hwnd()
            if not hwnd:
                return {"ok": False}
            import ctypes
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            ctypes.windll.user32.SetWindowPos(
                hwnd, 0, int(x), int(y), 0, 0,
                SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
            return {"ok": True}
        except Exception:
            return {"ok": False}

    def window_rect(self) -> Dict[str, Any]:
        """
        窗口的位置和大小（屏幕坐标，含边框）。

        拖边缩放的基准值：按下时取一次，之后按鼠标位移增量算新尺寸。
        不能用 pywebview 的 window.width/height —— 无边框窗口上它算的是
        客户区，和 SetWindowPos 要的外部尺寸差一圈（踩过）。
        """
        try:
            hwnd = self._hwnd()
            if not hwnd:
                return {"ok": False}
            import ctypes
            r = (ctypes.c_long * 4)()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
            return {"ok": True,
                    "x": int(r[0]), "y": int(r[1]),
                    "w": int(r[2] - r[0]), "h": int(r[3] - r[1])}
        except Exception:
            return {"ok": False}

    def window_resize(self, x: int, y: int, w: int, h: int,
                      mode: str = "") -> Dict[str, Any]:
        """
        把窗口摆到 (x, y)、尺寸改成 w×h。拖边缩放用。

        和 window_move 一样走 SetWindowPos：pywebview 的 resize 会经过
        WinForms 的 SizeFromClientSize，在无边框窗口上会多减一圈边框，
        越拖越小（踩过）。

        mode 是拖拽方向（'n'/'s'/'e'/'w' 的组合），**只在撞到最小尺寸时用来
        决定补偿哪一侧**：
          - 拖左边/上边（x、y 会变）才需要补偿位置
          - 拖右边/下边（x、y 不变）绝不能补偿，否则窗口会被整体推走
        以前无条件补偿，表现为「从右边往左拖到最小之后窗口自己往左跑」（踩过）。
        """
        try:
            hwnd = self._hwnd()
            if not hwnd:
                return {"ok": False}
            import ctypes
            min_w, min_h = config.MIN_WINDOW_W, config.MIN_WINDOW_H
            w = int(w)
            h = int(h)
            x = int(x)
            y = int(y)
            # 缩到下限：只有拖的是左边/上边，才把位置补回来，让对面那条边停住
            if w < min_w:
                if "w" in mode:
                    x += (w - min_w)      # 差值负，x 往回补
                w = min_w
            if h < min_h:
                if "n" in mode:
                    y += (h - min_h)
                h = min_h

            # 拖顶边往上、或拖左边往左时，窗口会被推出屏幕。
            # Windows 虽然会挡住一部分，但**尺寸已经按越界的值算好了**，
            # 表现为窗口一边被卡住、一边继续拉长（界面
            # 只画在上半、下半全空，而且拉不回来）。
            # 所以必须在提交前把位置夹进工作区，**并按夹紧后的位置反算尺寸**。
            if "n" in mode or "w" in mode:
                monitor = ctypes.windll.user32.MonitorFromWindow(
                    ctypes.c_void_p(hwnd), 2)      # 2 = MONITOR_DEFAULTTONEAREST

                class _RECT(ctypes.Structure):
                    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

                class _MI(ctypes.Structure):
                    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT),
                                ("rcWork", _RECT), ("dwFlags", ctypes.c_ulong)]

                mi = _MI()
                mi.cbSize = ctypes.sizeof(_MI)
                if ctypes.windll.user32.GetMonitorInfoW(
                        ctypes.c_void_p(monitor), ctypes.byref(mi)):
                    if "n" in mode and y < mi.rcWork.top:
                        # 顶边顶到工作区上沿：高度收缩同样的量，下边缘不动
                        h -= (mi.rcWork.top - y)
                        y = mi.rcWork.top
                    if "w" in mode and x < mi.rcWork.left:
                        w -= (mi.rcWork.left - x)
                        x = mi.rcWork.left
                    # 夹完可能反而小于下限了，再兜一次
                    if w < min_w:
                        w = min_w
                    if h < min_h:
                        h = min_h

            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            ctypes.windll.user32.SetWindowPos(
                hwnd, 0, x, y, w, h,
                SWP_NOZORDER | SWP_NOACTIVATE)
            return {"ok": True}
        except Exception:
            return {"ok": False}

    def remove_folder(self, path: str) -> Dict[str, Any]:
        """
        移除一条路径。草稿和队列都要清。

        只清 engine.jobs 是不够的：草稿存在 job_store 里，
        下次快照又把草稿读回来，界面上看就是"点了移除没反应"（踩过）。
        """
        path = os.path.abspath((path or "").strip())
        self.engine.remove_folder(path)
        self.engine.job_store.remove_draft(path)
        # 队列里如果还有它，一并去掉（先在的检查一次，锁定的不许删）
        task = self.engine.job_store.task_of_path(path)
        if task is not None and task.state != jobstore.RUNNING:
            self.engine.job_store.remove_task(task.id)
        self.engine.job_store.save()

        self._mark_dirty()
        return {"ok": True}

    def refresh_checked(self) -> Dict[str, Any]:
        """
        仅刷新勾选的路径（已确定的交互行为）。

        未勾选时返回 needs_choice，前端据此提示"请先勾选要刷新的路径"，
        不可静默返回 —— 否则用户会误以为按钮失效。
        """
        paths = [t.path for t in self.engine.job_store.tasks
                 if getattr(t, "checked", True) and self.engine.has_folder(t.path)]
        if not paths:
            return {"ok": False, "message": i18n.t("tip.refresh_hint")}

        jobs = [j for j in self.engine.jobs_snapshot() if j.path in paths]
        for job in jobs:
            self.engine.cache.invalidate(job.path)
            self.engine.state.forget_folder(job.path)
        self.engine.enqueue_scan(jobs)
        self._mark_dirty()
        return {"ok": True, "message": "", "count": len(jobs)}

    # ---- 草稿区 → 任务队列 ------------------------------------------

    def set_draft_rule(self, path: str, rule_id: str) -> Dict[str, Any]:
        """草稿区改规则。只记下来，不扫描 —— 扫描在加入队列时做。"""
        store = self.engine.job_store
        if not store.set_draft_rule(path, rule_id):
            return {"ok": False, "message": i18n.t("engine.rule_missing")}
        store.save()
        self._mark_dirty()
        return {"ok": True}

    def enqueue_draft(self, path: str) -> Dict[str, Any]:
        """
        把草稿变成任务：扫描 → 扫完才进队列。

        扫描期间草稿标记为 scanning（界面行内显示"正在创建…"）；
        扫完再建任务，所以队列里不会出现没扫完的条目。
        """
        store = self.engine.job_store
        draft = store.get_draft(path)
        if draft is None:
            return {"ok": False, "message": i18n.t("tip.duplicate")}
        if store.has_task_for(path):
            return {"ok": False, "message": i18n.t("tip.queued_already")}
        if draft.state == jobstore.DRAFT_SCANNING:
            return {"ok": False, "message": i18n.t("tip.scanning")}

        job = next((j for j in self.engine.jobs_snapshot() if j.path == path), None)
        if job is None:
            job = self.engine.add_folder(path, scan=False)
        if job is None:
            return {"ok": False, "message": i18n.t("tip.add_failed")}

        # 规则：草稿指定了就用它，否则跟随当前选中
        rule = (self.engine.rules.get(draft.rule_id)
                if draft.rule_id else self.engine.rules.active())
        if rule is None:
            rule = self.engine.rules.active()
        job.rule_id = draft.rule_id or ""

        store.set_draft_state(path, jobstore.DRAFT_SCANNING)
        store.save()
        self._mark_dirty()
        # 扫描完成 → 建任务，回调里处理（扫描是异步的）
        self.engine.enqueue_scan([job], on_done=lambda j: self._finish_enqueue(j, rule))
        return {"ok": True}

    def enqueue_drafts(self, paths: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        批量「全部加入压缩任务」：把多条草稿依次送进扫描，行为与逐条点击等价。

        paths 显式给出时只处理这些路径；省略 = 当前全部待加入（非"正在创建…"）
        的草稿。正在扫描的跳过，不重复入队也不报错 —— 前端已经会二次确认，
        网络/双击造成的重入靠这里的逐条校验兜住。
        """
        store = self.engine.job_store
        if paths is None:
            paths = [d.path for d in store.drafts
                     if d.state != jobstore.DRAFT_SCANNING]
        paths = [p for p in (paths or []) if p]

        queued = 0
        skipped = 0
        for path in paths:
            r = self.enqueue_draft(path)
            if r.get("ok"):
                queued += 1
            else:
                # 未成功的都是「重复 / 已在队列 / 正在扫描 / 加不进去」，
                # 逐条原因不打断整批，统一算跳过
                skipped += 1
        return {"ok": True, "queued": queued, "skipped": skipped,
                "total": len(paths)}

    def _finish_enqueue(self, job, rule) -> Optional[str]:
        """扫描结束（不管成功失败）后建任务或退回草稿。

        返回新建任务的 id；扫描失败或没建成时返回 None
        （调用方如「重新添加失败视频」需要知道新任务是哪一条）。
        """
        store = self.engine.job_store
        path = job.path
        if job.status == "error" or not job.tasks:
            # 扫失败：回到没扫的状态，用户可以重来
            # 这里退回草稿是静默的，界面只看到"正在创建…"消失了、
            # 路径还留在草稿区。把原因记下来，否则只能靠猜
            logger.warn("enqueue aborted",
                        path=logger.short(path),
                        status=job.status,
                        tasks=len(job.tasks),
                        error=(job.error or "-"))
            store.set_draft_state(path, jobstore.DRAFT_IDLE)
            store.save()
            self._mark_dirty()
            return None

        task = store.add_task(path, job.rule_id, rule.name if rule else "",
                              only_files=getattr(job, "only_files", None))
        if task is None:
            logger.warn("enqueue add_task returned None",
                        path=logger.short(path),
                        has_task=store.has_task_for(path),
                        queued=len(store.tasks))
            store.set_draft_state(path, jobstore.DRAFT_IDLE)
            store.save()
            return None
        # 摘要 + 指纹：任务行直接显示，不用展开；指纹用于开工前复核
        task.file_count = len(job.tasks)
        # 用 job.skip_count 而不是自己数 plan.will_encode —— 必须是同一个口径。
        # 复用的成品 status 是 DONE、plan.will_encode 才是 True，自己数会漏掉它，
        # 界面上就出现 files=5 / skip=4、差一个说不清去向（2026-12-11）。
        task.skip_count = job.skip_count
        task.total_bytes = sum(t.src_size for t in job.tasks)

        # 预估节省 = Σ(源体积 - 预估压后体积)
        #
        # 预估体积在 task.plan.**skip**.estimated_size 上，不是 plan.estimated_size。
        # 原来读的是后者（Plan 没这个字段），getattr 兜底成 0，于是
        # 每个文件都返回 0 —— 界面那一列永远显示「0 B」。
        # 这里和 FolderJob.estimated_size 用同一个取值路径，两处口径必须一致。
        def _est(t):
            if not t.plan or not t.plan.will_encode:
                return 0            # 不压就没有节省
            est = getattr(t.plan.skip, "estimated_size", 0) or 0
            if not est:
                return 0            # 采样没给出预估，不编数字
            return max(0, t.src_size - est)

        task.est_saved_bytes = sum(_est(t) for t in job.tasks)
        task.fingerprint = self.engine.read_fingerprint(path)

        # 这条路径有没有活可干（全都已压过 / 全都压不动就是没有）。
        # **只在加入队列这一刻判断一次**，之后不强制 —— 用户想勾回去、
        # 想拖上去都随他。
        #
        # 两种都要归位，不能只管无活的：
        #   无活的 → 沉到队尾
        #   有活的 → 插到"最后一个有活任务"后面
        # 只做前者的话，用户依次加"无活 A、无活 B、有活 C"，C 会 append
        # 到 A、B 后面，变成真正要干活的排在无事可做的后面。
        no_work = job.encode_count == 0
        if no_work:
            task.checked = False

        # 进队列了就从草稿里摘掉
        store.remove_draft(path)
        if no_work:
            store.move_task_to_end(task.id)
        else:
            store.place_after_last_workable(task.id)
        store.save()
        self._mark_dirty()
        self._notify_queue_changed()
        # 刚加完就查一次空间 —— 加任务是人点的，此刻人一定在。
        # 扫完才算得准（output_need 依赖 plan），所以放在这里而不是 enqueue_draft 开头。
        self._nudge_disk_check()
        return task.id

    def _nudge_disk_check(self) -> None:
        """
        往界面上推一次空间检查结果。

        压完会自动关机、队列还可能有几十条，所以"逐任务弹窗"放在无人值守时
        毫无意义。改成在**用户操作的那一刻**提醒：开始压缩前、加任务之后。
        这里负责第二个时机。
        """
        try:
            data = self.check_disk_for_queue()
        except Exception:
            logger.warn("_nudge_disk_check failed: "
                        + traceback.format_exc(limit=2))
            return
        groups = data.get("groups") or []
        if not groups or not self._window:
            return
        import json as _json
        try:
            payload = _json.dumps(groups, ensure_ascii=False)
            self._window.evaluate_js(
                "window.VS && window.VS.onDiskWarning && window.VS.onDiskWarning(%s)"
                % payload)
        except Exception:
            logger.warn("推送空间提醒失败: " + traceback.format_exc(limit=2))

    def cancel_enqueue(self, path: str) -> Dict[str, Any]:
        """
        取消正在进行的扫描。

        取消后回到"没扫"的状态，**不保留已经扫过的部分** —— 用户取消
        往往就是因为发现规则选错或文件动过，那份结果本来就不可信。
        """
        store = self.engine.job_store
        draft = store.get_draft(path)
        if draft is None or draft.state != jobstore.DRAFT_SCANNING:
            return {"ok": False}
        job = next((j for j in self.engine.jobs_snapshot() if j.path == path), None)
        if job is not None:
            self.engine.cancel_scan(job)
        store.set_draft_state(path, jobstore.DRAFT_IDLE)
        store.save()
        self._mark_dirty()
        return {"ok": True, "message": ""}

    def set_task_checked(self, task_id: str, checked: bool) -> Dict[str, Any]:
        """
        勾选 / 取消勾选一条队列任务。

        没勾选的是"等待排队"：留在列表里但不会被执行，也不计入磁盘空间
        预估。这样用户可以先排一串、只跑选中的几条。
        正在跑的那条不许取消勾选 —— 它已经在跑了，取消勾选会让人以为
        它停下来了。
        """
        store = self.engine.job_store
        task = store.get_task(task_id)
        if task is None:
            return {"ok": False}
        if task.state == jobstore.RUNNING:
            return {"ok": False, "message": i18n.t("tip.task_locked")}
        task.checked = bool(checked)
        store.save()
        self._notify_queue_changed()
        return {"ok": True, "checked": task.checked}

    def remove_task(self, task_id: str) -> Dict[str, Any]:
        """
        从队列里删掉一条任务。

        同时要把它在引擎里的 job 也摘掉 —— 上方的统计条（合计路径/文件/
        时长/预计耗时）是按 engine.jobs 算的，只删队列条目的话任务没了、
        数字还在，看着像没删干净。
        """
        store = self.engine.job_store
        task = store.get_task(task_id)
        if task is None or not store.remove_task(task_id):
            return {"ok": False, "message": i18n.t("tip.task_locked")}
        # 用现成的 remove_folder：它会把 job 从 self.jobs 摘掉并持久化，
        # 统计条下次快照就跟着变了。采样缓存保留，重新加回来免重采。
        self.engine.remove_folder(task.path)
        store.save()
        self._mark_dirty()
        return {"ok": True, "message": ""}

    def move_task(self, task_id: str, delta: int) -> Dict[str, Any]:
        if not self.engine.job_store.move_task(task_id, delta):
            return {"ok": False, "message": i18n.t("tip.task_locked")}
        self.engine.job_store.save()
        self._mark_dirty()
        return {"ok": True, "message": ""}

    def reorder_tasks(self, ordered_ids: List[str]) -> Dict[str, Any]:
        """
        按给定顺序重排队列（拖拽排序用，一次提交整份顺序）。

        只调整传入的那些任务之间的相对顺序：把它们的"槽位"按新顺序重填，
        其余任务（跑中的、已完成的）留在原位置不动。
        这么处理是因为拖拽只在待执行的几条之间发生，如果整表重排，
        已完成的那些会被甩到后面，看起来像历史记录被搅乱了。
        """
        store = self.engine.job_store
        ids = [str(x) for x in (ordered_ids or [])]
        if not ids:
            return {"ok": False}

        with store._lock:
            by_id = {t.id: t for t in store.tasks}
            if any(i not in by_id for i in ids):
                return {"ok": False}
            # 正在跑的不许被拖动
            if any(by_id[i].state == jobstore.RUNNING for i in ids):
                return {"ok": False, "message": i18n.t("tip.task_locked")}

            picked = [by_id[i] for i in ids]
            # 找这些任务在原列表里占的位置，按出现顺序回填
            slots = [k for k, t in enumerate(store.tasks) if t.id in set(ids)]
            new_tasks = list(store.tasks)
            for slot, task in zip(slots, picked):
                new_tasks[slot] = task
            store.tasks = new_tasks
            store.save()

        self._mark_dirty()
        self._notify_queue_changed()
        return {"ok": True}

    def drop_files_info(self, files: List[str]) -> Dict[str, Any]:
        """
        拖入文件弹窗用的摘要：文件数、总大小、总时长。
        探测是便宜的（ffprobe 只读文件头），弹窗打开时调一次。
        """
        files = [os.path.abspath(p) for p in (files or []) if p]
        total_bytes = 0
        total_sec = 0.0
        ok_n = 0
        for f in files:
            try:
                total_bytes += os.path.getsize(f)
            except OSError:
                pass
            try:
                info = probe.probe(f)
                if info and info.ok:
                    ok_n += 1
                    total_sec += float(info.duration or 0)
            except Exception:
                pass
        return {
            "ok": True,
            "count": len(files),
            "size": _human_size(total_bytes),
            "duration": _human_duration(total_sec),
            "duration_sec": round(total_sec, 1),
        }

    def create_files_task(self, files: List[str], rule_id: str = "") -> Dict[str, Any]:
        """
        拖拽视频文件后的「直接创建任务」。

        文件必须：都是存在的视频、且来自同一个文件夹。
        建一条只含这几个文件的 job（only_files），扫描完立刻成队列任务，
        流程与普通任务完全一致（采样 → 排队 → 执行 → 报告）。

        「同一文件夹」由 Windows 一次拖拽必然满足（只有一个激活窗口
        能提供拖拽源），这里再校验一次是兜底 —— 用别的工具构造拖放
        就绕过了。
        """
        store = self.engine.job_store
        files = [os.path.abspath(p) for p in (files or []) if p]
        if not files:
            return {"ok": False, "message": i18n.t("dropfiles.empty")}

        # 1. 必须都是视频
        if any(not probe.is_video_file(f) for f in files):
            return {"ok": False, "message": i18n.t("dropfiles.not_video")}
        # 2. 必须都存在
        missing = [f for f in files if not os.path.isfile(f)]
        if missing:
            return {"ok": False, "message": i18n.t("dropfiles.missing")}
        # 3. 必须来自同一个文件夹
        parents = {os.path.dirname(f).lower() for f in files}
        if len(parents) != 1:
            return {"ok": False, "message": i18n.t("dropfiles.multi_folder")}

        rule = self.engine.rules.get(rule_id) if rule_id else None
        if rule is None:
            rule = self.engine.rules.active()

        # 建 job（带 only_files），不走 add_folder —— 那是给文件夹用的
        # （会探查子文件夹等），纯文件任务不用走那条逻辑
        job = self.engine.add_files_job(files)
        if job is None:
            return {"ok": False, "message": i18n.t("tip.add_failed")}
        job.rule_id = rule.id if rule else ""

        def _on_done(j) -> None:
            new_id = self._finish_enqueue(j, rule)
            if not new_id:
                return
            # 扫描完成后自动开始采样。
            # 仅在没在跑、没暂停时自动启动，否则交给用户手动点开始
            # （避免打断正在进行的批处理）。
            try:
                if not self.engine.is_running and not self.engine.is_paused:
                    self.engine.start()
            except Exception:
                logger.warn("auto start after drop failed: "
                            + traceback.format_exc(limit=2))

        self.engine.enqueue_scan([job], on_done=_on_done)
        return {"ok": True}

    def rescan_task(self, task_id: str) -> Dict[str, Any]:
        """
        重新扫描一条"文件有变化"的任务。

        用户的入口：任务标黄提示"需要重新扫描"，点一下就回到草稿区
        重走一遍加入流程 —— 等价于移除后重新添加，但少一次手工操作。
        """
        store = self.engine.job_store
        task = store.get_task(task_id)
        if task is None or task.state == jobstore.RUNNING:
            return {"ok": False, "message": i18n.t("tip.task_locked")}
        path = task.path
        store.remove_task(task_id)
        if not store.get_draft(path):
            store.add_draft(path, task.rule_id)
        store.save()
        self._mark_dirty()
        return {"ok": True}

    def _notify_queue_changed(self) -> None:
        self._mark_dirty()

    def retry_failed_videos(self, task_id: str) -> Dict[str, Any]:
        """
        把一条「已完成且含失败文件」任务重新加回队列。

        做法：按**原样**（同路径、同规则、同输出目录）建一条新任务，
        它走普通的扫描流程。已成功的成品会被识别为可复用、直接跳过；
        失败的那些（state.json 里 action == "failed"）不算完成，会重新压。

        原任务保留不动，只在它身上记 failed_retried_id（界面显示"已重新添加"）。
        已存在未完成的同路径任务时不重复添加 —— 那是重复排队。

        注意：任务的扫描是异步的，这里返回成功只代表"已开始扫描"，
        新任务要等扫描结束才会出现在队列里（与普通加入队列一致）。
        """
        store = self.engine.job_store
        task = store.get_task(task_id)
        if task is None:
            return {"ok": False, "message": i18n.t("tip.task_locked")}
        if task.state != jobstore.DONE or not task.failed_count:
            return {"ok": False, "message": i18n.t("tip.retry_failed_none")}
        if task.failed_retried_id:
            # 已经重新添加过，不重复建
            return {"ok": True, "already": True}

        path = task.path
        if store.has_task_for(path):
            return {"ok": False, "message": i18n.t("tip.queued_already")}

        # 规则：沿用原任务那条；规则可能已被删，那就退回当前激活的
        rule = self.engine.rules.get(task.rule_id) if task.rule_id else None
        if rule is None:
            rule = self.engine.rules.active()

        job = next((j for j in self.engine.jobs_snapshot()
                    if j.path == path), None)
        if job is None:
            job = self.engine.add_folder(path, scan=False)
        if job is None:
            return {"ok": False, "message": i18n.t("tip.add_failed")}
        job.rule_id = task.rule_id or ""

        def _on_done(j) -> None:
            new_id = self._finish_enqueue(j, rule)
            if not new_id:
                # 扫描失败 / 没建成任务：原任务标记不动，用户可以再试
                return
            task.failed_retried_id = new_id
            store.save()
            self._mark_dirty()

        self.engine.enqueue_scan([job], on_done=_on_done)
        return {"ok": True}

    def queue(self) -> Dict[str, Any]:
        """草稿区 + 任务队列的完整数据，供两个界面渲染。"""
        store = self.engine.job_store
        enc_name = self.engine.encoder

        def draft_view(d):
            rule = (self.engine.rules.get(d.rule_id) if d.rule_id
                    else self.engine.rules.active())
            # 子文件夹：右键菜单里"查看子文件夹"要用
            job = next((j for j in self.engine.jobs_snapshot() if j.path == d.path), None)
            # 文件数 / 总体积：只读目录项，不探测内容，每次刷新都能调
            n_files, n_bytes = probe.quick_count(d.path)
            return {
                "path": d.path,
                "rule_id": d.rule_id,
                "rule_name": rule.name if rule else "",
                "state": d.state,
                "subdirs": list(job.subdir_names) if job else [],
                "file_count": n_files,
                "total_bytes": n_bytes,
                "size_text": _human_size(n_bytes),
            }

        def task_view(t):
            job = next((j for j in self.engine.jobs_snapshot() if j.path == t.path), None)
            if job is not None:
                enc = job.encode_count
            else:
                # 重启后 task 是从 queue.json 恢复的，engine.jobs 空着 ——
                # 退回减法。skip_count 已包含"跳过的 + 复用成品的"，
                # 相减就是还要压的数量。
                enc = max(0, int(t.file_count or 0) - int(t.skip_count or 0))
            return {
                "id": t.id,
                "path": t.path,
                "subdirs": list(job.subdir_names) if job else [],
                "rule_id": t.rule_id,
                "rule_name": t.rule_name,
                "state": t.state,
                "checked": getattr(t, "checked", True),
                "file_count": t.file_count,
                # 「可压缩」优先按 job 的实时状态，没有 job 就 file - skip。
                # 注意 skip_count 的语义已包含复用成品，减法才对得上
                # （2026-12-12 之前这里直接给 0，导致重启后整列显示 0）。
                "encode_count": enc,
                "skip_count": t.skip_count,
                "total_bytes": t.total_bytes,
                "est_saved_bytes": t.est_saved_bytes,
                "done_count": t.done_count,
                "saved_bytes": t.saved_bytes,
                "failed_count": t.failed_count,
                # 已执行过「重新添加失败视频」：有值就显示"已重新添加"
                "failed_retried_id": t.failed_retried_id,
                # 拖拽文件建的任务：只含这几个文件（空 = 普通任务）
                "only_files": list(getattr(t, "only_files", None) or []),
                "reason": t.reason,
            }

        # 队列口径的合计：扫完的文件数、跳过数、预计/实际节省。
        # 页头统计条用这个，不用 engine.jobs 的口径 —— 后者把还没扫的
        # 路径也算进去，文件数是 0，显示出来是"合计 4 路径 · 0 文件"。
        pend = [t for t in store.tasks if t.state == jobstore.PENDING]
        run = [t for t in store.tasks if t.state == jobstore.RUNNING]
        done = [t for t in store.tasks if t.state == jobstore.DONE]
        # 统计条只算勾选的：没勾选的是"等待排队"，不执行也不占空间，
        # 数进去会和用户看到的"待执行 N"对不上。
        # 正在跑的那条无论勾没勾都要算 —— 它确实在跑。
        waiting = [t for t in pend + run if getattr(t, "checked", True)]

        # 路径 → job 的索引。下面「可压缩」要按 job 的文件状态算，
        # 每个任务都去 jobs 里线性找一遍没必要（几十条任务 × 几十个路径）。
        job_by_path = {j.path: j for j in self.engine.jobs_snapshot()}

        def _encode_of(t):
            job = job_by_path.get(t.path)
            if job is not None:
                return job.encode_count
            # 引擎里没有这个 job：重启后任务是从 queue.json 恢复的，
            # engine.jobs 是内存对象，重启后是空的。
            # 这时用 file_count - skip_count —— skip_count 是扫描时存下的
            # "这次不用动"的总数（跳过的 + 复用成品的），相减就是还要压的。
            # 直接返回 0 会让"可压缩"永远显示 0，而总数里明明有活干
            # 。
            return max(0, int(t.file_count or 0) - int(t.skip_count or 0))

        return {
            "drafts": [draft_view(d) for d in store.drafts],
            "tasks": [task_view(t) for t in store.tasks],
            "stats": store.stats(),
            "totals": {
                "paths": len(waiting),
                "paths_all": len(pend) + len(run),
                "files": sum(t.file_count for t in waiting),
                "skip": sum(t.skip_count for t in waiting),
                # 「可压缩」必须由任务对应的 job 按文件状态算。
                # 注意 t 是 QueueTask（队列记录），只有 file_count / skip_count
                # 这些扫描时存下的摘要，**没有 encode_count** ——
                # 直接写 t.encode_count 会 AttributeError（2026-12-11 踩过，
                # 表现为界面卡在"正在创建…"，因为整份快照抛异常了）。
                "encode": sum(_encode_of(t) for t in waiting),
                "size": _human_size(sum(t.total_bytes for t in waiting)),
                "estimated": _human_size(
                    sum(t.total_bytes - t.est_saved_bytes for t in waiting)),
                "saved": _human_size(sum(t.saved_bytes for t in done)),
                "done_files": sum(t.done_count for t in done),
            },
            "encoder": enc_name,
        }

    def check_disk_for_queue(self) -> Dict[str, Any]:
        """
        队列级空间检查，界面在场时才调。

        时机有两个（都是"人一定在"的时刻）：
          1. 点「开始压缩」之前
          2. 往队列添加新任务时（添加是人的操作）
        压缩进行中不再单独提示 —— 那时人可能已经走了，
        提示弹给空椅子没用，而且压完会自动关机。
        """
        try:
            data = self.engine.check_disk_space_queue()
        except Exception:
            logger.warn("check_disk_for_queue failed: "
                        + traceback.format_exc(limit=2))
            return {"ok": False, "groups": []}
        # 附上人话版的数字，前端不用自己换单位
        from .engine import _gb
        for g in data.get("groups", []):
            g["need_text"] = _gb(g["need"])
            g["free_text"] = _gb(g["free"])
            g["short_text"] = _gb(g.get("short", 0))
            g["count"] = len(g.get("tasks", []))
        return data

    def maybe_resume_on_start(self) -> Dict[str, Any]:
        """
        界面加载完后调用：开了「启动后自动继续」且队列有待执行任务就开跑。

        三个条件都要满足才动：
          1. 用户开了 resume_on_start
          2. 队列里还有**勾选着的**待执行任务（未勾选的不算 —— 那是用户
             故意留着的，替他开跑等于没经同意就开始压缩）
          3. 现在不是已经在跑

        故意不碰"暂停中"的状态：暂停是用户自己按的，重启后应该还停着。
        engine.start() 内部会处理暂停位的释放，但这里先判一下更稳妥。
        """
        run = self.engine.run
        if not getattr(run, "resume_on_start", False):
            return {"started": False, "reason": "disabled"}
        if self.engine.is_running:
            return {"started": False, "reason": "already_running"}

        try:
            pending = self.engine.job_store.pending_tasks(checked_only=True)
        except Exception:
            logger.warn("resume_on_start: 读队列失败: "
                        + traceback.format_exc(limit=2))
            return {"started": False, "reason": "queue_error"}

        if not pending:
            return {"started": False, "reason": "nothing_pending"}

        try:
            # 暂停位留着：用户上次是暂停退出的，这次不该自作主张开跑
            was_paused = self.engine.is_paused
            ok = self.engine.start()
            if ok and was_paused:
                self.engine.pause()
            self._mark_dirty()
            logger.event("resume on start", pending=len(pending),
                         started=bool(ok), paused=bool(was_paused))
            return {"started": bool(ok),
                    "reason": "paused" if was_paused else "ok",
                    "pending": len(pending)}
        except Exception:
            logger.warn("resume_on_start 启动失败: "
                        + traceback.format_exc(limit=2))
            return {"started": False, "reason": "error"}

    def start(self) -> Dict[str, Any]:
        # ffmpeg 缺失时不启动：defense in depth（按钮已禁用，这里再拦一道）
        try:
            from . import envcheck
            if not envcheck._run_version(config.FFMPEG):
                self._mark_dirty()
                return {"ok": False, "missing_env": True}
        except Exception:
            pass
        ok = self.engine.start()
        self._mark_dirty()
        return {"ok": bool(ok)}

    def pause(self) -> Dict[str, Any]:
        """
        暂停。**只暂停，不做切换**。

        2026-12-12 之前这里是"点了就翻转"（暂停↔继续），于是同一个按钮
        点两次就悄悄开始了压缩 —— 像个开关，不像暂停键，
        反直觉。现在暂停和继续是两个明确动作：
        暂停点这里，继续点工具栏的「继续压缩」（btn-start 在暂停态会换文案）。
        重复调用幂等，已经在暂停就直接返回。
        """
        if not self.engine.is_paused:
            self.engine.pause()
        self._mark_dirty()
        return {"ok": True, "paused": self.engine.is_paused}

    def resume(self) -> Dict[str, Any]:
        """
        继续压缩。和 pause() 配对，各自只做一件事。

        暂停后工具栏主按钮会变成「继续压缩」并调这个，不调 start() ——
        start() 是"开一批新的"，它会重置批次计数（done_count、started_at
        等），中途接着跑会把进度条清零。resume() 只放开闸门。
        """
        if self.engine.is_paused:
            self.engine.resume()
        self._mark_dirty()
        return {"ok": True, "paused": self.engine.is_paused}

    def _hw_summary(self) -> Dict[str, Any]:
        """本批次的硬件统计，给报告页用。取不到的项是 None。"""
        try:
            return {
                "enc": self.hw_stats.summary("enc"),
                "io": self.hw_stats.summary("io"),
                "speed": self.hw_stats.summary("speed"),
                # 折线图点列：[[进度%, 值], ...]；没数据为 None
                "points": {
                    k: self.hw_stats.points(k)
                    for k in ("enc", "io", "speed")
                },
                # 详细小窗用的显卡硬件点列（不进曲线）
                "hw_detail": {
                    k: self.hw_stats.points(k)
                    for k in getattr(self.hw_stats, "HWD_KEYS",
                                      ("dec", "temp", "power", "vram"))
                },
            }
        except Exception:
            return {"enc": None, "io": None, "speed": None,
                    "points": None, "hw_detail": None}

    def _hw_summary_for(self) -> Dict[str, Any]:
        """兼容别名（老调用点用这个名字）。"""
        return self._hw_summary()

    def set_rule(self, path: str, rule_id: str) -> Dict[str, Any]:
        """
        给某条路径指定规则，并只重扫这条路径。

        当前正在处理的路径不许换（会让同一路径里混着两套参数）；
        别的路径随时可以换 —— 它们在排队，改了也只影响自己。
        """
        ok, msg = self.engine.set_job_rule(path, rule_id)
        if ok:
            self._mark_dirty()
        return {"ok": ok, "message": msg, "applied": ok}

    # ---- 压缩规则 ----------------------------------------------------
    # 规则页的所有控件都走这里。每条规则是一套参数（见 presets.Rule），
    # 界面只改字段值，不自己算任何东西 —— 档位→CQ 的换算在 Rule.cq()。

    def rules(self) -> Dict[str, Any]:
        """全部规则 + 当前选中的那条，供规则页初始化。"""
        data = self._rules_payload()
        # 哪条路径占着哪条规则 —— 界面据此锁规则、锁路径下拉。
        # 并发只在单一路径内，所以这里最多一条。
        job = self.engine._active_job()
        data["busy_path"] = job.path if job else ""
        data["busy_rule"] = getattr(job.rule, "id", "") if job else ""
        return data

    def rule_of(self, rule_id: str) -> Dict[str, Any]:
        """取单条规则，切到别的那条时用。"""
        rule = self.engine.rules.get(rule_id)
        if not rule:
            return {"ok": False, "message": "规则不存在"}
        return {"ok": True, "rule": self._rule_payload(rule)}

    def set_rule_field(self, rule_id: str, field_name: str, value: Any) -> Dict[str, Any]:
        """
        改规则里的一个字段 —— **只改内存，不写盘**。

        界面是「选中 → 改 → 保存 / 取消」的手动保存模型（2026-11-29 定）。
        原来每改一个字段就落盘，中途想放弃也回不去了。

        白名单制：只接受 Rule 上真实存在、且界面确实开放的字段。
        这么做的原因是界面传什么就写什么的话，一个拼错的键会静默无效
        （JSON 里多出一个没人读的字段），排查起来非常费劲。
        """
        rule = self.engine.rules.get(rule_id)
        if not rule:
            return {"ok": False, "message": "规则不存在"}

        if field_name not in _RULE_EDITABLE:
            return {"ok": False, "message": f"字段不允许修改：{field_name}"}

        # 编码器要单独把住：界面上允许点不可用的格式（方便看说明），
        # 但不许存进规则 —— 否则压缩时必然失败，而且报错在很远的地方。
        if field_name == "encoder":
            items = {e["key"]: e for e in encoder_mod.available_encoders()}
            picked = items.get(str(value))
            if not picked or not picked["available"]:
                return {
                    "ok": False,
                    "message": "这台机器不支持该编码格式，无法保存",
                    "rejected": True,
                }

        # 采样方案：先处理「切到预设 / 切回自定义」，再写字段。
        # 切到预设：规则本体写入预设的点位，自定义存档原样保留（若还没有存档，
        # 先把当前这份记下来，切回时有处可回）。
        # 切回自定义：把存档写回规则；没有存档就沿用当前点位，不被刚离开的预设顶掉。
        if field_name == "sample_preset":
            _save_custom_sample(rule)
            _key = str(value)
            if _key == "custom":
                _apply_custom_sample(rule)
            elif _key in presets.SAMPLE_PRESET_MAP:
                presets.apply_sample_preset(rule, _key)

        # 内置默认规则允许改，但不允许删（见 RuleStore.remove）
        try:
            setattr(rule, field_name, self._coerce_rule_value(field_name, value))
        except Exception:
            logger.warn("set_rule_field failed: " + traceback.format_exc(limit=3))
            return {"ok": False, "message": "值不合法"}

        # 只改点数/点位时自动进入自定义（sample_preset / sample_custom 两个
        # 字段的开关已在上面处理完毕，不再动）。每段时长与点数/预设无关，
        # 不切模式 —— 在 2 点/4 点下改时长仍留在该预设。
        # 注意：自定义模式下 custom_clips / custom_positions 是权威来源，
        # 只改 sample_clips 不更新它的话会被 sanitize 拉回旧值 —— 这里同步过去。
        if field_name in ("sample_clips", "sample_positions"):
            rule.sample_custom = True
            if field_name == "sample_clips":
                rule.custom_clips = int(rule.sample_clips)
            elif field_name == "sample_positions":
                rule.custom_positions = [float(p) for p in (rule.sample_positions or [])]

        # 必须走一遍 sanitize：它在夹取非法值（比如 short_side 写成 99999）。
        # 不夹的话坏值会进 rules.json，下次压缩时才炸，排查起来很远。
        try:
            fixed, notes = presets.sanitize(rule)
            if notes:
                logger.warn("规则取值已夹取：" + "；".join(notes))
        except Exception:
            logger.warn("sanitize failed: " + traceback.format_exc(limit=3))
            notes = []

        # 不写 updated：那是"保存时间"，要等真正保存才更新
        dirty = self._is_dirty_against_disk(rule)
        self.engine.rules.dirty = dirty
        return {
            "ok": True,
            "message": "",
            "rule": self._rule_payload(rule),
            "notes": notes,      # 被夹取过就带说明，界面要提示
            "dirty": dirty,      # 改回原值时会是 False
        }

    def _is_dirty_against_disk(self, rule) -> bool:
        """
        当前这条规则和磁盘上那份比，参数是否真的有差别。

        只看**用户可编辑的字段**：updated 每次保存都会变、派生值不算数，
        拿整条 to_dict() 比会永远判定"有改动"。
        """
        base = self._saved_snapshot.get(rule.id)
        if base is None:
            return True
        now = {k: getattr(rule, k, None) for k in _RULE_EDITABLE}
        try:
            return json.dumps(now, sort_keys=True, default=str) != base
        except Exception:
            return True

    def _take_snapshot(self, rule) -> None:
        """记下这条规则"磁盘上"的样子，供后面的脏检查用。"""
        try:
            values = {k: getattr(rule, k, None) for k in _RULE_EDITABLE}
            self._saved_snapshot[rule.id] = json.dumps(
                values, sort_keys=True, default=str)
        except Exception:
            self._saved_snapshot.pop(rule.id, None)

    def save_rule(self, rule_id: str) -> Dict[str, Any]:
        """
        把当前编辑中的改动写进 rules.json。

        编辑期间改的是内存里的同一个 Rule 对象，所以这里只需落盘。
        """
        rule = self.engine.rules.get(rule_id)
        if not rule:
            return {"ok": False, "reason": "not_found"}
        # 保存这一刻再查一次占用：用户可能是打开编辑区之前这条规则还空着，
        # 改到一半正好有条用到它的路径开始跑了。只在打开时判断会漏掉这种情况。
        busy = self.engine._active_job()
        if busy is not None and getattr(busy.rule, "id", "") == rule_id:
            return {"ok": False, "reason": "in_use",
                    "message": i18n.t("tip.rule_in_use", path=busy.path)}
        if not rule.builtin:
            rule.updated = time.strftime("%Y-%m-%d %H:%M:%S")
        ok = self.engine.rules.save()
        if ok:
            self.engine.rules.dirty = False
            self._take_snapshot(rule)       # 磁盘现在就是这份
        self._mark_dirty()
        return {
            "ok": bool(ok),
            "message": "" if ok else "规则未能保存（文件写不进去）",
            "rule": self._rule_payload(rule),
            "dirty": False,
        }

    def cancel_rule(self, rule_id: str) -> Dict[str, Any]:
        """
        放弃编辑：从磁盘重新载入，把内存里改过的丢掉。

        重新载入整份文件而不是只回滚单条 —— 编辑期间规则列表本身
        可能已经被删/加过（保存过的新建、删除），整份重读最不容易出错。

        取消后要停在用户原本正在编辑的那条规则上：load() 会把 active_id
        恢复成上次保存时的值，而切换规则（select_rule）不落盘，
        所以这里重读后要把 active 还原成 rule_id（仍在磁盘上时）。
        """
        try:
            self.engine.rules.load()
        except Exception:
            logger.warn("cancel_rule 重载失败：" + traceback.format_exc(limit=3))
            return {"ok": False, "message": "取消失败"}
        self.engine.rules.dirty = False
        self._saved_snapshot.clear()
        target = self.engine.rules.get(rule_id)
        if target is None:
            # 这条规则在磁盘上已经不存在了（比如建了没保存就取消）
            target = self.engine.rules.active()
        else:
            # 停在用户正在编辑的这条上（切换规则不落盘，load() 会把它
            # 退回上次保存时的 active）
            self.engine.rules.set_active(target.id)
        self._mark_dirty()
        return {"ok": True, "rule": self._rule_payload(target),
                "active": target.id}

    def select_rule(self, rule_id: str) -> Dict[str, Any]:
        """切换当前编辑的规则。"""
        if not self.engine.rules.set_active(rule_id):
            return {"ok": False, "message": "规则不存在"}
        self._mark_dirty()
        return {"ok": True}

    def new_rule(self, name: str = "") -> Dict[str, Any]:
        """
        新建一条规则并选中它。

        新建**立即落盘**（和字段编辑不同）：新建是"创建了一个实体"，
        如果只在内存里，用户切走再回来它就消失了，很难理解。
        创建之后的具体参数改动仍然走手动保存。
        """
        rule = self.engine.rules.add_blank(name)
        if not rule:
            return {"ok": False, "message": "自定义规则已达上限（10 条）"}
        self.engine.rules.set_active(rule.id)
        self.engine.rules.save()
        self._take_snapshot(rule)
        self._mark_dirty()
        return {"ok": True, "rule": self._rule_payload(rule), "active": rule.id}

    def clone_rule(self, rule_id: str, name: str = "") -> Dict[str, Any]:
        rule = self.engine.rules.clone(rule_id, name)
        if not rule:
            return {"ok": False, "message": "复制失败（可能是已达上限）"}
        self.engine.rules.set_active(rule.id)
        self.engine.rules.save()
        self._take_snapshot(rule)
        self._mark_dirty()
        return {"ok": True, "rule": self._rule_payload(rule), "active": rule.id}

    def rename_rule(self, rule_id: str, name: str) -> Dict[str, Any]:
        busy = self.engine._active_job()
        if busy is not None and getattr(busy.rule, "id", "") == rule_id:
            # 占用中整条锁死：名字也不许改
            return {"ok": False, "reason": "in_use",
                    "message": i18n.t("tip.rule_in_use", path=busy.path)}
        ok, reason = self.engine.rules.rename(rule_id, name)
        if not ok:
            # 把原因代码交给界面翻译。以前无论什么原因都写
            # "默认规则不可改名"，重名 / 空名字也报这句（踩过）。
            return {"ok": False, "reason": reason}
        self.engine.rules.save()
        self._mark_dirty()
        return {"ok": True}

    def delete_rule(self, rule_id: str) -> Dict[str, Any]:
        busy = self.engine._active_job()
        if busy is not None and getattr(busy.rule, "id", "") == rule_id:
            return {"ok": False,
                    "message": i18n.t("tip.rule_in_use", path=busy.path)}
        ok, msg = self.engine.rules.remove(rule_id)
        if ok:
            self.engine.rules.save()
            self._mark_dirty()
        return {"ok": ok, "message": msg}

    def restore_default_rule(self, rule_id: str = "") -> Dict[str, Any]:
        """
        把当前选中的规则恢复成最初的样子。

        默认规则 → 出厂参数；自定义规则 → 新建时的模板。
        同样**只改内存**，等用户点保存才落盘 —— 恢复默认也是一次编辑。
        """
        target = rule_id or self.engine.rules.active().id
        rule = self.engine.rules.restore_rule(target)
        if rule is None:
            return {"ok": False, "message": "规则不存在"}
        # 恢复后的样子可能本来就和磁盘一致（没改过就点恢复默认），
        # 这时不该点亮保存按钮。
        dirty = self._is_dirty_against_disk(rule)
        self.engine.rules.dirty = dirty
        self._mark_dirty()
        return {"ok": True, "rule": self._rule_payload(rule), "dirty": dirty}

    def _coerce_rule_value(self, name: str, value: Any) -> Any:
        """把前端传来的值转成字段该有的类型。"""
        rule_type = type(getattr(presets.Rule, name, None)) if hasattr(
            presets.Rule, name) else None
        default = presets.Rule.from_dict({"id": "x", "name": "x"})
        current = getattr(default, name, None)

        if isinstance(current, bool):
            return bool(value)
        if isinstance(current, int):
            return int(round(float(value)))
        if isinstance(current, float):
            return float(value)
        if isinstance(current, str):
            return str(value)
        if isinstance(current, list):
            # 采样点位置等列表字段（前端传 JSON 数组）
            if isinstance(value, str):
                import json as _json
                value = _json.loads(value)
            if not isinstance(value, (list, tuple)):
                raise ValueError("需要数组")
            return [float(v) for v in value]
        return value

    def _rule_payload(self, rule) -> Dict[str, Any]:
        """规则 → 前端要的结构。把派生值也算好一起给，前端不做换算。"""
        encoder = self._resolved_encoder()
        data = rule.to_dict()
        data["cq"] = rule.cq(encoder)
        data["quality_label"] = rule.quality_label()
        data["skip_percent"] = rule.skip_saving_percent()
        # 内置默认规则的名字是系统起的、不是用户起的，界面按语言显示。
        # 存盘里仍是"默认规则"不改 —— 改了会让用户自己起的同名规则冲突。
        data["name_key"] = "web.rules.default_name" if rule.builtin else ""
        # 自定义滑条的范围跟着**这条规则自己的编码器**走，
        # 放在这里而不是 _rules_payload，切换编码器时才能立刻更新。
        enc = rule.encoder
        data["cq_range"] = list(config.CUSTOM_CQ_RANGE.get(
            enc, config.CUSTOM_CQ_RANGE["av1"]))
        data["cq_slider_range"] = list(config.SLIDER_RANGE.get(
            enc, config.SLIDER_RANGE["av1"]))
        data["sample_preset"] = presets.sample_preset_of(rule)
        if data["sample_preset"] == "custom":
            # 预设下（sample_custom=False）规则本体已是预设点位，自定义那份在
            # custom_* 存档里；界面要显示的是自定义那份。
            clips, pos, _ = _split_custom_sample(rule)
            data["sample_clips"] = clips
            data["sample_positions"] = pos
        return data

    def _rules_payload(self) -> Dict[str, Any]:
        store = self.engine.rules
        active = store.active()
        # 规则里存的编码器这台机器可能用不了（比如把规则文件从 40 系机器
        # 拷到 3060 上）。这时自动落到一个可用的组合并落盘 —— 否则界面会
        # 出现"选中的项是灰的"这种自相矛盾的状态，压缩时也必然失败。
        self._fallback_if_unavailable(active)
        # 只有还没有快照时才记（首次加载 / 取消后重读）。
        # 编辑途中反复刷新不能覆盖快照，否则脏检查永远为假。
        if active.id not in self._saved_snapshot:
            self._take_snapshot(active)
        return {
            "rules": [
                {"id": r.id, "name": r.name, "builtin": r.builtin,
                 # 内置规则的名字由系统起，界面按语言显示（存盘仍是原名）
                 "name_key": "web.rules.default_name" if r.builtin else ""}
                for r in store.rules
            ],
            "active": active.id,
            "rule": self._rule_payload(active),
            "encoder": self._resolved_encoder(),
            "encoder_label": self._encoder_label(),
            "encoders": self.encoder_options(),
            "encoder_labels": presets.ENCODER_LABELS,
            "encoder_modes": [
                {"key": k, "label": presets.ENCODER_MODE_LABELS[k]}
                for k in presets.ENCODER_MODES
            ],
            "custom_count": store.custom_count(),
            # 当前编码器的自定义 CQ 取值范围，给界面输入框的上下限
        }

    def _fallback_if_unavailable(self, rule) -> None:
        """
        当前规则指定的编码器本机不可用时，换一个能用的并写回。

        顺序：AV1 → HEVC → H.264，取第一个可用且能硬编的。
        硬编都不可用时退到有软件编码的那个。
        """
        items = {e["key"]: e for e in encoder_mod.available_encoders()}
        cur = items.get(rule.encoder)
        if cur and cur["available"]:
            return

        usable = [e for e in encoder_mod.available_encoders() if e["available"]]
        if not usable:
            return          # 一个都没有：留给编码阶段报错，界面全灰才对
        pick = usable[0]
        logger.warn(f"编码器 {rule.encoder} 在本机不可用，改为 {pick['key']}")
        prev_encoder, prev_mode = rule.encoder, rule.encoder_mode
        rule.encoder = pick["key"]
        if not pick["hw_ok"] and pick["sw_ok"]:
            rule.encoder_mode = "sw"
        try:
            self.engine.rules.save()
        except Exception as exc:
            # 保存失败时内存已改、磁盘没改 —— 下次启动会回到那个不可用的
            # 旧值，用户会以为"又坏了"。而且原来这里连日志都没有，
            # 排查时完全看不出规则被改过。
            logger.warn("规则回退后保存失败，已回滚内存：%s" % exc)
            rule.encoder, rule.encoder_mode = prev_encoder, prev_mode

    def _resolved_encoder(self) -> str:
        """当前规则指定的编码格式（av1 / hevc / h264）。"""
        return self.engine.rules.active().encoder

    def _encoder_label(self) -> str:
        rule = self.engine.rules.active()
        label = presets.ENCODER_LABELS.get(rule.encoder, rule.encoder.upper())
        mode = {"auto": "自动", "hw": "硬件编码", "sw": "软件编码"}.get(
            rule.encoder_mode, rule.encoder_mode)
        return f"{label} · {mode}"

    def encoder_options(self) -> List[Dict[str, Any]]:
        """
        界面上编码器下拉的选项，含可用性。

        不可用的编码器要返回 available=False 让界面禁用 ——
        让人选了再在编码阶段失败是最差的做法。
        """
        return encoder_mod.available_encoders()

    def set_auto_shutdown(self, on: bool) -> Dict[str, Any]:
        """
        完成后自动关机开关。压缩中也允许改 —— 这一项不碰正在跑的东西。
        """
        ok = self.engine.set_auto_shutdown(bool(on))
        self._mark_dirty()
        return {"ok": bool(ok), "message": "" if ok else "设置未能保存"}

    def shutdown_now(self) -> Dict[str, Any]:
        """用户点了倒计时浮窗上的「立即关机」。

        **只在倒计时进行中接受**：不接受"随时点一下就关机"这种调用，
        否则任何脚本误调都能把机器关掉。浮窗只有在倒计时期间才存在，
        所以这个限制不会影响正常使用。
        """
        owner = self._autoshutdown
        if owner is None or not owner.counting:
            logger.warn("shutdown_now rejected: not counting")
            return {"ok": False}
        # 起线程：关机流程会销毁窗口，在当前调用栈里做会把
        # pywebview 的 js-bridge 回调卡住，返回值送不回去
        threading.Thread(target=owner.shutdown_now, args=("user",),
                         name="vidslim-shutdown", daemon=True).start()
        return {"ok": True}

    def cancel_autoshutdown(self) -> Dict[str, Any]:
        """倒计时中点了「取消关机」。

        **不改开关**：用户可能只是这一次不想关，下次还想用这个功能。
        开关在开始倒计时那一刻已经自动复位了（见 autoshutdown 的说明）。
        """
        if self._autoshutdown is None:
            return {"ok": False}
        self._autoshutdown.cancel("user")
        return {"ok": True}

    # ---- 报告 --------------------------------------------------------

    # ---- 调试工具（config.DEBUG_TOOLS 关掉后界面上整块消失）----
    #
    # 假任务仅存在于内存，不写入 state.json / cache.json —— 调试前端时
    # 不能污染用户的真实处理记录。见 debugtools.py 开头的说明。

    def debug_make_report(self) -> Dict[str, Any]:
        """造一批假任务装进引擎。返回装了几条。"""
        from . import debugtools
        if not debugtools.enabled():
            return {"ok": False, "message": "调试工具已关闭"}
        try:
            n = debugtools.install(self.engine)
            self._mark_dirty()
            logger.event("debug fake jobs installed", count=n)
            return {"ok": True, "count": n}
        except Exception:
            logger.warn("debug_make_report failed: "
                        + traceback.format_exc(limit=3))
            return {"ok": False, "message": "生成失败"}

    def debug_clear_report(self) -> Dict[str, Any]:
        """清掉之前造的假任务。真实任务不受影响。"""
        from . import debugtools
        if not debugtools.enabled():
            return {"ok": False, "message": "调试工具已关闭"}
        try:
            n = debugtools.clear(self.engine)
            self._mark_dirty()
            logger.event("debug fake jobs cleared", count=n)
            return {"ok": True, "count": n}
        except Exception:
            logger.warn("debug_clear_report failed: "
                        + traceback.format_exc(limit=3))
            return {"ok": False, "message": "清除失败"}

    def debug_info(self) -> Dict[str, Any]:
        """界面用：调试工具是否可用 + 当前有几条假数据。"""
        from . import debugtools
        if not debugtools.enabled():
            return {"enabled": False, "count": 0}
        jobs = sum(1 for j in self.engine.jobs_snapshot()
                   if str(getattr(j, "path", "")).startswith(debugtools.FAKE_ROOT))
        # 队列与报告批次也算进"假数据"总量 —— 界面上说的是一整套，
        # 只数文件夹任务会让人以为没造成功（2026-12-13）
        rows = 0
        try:
            store = getattr(self.engine, "job_store", None)
            if store is not None:
                rows += sum(
                    1 for t in store.tasks
                    if str(getattr(t, "path", "")).startswith(
                        debugtools.FAKE_ROOT))
        except Exception:
            pass
        batches = 0
        try:
            st = getattr(self.engine, "state", None)
            if st is not None and hasattr(st, "batches"):
                batches = sum(1 for v in st.batches.values()
                              if isinstance(v, dict) and v.get("fake"))
        except Exception:
            pass
        return {"enabled": True, "count": jobs,
                "queue": rows, "batches": batches}

    # ---- 调试通道（前端 → 文件 → 助手，见 vidslim/debugtap.py）----
    #
    # 所有方法先查 debugtools.enabled() 再查通道开关。两处判断是有意为之：
    # 该通道可将 JS 执行权交出，增加一道检查是必要的。

    def _tap_guard(self) -> Optional[Dict[str, Any]]:
        """通道不可用时返回一个"拒绝"结果，可用时返回 None。"""
        from . import debugtools, debugtap
        if not debugtools.enabled():
            return {"ok": False, "allow_eval": False, "kinds": {},
                    "channel": False, "message": "调试工具已关闭"}
        st = debugtap.load_state()
        if not st.get("channel"):
            return {"ok": False, "allow_eval": False, "kinds": {},
                    "channel": False, "message": "调试通道未开启"}
        return None

    def debug_tap_state(self) -> Dict[str, Any]:
        from . import debugtools, debugtap
        if not debugtools.enabled():
            return {"ok": False, "channel": False, "allow_eval": False,
                    "kinds": {}, "stats": {}}
        st = debugtap.load_state()
        return {"ok": True, "channel": st["channel"],
                "allow_eval": st["allow_eval"], "kinds": st["kinds"],
                "stats": debugtap.stats()}

    def debug_tap_set(self, cfg: Any) -> Dict[str, Any]:
        """改通道配置。整份覆盖写，调用方给全量。"""
        from . import debugtools, debugtap
        if not debugtools.enabled():
            return {"ok": False, "message": "调试工具已关闭"}
        try:
            debugtap.save_state(cfg or {})
            st = debugtap.load_state()
            logger.event("debug tap config", channel=st["channel"],
                         eval=st["allow_eval"],
                         on=[k for k, v in st["kinds"].items() if v])
            return {"ok": True, "channel": st["channel"],
                    "allow_eval": st["allow_eval"], "kinds": st["kinds"]}
        except Exception:
            logger.warn("debug_tap_set failed: "
                        + traceback.format_exc(limit=2))
            return {"ok": False, "message": "保存失败"}

    def debug_tap_push(self, events: Any) -> Dict[str, Any]:
        """前端推来一批事件。"""
        from . import debugtap
        deny = self._tap_guard()
        if deny:
            return {"ok": False, "n": 0}
        try:
            n = debugtap.append_events(list(events or []))
            return {"ok": True, "n": n}
        except Exception:
            return {"ok": False, "n": 0}

    def debug_tap_poll(self) -> Dict[str, Any]:
        """
        前端轮询：有没有要执行的指令。

        **allow_eval 关着时永远返回空** —— 判定放在这里而不是只放前端，
        万一前端那份判断被改坏，后端这一层还能拦住。
        """
        from . import debugtap
        deny = self._tap_guard()
        if deny:
            return deny
        st = debugtap.load_state()
        if not st.get("allow_eval"):
            return {"ok": True, "cmd": None, "allow_eval": False}
        last = ""
        try:
            rows = debugtap.read_results(limit=1)
            if rows:
                last = str(rows[-1].get("id") or "")
        except Exception:
            pass
        cmd = debugtap.take_command(last_done=last)
        return {"ok": True, "cmd": cmd, "allow_eval": True}

    def debug_tap_result(self, cmd_id: str, ok: bool, value: Any,
                         err: str = "") -> Dict[str, Any]:
        from . import debugtap
        deny = self._tap_guard()
        if deny:
            return {"ok": False}
        try:
            debugtap.append_result(cmd_id, ok, value, err)
            return {"ok": True}
        except Exception:
            return {"ok": False}

    def debug_tap_clear(self) -> Dict[str, Any]:
        from . import debugtools, debugtap
        if not debugtools.enabled():
            return {"ok": False, "message": "调试工具已关闭"}
        try:
            s = debugtap.clear()
            logger.event("debug tap cleared", **s)
            return {"ok": True, "stats": debugtap.stats()}
        except Exception:
            return {"ok": False, "message": "清理失败"}

    def _report_from_state(self, path: str,
                           task_id: str = "") -> Dict[str, Any]:
        """
        引擎里没有这个 path 时，用 state.json 的完成记录拼一份报告。

        场景：任务已完成、软件重启过。queue.json 把任务恢复了，但
        `engine.jobs` 是内存对象，重启后是空的。这时用户点「查看报告」
        必须还能看到上次的结果 —— 报告的价值就在于"回头看"。

        task_id 是批次 id（"路径|起跑时刻"）时，只取那一批的文件：
        同一条路径跑过两次是两个批次，点哪一行就该看哪一批，
        否则两份报告内容完全一样（2026-12-13 加批次记录时一并修）。

        局限：state 里只存了汇总（action / 体积 / 耗时 / 备注），
        没有失败阶段，这个字段留空而不是编造。
        """
        # 用 '\\' 而不是 os.sep：这个项目的路径全是 Windows 形式（存盘时
        # 就是这么写的），而 os.sep 取决于**当前运行环境的**系统 ——
        # 在非 Windows 上跑测试时它会是 '/'，前缀就永远匹配不上
        # （2026-12-11 踩过，表现为报告页空着）。
        sep = "\\"
        base = path.rstrip("\\/")
        prefix = (base + sep).lower()
        rows = []
        ok = sk = er = 0
        # completed 是 {完整文件路径: 记录}。加锁快照一份再遍历，
        # 扫描/处理线程可能同时在改它
        try:
            store = self.engine.state
            with store._lock:
                recs = list(store.completed.items())
        except Exception:
            recs = []

        # 批次 id 形如 "路径|2026-12-13 05:00:00"。
        # 给了就只保留"这一批起跑之后、下一批起跑之前"的记录 ——
        # 否则同路径的两个批次会渲染出同一份明细。
        win_start, win_end = "", ""
        if task_id and "|" in task_id:
            try:
                batches = self.engine.state.batch_list()
                starts = [b.get("when") or "" for b in batches
                          if (b.get("path") or "").lower()
                          == os.path.abspath(path).lower()]
                starts = sorted(s for s in starts if s)
                start = task_id.split("|", 1)[1]
                win_start = start
                later = [s for s in starts if s > start]
                win_end = later[0] if later else ""
            except Exception:
                win_start = win_end = ""

        total_src = 0      # 压缩前总体积（字节）
        total_out = 0      # 压缩后总体积（只累加真压出来的；跳过/失败不算）
        for src, rec in recs:
            # 只取直接子文件，别把子目录的文件算进来
            if not str(src).lower().startswith(prefix):
                continue
            rest = str(src)[len(base) + 1:]
            if sep in rest or "/" in rest:
                continue
            # 限定在指定批次的时间窗内
            if win_start:
                when = rec.get("when") or ""
                if when < win_start or (win_end and when >= win_end):
                    continue

            action = (rec.get("action") or "")
            if action == "encoded":
                state, ok = "ok", ok + 1
            elif action == "failed":
                state, er = "err", er + 1
            elif action == "skipped":
                state, sk = "skip", sk + 1
            else:
                continue

            out_size = int(rec.get("out_size") or 0)
            src_size = int(rec.get("src_size") or 0)
            if state == "ok":
                total_src += src_size
                total_out += out_size
            # 耗时：2026-12-13 起 state 里会存每条文件的 elapsed。
            # 更早的记录没有这个字段，显示 "—" 而不是编一个数。
            secs = float(rec.get("elapsed") or 0)
            rows.append({
                "name": os.path.basename(src),
                "state": state,
                # 源体积直接从记录取，不用再探盘（文件可能已经不在了）
                "size": _human_size(int(rec.get("src_size") or 0)),
                "out_size": _human_size(out_size) if out_size else "—",
                "elapsed": (_human_duration(secs)
                            if secs > 0 else "—"),
                "error": rec.get("note") or "",
                "detail": "",
                "when": rec.get("when") or "",
            })

        if not rows:
            return {"ok": False, "files": [], "summary": {},
                    "reason": "no_record"}

        # 按记录时间倒序，最近处理的排在前面
        rows.sort(key=lambda r: r.get("when") or "", reverse=True)
        return {
            "ok": True,
            "files": rows,
            "summary": {"total": len(rows), "ok": ok, "skip": sk, "err": er,
                        "before_bytes": total_src, "after_bytes": total_out},
            "path": path,
            # 硬件峰值/谷值/平均：从持久化的批次记录取（2026-12-13 起）。
            # 取不到（2026-12-13 之前跑的批次）才退回内存里的本次统计，
            # 再取不到就是空，前端显示"—"。
            "hw": self._hw_for_path(path, task_id),
            # 这一批用的规则快照（2026-12-24 起）。老批次没记过 → {}，
            # 界面上那行显示空（不显示"—"占位）。
            "rule": self._rule_for_path(path, task_id),
            # 这些记录都是终态，没有"还在跑"的文件
            "finished": True,
            "from_state": True,
        }

    def _rule_for_path(self, path: str, task_id: str = "") -> Dict[str, Any]:
        """某批用的规则快照；没记录过返回 {}（老批次/没跑过）。"""
        try:
            target = os.path.abspath(path).lower()
            for b in self.engine.state.batch_list():
                if task_id and b.get("id") == task_id:
                    return dict(b.get("rule") or {})
                if (b.get("path") or "").lower() == target:
                    return dict(b.get("rule") or {})
        except Exception:
            pass
        return {}

    def _hw_for_path(self, path: str, task_id: str = "") -> Dict[str, Any]:
        """
        硬件指标：优先取指定批次，其次该路径最近一批，最后退回本次 session。

        报告要能"回头看"，所以指标必须落盘。
        老批次没有记录时退回内存统计 —— 至少同一个 session 里还看得到。
        """
        empty = {"enc": None, "io": None, "speed": None}

        def _pack(hw: Dict[str, Any]) -> Dict[str, Any]:
            # points 是折线图的点列（2026-12-23 起才有）。
            # 老数据没有这个键，返回 None —— 前端不画曲线。
            # hw_detail 是悬停小窗用的显卡硬件点列（2026-12-24 起）。
            return {
                "enc": hw.get("enc"),
                "io": hw.get("io"),
                "speed": hw.get("speed"),
                "points": hw.get("points") or None,
                "hw_detail": hw.get("hw_detail") or None,
            }

        def _pack_with_rule(hw: Dict[str, Any], rule: Dict[str, Any]):
            d = _pack(hw)
            if rule:
                d["rule"] = dict(rule)
            return d

        try:
            target = os.path.abspath(path).lower()
            for b in self.engine.state.batch_list():
                if task_id and b.get("id") == task_id:
                    hw = b.get("hw") or {}
                    if any(hw.get(k) for k in empty):
                        return _pack_with_rule(hw, b.get("rule") or {})
                if (b.get("path") or "").lower() == target:
                    hw = b.get("hw") or {}
                    if any(hw.get(k) for k in empty):
                        return _pack_with_rule(hw, b.get("rule") or {})
                    break          # 只看最近一批，没有就往下走
        except Exception:
            pass
        out = self._hw_summary() or empty
        return out

    def report_rows(self, path: str, task_id: str = "") -> Dict[str, Any]:
        """
        某条路径的文件级明细，给报告页用。

        task_id 给出时按任务取：报告的归属单位是任务，同一条路径跑过
        两次就是两份报告。不给 task_id 时退回按路径取（老入口兼容）。
        """
        job = next((j for j in self.engine.jobs_snapshot() if j.path == path), None)
        if not job:
            # 引擎里没有这条路径（重启后 queue.json 恢复了任务，但 jobs
            # 是内存对象，没重建）。这时从 state.json 的完成记录凑一份报告，
            # 否则「查看报告」返回 ok:false，前端静默什么都不显示 ——
            # 看起来就是"按钮点不了"。
            # task_id 在多批次场景下是批次 id，交给 _report_from_state
            # 按它挑出对应的那一条（否则同路径点哪行都是同一份报告）。
            return self._report_from_state(path, task_id)

        rows = []
        ok = sk = er = 0
        total_src = 0
        total_out = 0
        for t in job.tasks:
            state = _state_of(t.status)
            if state == "ok":
                ok += 1
                total_src += int(t.src_size or 0)
                total_out += int(t.out_size or 0)
            elif state == "skip":
                sk += 1
            elif state == "err":
                er += 1
            rows.append({
                "name": t.filename,
                "state": state,
                "size": _human_size(t.src_size),
                "out_size": _human_size(t.out_size) if t.out_size else "—",
                "elapsed": _human_duration(t.elapsed) if t.elapsed else "—",
                "error": t.error or "",
            })

        return {
            "ok": True,
            "files": rows,
            "summary": {"total": len(job.tasks), "ok": ok, "skip": sk, "err": er,
                        "before_bytes": total_src, "after_bytes": total_out},
            "path": job.path,
            # 硬件指标：优先取落盘的批次记录（按 path），没有才退内存的
            # 本次统计。以前只读 _hw_summary()（内存）—— 重启后内存是空的，
            # 假数据（只写 state.batches）也读不到，报告页的数值全变 "—"
            # 且画不出曲线（2026-12-23 修）。
            "hw": self._hw_for_path(job.path),
            # 规则快照：优先用这条 job 在扫描时拍下的规则（跑批中途改规则
            # 不影响历史描述），没有才退当前批次记录。
            "rule": (engine_mod._rule_snapshot(getattr(job, "rule", None),
                                               getattr(job, "encoder", "") or "")
                     or self._rule_for_path(job.path)),
            "finished": job.processed,
        }

    # ---- 设置 --------------------------------------------------------

    def _concurrency_suggested(self) -> Dict[str, int]:
        """
        本机显卡推算的并发建议值。探测失败时给空字典 —— 界面就不标「推荐」，
        比标一个错的强。
        """
        try:
            from . import gpu
            return gpu.suggested_defaults()
        except Exception:
            logger.warn("suggest concurrency failed: "
                        + traceback.format_exc(limit=2))
            return {}

    def _gpu_label(self) -> str:
        """显卡型号 + 算力，设置页拿它解释"为什么推荐这个数"。"""
        try:
            from . import gpu
            d = gpu.detect()
            name = d.get("name") or ""
            cap = d.get("cap")
            if name and cap is not None:
                return "%s · 算力 %g" % (name, cap)
            return name
        except Exception:
            return ""

    def settings(self) -> Dict[str, Any]:
        """当前设置值 + 数据清理的真实条数。"""
        run = self.engine.run
        counts = {}
        try:
            counts = self._data_counts()
        except Exception:
            logger.warn("data counts failed: " + traceback.format_exc(limit=2))

        return {
            "language": run.language,
            # 语言下拉的选项（每种语言用自己的文字写自己的名字）
            "languages": [
                {"key": k, "label": i18n.LANGUAGE_LABELS[k]}
                for k in i18n.LANGUAGES
            ],
            "encoder": run.encoder,
            "encode_concurrency": run.encode_concurrency,
            "probe_concurrency": run.probe_concurrency,
            "sample_concurrency": run.sample_concurrency,
            # 本机显卡推算出的建议值。界面上「（推荐）」按它来标，
            # 不写死 —— 4/8/4 是在作者那台 4070 Ti 上标定的，
            # 贴给所有用户并不成立。
            "concurrency_suggested": self._concurrency_suggested(),
            # 推算依据（"RTX 4070 Ti · 算力 8.9"），设置页显示给人看
            "gpu_label": self._gpu_label(),
            "priority": run.priority,
            "notify_max": run.notify_max,
            "shutdown_confirm_skip": bool(run.shutdown_confirm_skip),
            # 自启动以**快捷方式实际存不存在**为准：用户自己在资源管理器里
            # 删掉了，这里就返回 False，界面开关跟着变灰。不读 run.autostart。
            "autostart": self._autostart_enabled(),
            "autostart_path": self._autostart_path(),
            "resume_on_start": bool(run.resume_on_start),
            "theme": run.theme,
            "custom_bg": run.custom_bg,
            "custom_accent": run.custom_accent,
            "custom_text": run.custom_text,
            # 默认输出位置（软件安装目录）：规则选了"指定目录"但没选过
            # 具体目录时，成品落在这里的 vsOutput 下。给界面用来显示。
            "app_dir": config.APP_DIR,
            "output_dir_name": config.OUTPUT_DIR_NAME,
            "data_counts": counts,
            # 调试工具是否显示。关掉后前端整块不渲染（连侧栏跳转都没有）
            # 调试工具**代码是否在包里**。注意这不是"现在是否可见"：
            # 可见性由前端手势解锁决定（启动时一定隐藏，见 app.js 的
            # debugUnlock）。这里报 true 只是为了给前端一个"功能存在"的
            # 许可位，真正的显隐由 DEBUG_UNLOCKED 控制。
            "debug_tools": bool(getattr(config, "DEBUG_TOOLS", False)),
        }

    @staticmethod
    def _autostart_enabled() -> bool:
        try:
            from . import autostart
            return autostart.is_enabled()
        except Exception:
            logger.warn("autostart check failed: "
                        + traceback.format_exc(limit=2))
            return False

    @staticmethod
    def _autostart_path() -> str:
        try:
            from . import autostart
            return autostart.shortcut_path()
        except Exception:
            return ""

    def _data_counts(self) -> Dict[str, int]:
        from . import datafiles
        return datafiles.counts()

    def strings(self, lang: str = "") -> Dict[str, Any]:
        """
        把某一种语言的词表整份交给界面。

        一次性给全，前端就能本地换文字，切语言不必再回后端取。
        Web 界面只用到一部分 key，这里也只发那部分之外的全部 ——
        词表约 600 条，JSON 几十 KB，比按需往返简单得多。

        缺的 key 由前端回退中文（和后端 t() 的规则一致）。
        """
        code = lang or self.engine.run.language
        current = i18n._TABLES.get(code) or i18n._TABLES[i18n.DEFAULT_LANGUAGE]
        fallback = i18n._TABLES[i18n.DEFAULT_LANGUAGE]
        # 合并：当前语言优先，缺的回退中文
        merged = dict(fallback)
        merged.update(current)
        return {
            "lang": code if code in i18n._TABLES else i18n.DEFAULT_LANGUAGE,
            # 各语言的母语名，语言下拉用它重画（选项不跟界面语言翻译）
            "language_labels": dict(i18n.LANGUAGE_LABELS),
            "strings": merged,
        }

    def set_setting(self, key: str, value: Any) -> Dict[str, Any]:
        """改一项设置。返回 {ok, restart} —— 语言改动要提示重启。"""
        run = self.engine.run
        restart = False
        try:
            if key == "language":
                if value == run.language:
                    return {"ok": True, "restart": False}
                if value not in i18n.LANGUAGES:
                    return {"ok": False, "restart": False,
                            "message": "不支持的语言"}
                run.language = value
                # 2026-11-30 起 Web 界面即时切换，不再需要重启
                i18n.set_language(value)
            elif key == "encoder":
                run.encoder = value
            elif key in ("encode_concurrency", "probe_concurrency",
                         "sample_concurrency"):
                setattr(run, key, int(value))
            elif key == "priority":
                run.priority = value
            elif key == "shutdown_confirm_skip":
                # 纯界面偏好：开「完成后关机」时还弹不弹确认框。
                # 和 notify_max 一样直接存盘，不走 apply_runtime（那会触发重扫判断）。
                run.shutdown_confirm_skip = bool(value)
                store = self.engine.runtime
                store.replace(run)
                run.shutdown_confirm_skip = store.cfg.shutdown_confirm_skip
                store.save()
                self._mark_dirty()
                return {"ok": True, "restart": False}
            elif key == "notify_max":
                # 纯界面偏好：不碰编码器也不碰并发，直接存盘就行。
                # 走 apply_runtime 会触发重扫判断，白白让用户等一轮。
                run.notify_max = int(value)
                # 走 store 的 replace 才会做范围校验（4~12）；
                # 存进 engine.run 而不是 run 本身，否则内存里留着未校验的值
                store = self.engine.runtime
                store.replace(run)
                run.notify_max = store.cfg.notify_max
                store.save()
                self._mark_dirty()
                return {"ok": True, "restart": False}
            elif key == "autostart":
                # 真正生效的是启动文件夹里的快捷方式，不是这个布尔值。
                # 先动文件，成功了才记进配置 —— 否则界面显示"已开"但实际没开。
                from . import autostart
                want = bool(value)
                ok, msg = autostart.set_enabled(want)
                if not ok:
                    return {"ok": False, "restart": False, "message": msg}
                run.autostart = want
                store = self.engine.runtime
                store.replace(run)
                run.autostart = store.cfg.autostart
                store.save()
                self._mark_dirty()
                return {"ok": True, "restart": False}
            elif key == "resume_on_start":
                # 纯配置项：启动时才读，改完不用做别的
                run.resume_on_start = bool(value)
                store = self.engine.runtime
                store.replace(run)
                run.resume_on_start = store.cfg.resume_on_start
                store.save()
                self._mark_dirty()
                return {"ok": True, "restart": False}
            elif key in ("theme", "custom_bg", "custom_accent", "custom_text"):
                # 配色：纯界面偏好，不碰编码参数，直接存盘。
                # 值由 runtime.sanitize 校验（theme 必须在枚举里，
                # 颜色必须是 #rrggbb），这里不做二次判断。
                setattr(run, key, value if isinstance(value, str) else "")
                store = self.engine.runtime
                store.replace(run)
                setattr(run, key, getattr(store.cfg, key))
                store.save()
                self._mark_dirty()
                # 回传规整后的值，前端据此更新取色器
                return {"ok": True, "restart": False,
                        "value": getattr(run, key)}
            else:
                return {"ok": False, "restart": False}

            self.engine.apply_runtime(run)
            self._mark_dirty()
            return {"ok": True, "restart": restart}
        except Exception:
            logger.warn("set_setting failed: " + traceback.format_exc(limit=2))
            return {"ok": False, "restart": False}

    def clear_completed(self, with_reports: bool = False) -> Dict[str, Any]:
        """
        批量清理已完成的任务。

        用户的诉求：已完成且确认过的任务对他没意义了，要能一次清干净。
        with_reports 由二次确认里的勾选决定（默认不勾）：
        · False —— 只删队列里的已完成行，处理报告还留着
        · True  —— 连该路径的完成记录和批次记录一起删，报告页也会空掉

        **只动 state == DONE 的**。正在跑、待执行、失败的一条都不碰 ——
        失败的任务用户可能还要看原因。
        """
        store = self.engine.job_store
        try:
            gone = store.remove_done()
        except Exception:
            logger.warn("clear_completed failed: " + traceback.format_exc(limit=2))
            return {"ok": False, "tasks": 0, "files": 0, "batches": 0}

        paths = []
        seen = set()
        for t in gone:
            # 按路径摘**一条** job，不用 remove_folder —— 后者按路径移除
            # 全部同名 job，万一还挂着一条待执行任务就会被误删。
            self.engine.drop_job(t.path)
            key = os.path.abspath(t.path).lower()
            if key not in seen:
                seen.add(key)
                paths.append(t.path)

        counts = {"files": 0, "batches": 0}
        if with_reports and paths:
            try:
                counts = self.engine.state.forget_paths(paths)
            except Exception:
                logger.warn("forget_paths failed: "
                            + traceback.format_exc(limit=2))

        store.save()
        try:
            self.engine.state.save()
        except Exception:
            pass
        self._mark_dirty()
        return {
            "ok": True,
            "tasks": len(gone),
            "files": counts.get("files", 0),
            "batches": counts.get("batches", 0),
        }

    def clear_unchecked(self) -> Dict[str, Any]:
        """
        批量清空「待执行」页里所有未勾选的任务。

        界面上未勾选 = 等待排队、不参与执行的那批。只删这些（状态为待执行的），
        正在跑的、已勾选的、已完成的都不动。与逐条删除行为一致：
        同时把引擎里的 job 摘掉，避免统计条数字残留。
        """
        store = self.engine.job_store
        try:
            gone = store.remove_unchecked()
        except Exception:
            logger.warn("clear_unchecked failed: " + traceback.format_exc(limit=2))
            return {"ok": False, "tasks": 0}

        for t in gone:
            # 与 remove_task 一致：按路径摘 job（同一路径不会有第二条待执行任务，
            # has_task_for 保证过），采样缓存保留，重新加回来免重采。
            self.engine.remove_folder(t.path)

        store.save()
        self._mark_dirty()
        return {"ok": True, "tasks": len(gone)}

    def clear_data(self, kinds: List[str]) -> Dict[str, Any]:
        """
        清理勾选的数据类型。

        清「处理进度」时会**连带清掉调试假数据**：假数据的批次记录就存在
        progress 里，而假任务留在引擎里会被 reload_after_clear 当成真实路径
        重新扫描。所以这里一并摘掉，用户不需要额外点「清除假数据」。
        """
        from . import datafiles
        try:
            fake = 0
            if "state" in (kinds or []):
                # 先摘假任务/假队列，再让 reload_after_clear 重载状态
                fake = engine_mod._drop_fake_jobs(self.engine)
            n = datafiles.clear(kinds)
            self.engine.reload_after_clear()
            self._mark_dirty()
            if fake:
                logger.event("fake data dropped with clear_data", count=fake)
            return {"ok": True, "cleared": n, "fake": fake}
        except Exception:
            logger.warn("clear_data failed: " + traceback.format_exc(limit=2))
            return {"ok": False, "cleared": 0, "fake": 0}

    # ---- 窗口控制 ----------------------------------------------------
    # 界面是无边框的，窗口按钮画在页面上，必须由这里转成真实操作。
    # 不加的话点了没反应（而且系统标题栏也被 frameless 去掉了）。

    def win_minimize(self) -> Dict[str, Any]:
        if self._window:
            self._window.minimize()
        return {"ok": True}

    def win_toggle_max(self) -> Dict[str, Any]:
        """
        最大化 / 还原。返回当前是否最大化，供界面切换按钮图标。

        不用 toggle_fullscreen：那是全屏（盖住任务栏），与"最大化"不是一回事。

        **不能用 self._window.state 判断当前状态**：我们接管了 WM_NCCALCSIZE
        之后，pywebview 记录的状态和系统真实状态会脱节 —— 表现为最大化一次
        之后就再也还原不了（按钮点了只会在"最大化"上重复），从托盘重新
        显示时也带着错的状态（踩过）。
        改成直接问系统 IsZoomed，那是唯一可靠的依据。
        """
        if not self._window:
            return {"ok": False, "maximized": False}
        try:
            hwnd = getattr(self, "_win_hwnd", 0) or self._find_main_hwnd()
            if hwnd:
                user32 = ctypes.windll.user32
                SW_MAXIMIZE, SW_RESTORE = 3, 9
                if user32.IsZoomed(ctypes.c_void_p(hwnd)):
                    user32.ShowWindow(ctypes.c_void_p(hwnd), SW_RESTORE)
                    return {"ok": True, "maximized": False}
                user32.ShowWindow(ctypes.c_void_p(hwnd), SW_MAXIMIZE)
                return {"ok": True, "maximized": True}

            # 拿不到句柄才退回 pywebview 的接口
            state = self._window.state
            if state == "maximized":
                self._window.restore()
                return {"ok": True, "maximized": False}
            self._window.maximize()
            return {"ok": True, "maximized": True}
        except Exception:
            logger.warn("maximize failed: " + traceback.format_exc(limit=2))
            return {"ok": False, "maximized": False}

    def _find_main_hwnd(self) -> int:
        """按标题 + 可见 + 宽度找主窗口（托盘窗口同名，靠尺寸区分）。"""
        try:
            import ctypes
            u = ctypes.windll.user32
            best = []
            WNDENUMPROC = ctypes.WINFUNCTYPE(
                ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

            def cb(h, _):
                buf = ctypes.create_unicode_buffer(256)
                u.GetWindowTextW(h, buf, 256)
                if buf.value != config.APP_NAME or not u.IsWindowVisible(h):
                    return 1
                r = (ctypes.c_long * 4)()
                u.GetWindowRect(h, ctypes.byref(r))
                if r[2] - r[0] >= 400:
                    best.append((r[2] - r[0], h))
                return 1

            u.EnumWindows(WNDENUMPROC(cb), 0)
            if best:
                best.sort(reverse=True)
                self._win_hwnd = int(best[0][1])
                return self._win_hwnd
        except Exception:
            pass
        return 0

    def win_is_maximized(self) -> Dict[str, Any]:
        """
        当前是否最大化。界面在显示 / 从托盘恢复后要重新问一次，
        否则按钮图标会停在错的状态（踩过）。
        """
        try:
            import ctypes
            hwnd = getattr(self, "_win_hwnd", 0) or self._find_main_hwnd()
            if hwnd:
                return {"ok": True, "maximized": bool(
                    ctypes.windll.user32.IsZoomed(ctypes.c_void_p(hwnd)))}
            return {"ok": True,
                    "maximized": self._window.state == "maximized"}
        except Exception:
            return {"ok": False, "maximized": False}

    def win_close(self) -> Dict[str, Any]:
        if self._window:
            self._window.destroy()
        return {"ok": True}

    def win_drag(self) -> None:
        """
        拖动标题栏移动窗口。

        frameless 下没有系统标题栏可拖，界面按下标题栏时调这个。
        pywebview 的 easy_drag 已经覆盖大部分情况，这里留作补充。
        """
        return None

    def log(self, text: str) -> None:
        """前端调试输出转进日志。"""
        logger.info(f"[ui] {text}")

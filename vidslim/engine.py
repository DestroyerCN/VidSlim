# -*- coding: utf-8 -*-
"""
任务调度引擎。

职责：
  - 扫描路径 → 探测 → 采样（带缓存复用）→ 生成处理方案
  - 多路并发派发任务，支持暂停 / 取消 / 断点续跑
  - 跳过的文件复制进输出目录，失败的文件也复制（保证输出目录不缺文件）
  - 单个文件出错不中断整批

线程模型：
  主线程（GUI）只读写状态；一个派发线程负责把任务喂给线程池；
  N 个工作线程执行编码。所有共享状态用一把 RLock 保护。
"""

import json
import os
import queue
import re
import shutil
import statistics
import threading
import traceback
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

# 注意不要在这里 import report —— 它反过来引用本模块的 FileTask/Status，
# 顶层互相 import 会形成环。用到它的地方在函数内部 import。
from . import cache as cache_mod
from . import hwstats
from . import (config, encoder, failure, i18n, logger, presets, probe,
               jobstore, rules, runtime, sampler, verify)


def _file_size(path: str) -> int:
    """取文件大小，取不到就是 0（不像 os.path.getsize 那样抛异常）。"""
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _worth_keeping(src_size: int, out_size: int, rule=None) -> bool:
    """
    压完的体积值不值得换掉原文件。

    省不到 min_saving（默认 5%）的，说明源本身已经够紧凑 —— 换上有损重编码的
    版本只是白丢一点画质，留原文件更划算。这类文件不算失败，算"跳过"。
    体积取不到（0）时没法判断，按"值得"处理，交回原来的流程。
    """
    if not src_size or not out_size:
        return True
    if out_size >= src_size:
        return False
    need = float(rule.min_saving) if rule is not None else config.MIN_SAVING_RATIO
    return (src_size - out_size) / src_size >= need


def _only_size_issue(verification) -> bool:
    """校验不过的原因是不是**只有**"体积没变小"这一条。"""
    issues = verification.severe_issues
    return bool(issues) and all(i.field == i18n.t("field.size") for i in issues)


def _media_is_broken(media: Any) -> bool:
    """
    缓存里这条探测结果是"失败"吗。

    失败结果**不该被复用**：文件被重新拷好之后，缓存还记着上次的失败，
    用户会看到"明明换了好文件还是失败"。而且旧版失败文案写得含糊
    （"命令执行失败（退出码 1）"），固化下来就再也改不动了。
    """
    if isinstance(media, dict):
        return bool(media.get("probe_error"))
    return bool(getattr(media, "probe_error", ""))


def _looks_incompressible(note: str) -> bool:
    """
    识别旧版本留下的"压完没变小"记录：这类不算故障，按"压不动"处理。

    判据收紧到"唯一的问题就是体积"：多条问题是用「；」拼的，只要还夹着
    别的（时长、音轨…）就是真失败。

    **不能用 `i18n.t("engine.verify_failed")` 整条去 split** —— 它带
    `{detail}`，不传参拿到的是模板原文，split 必然落空。这里按语言分别取
    "前缀"和"体积"两个词比对，几种语言都试（旧记录可能是别的语言）。
    """
    if not note:
        return False
    for code in i18n.LANGUAGES:
        size_word = i18n.t("field.size", lang=code)
        prefix = i18n.t("engine.verify_failed", lang=code, detail="")
        if size_word not in note:
            continue
        body = note.split(prefix, 1)[-1]
        parts = [p for p in re.split(r"[;；]", body) if p.strip()]
        if len(parts) == 1 and parts[0].strip().startswith(size_word):
            return True
    return False


def _record_is_stale(record: Dict[str, Any]) -> bool:
    """
    这条历史失败记录该不该丢掉。

    两类"产物不存在"必须分开处理，混在一起会误伤：

      · **输出目录整个没了** → 用户主动删的。这条记录对现在毫无意义，
        丢掉并当"没处理过"，否则用户一添加路径就顶着几个红字。
      · **输出目录还在、只有产物没了** → 多半是上次跑到一半被关机/强杀，
        或者用户把成品搬走了。这种情况**不能静默丢弃**：要让人看到
        "上次没跑完"，所以保留记录（回退到"上一次失败"的展示）。

    判据与 `TaskState.is_done()` 同口径（`out` 有值且文件不存在），
    多了一层"父目录是否存在"的区分。
    """
    out = record.get("out") or ""
    if not out or os.path.isfile(out):
        return False
    # 产物不在：再看看它该在的那个输出目录还在不在
    return not os.path.isdir(os.path.dirname(out))


def _record_was_interrupted(record: Dict[str, Any]) -> bool:
    """
    产物不在、但输出目录还在 —— 判断成"上次跑到一半被打断"。

    这就是 `_record_is_stale()` 之外的另一半：文件没了但目录在，说明不是
    用户把整个 vsOutput 删了，更可能是关机/强杀时产物还没写完，或者用户
    把成品搬去了别处。两种都应当重做，且**要留提示**，不能当成"已完成"。
    """
    out = record.get("out") or ""
    if not out or os.path.isfile(out):
        return False
    return os.path.isdir(os.path.dirname(out))


def _stage_from_error(text: str) -> str:
    """
    从一条失败记录里认出"哪一步"失败的。

    现在的记录是「阶段　原因」的格式；很老的记录只有原因，认不出就返回空
    —— 界面上不显示阶段而已，原因照样在。
    """
    if not text:
        return ""
    head = str(text).split("　", 1)[0].strip()
    # 阶段名是 i18n 的（随界面语言变），所以按**当前语言**的写法反查
    for key in failure.STAGES:
        if failure.label(key) == head:
            return key
    return ""


# --------------------------------------------------------------------------
# 任务模型
# --------------------------------------------------------------------------

def _same_scope(job, only_files) -> bool:
    """
    job 与「一组文件清单」是否属于同一范围。

    普通任务 only_files 为空；拖拽文件建的任务带着文件清单。
    同 path 可以并存两条 job（普通 + 文件），找的时候必须用这个区分，
    否则会拿错 job（2026-12-18 为「拖文件建任务」加的）。
    """
    a = tuple(sorted(os.path.abspath(p).lower() for p in (only_files or [])))
    b = tuple(sorted(os.path.abspath(p).lower()
                     for p in (getattr(job, "only_files", None) or [])))
    return a == b


def _find_job(jobs, path, only_files=None):
    """在 jobs 里按 path 找 —— 有 only_files 时按范围精确匹配。"""
    for j in jobs:
        if j.path == path and _same_scope(j, only_files):
            return j
    return None


def _rule_snapshot(rule, encoder: str = "") -> dict:
    """
    把一条规则压成报告里「本次使用的规则」那行要的几个字段。

    只留用户看得懂、且跟这次压缩结果直接相关的：
    编码器 / 画质档位与 CQ / 分辨率上限 / 帧率上限 / 音频码率 / 声道 /
    字幕。**不含**输出位置、跳过处理这类"操作选项" —— 用户关心的是
    "这批片子按什么参数压的"，不是"产物放哪、跳过时怎么办"。
    """
    if rule is None:
        return {}
    try:
        enc = encoder or getattr(rule, "encoder", "") or ""
        return {
            "encoder": getattr(rule, "encoder", "") or enc,
            "quality": getattr(rule, "quality", "") or "",
            "cq": int(rule.cq(enc)) if hasattr(rule, "cq") else 0,
            "short_side": int(getattr(rule, "short_side", 0) or 0),
            "fps_cap": float(getattr(rule, "fps_cap", 0.0) or 0.0),
            "audio_bitrate": getattr(rule, "audio_bitrate", "") or "",
            "audio_channels": getattr(rule, "audio_channels", "") or "",
            "subtitle": getattr(rule, "subtitle", "") or "",
        }
    except Exception:
        return {}


class Status:
    PENDING = "pending"
    ENCODING = "encoding"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class FileTask:
    """一个文件的处理任务。"""

    src_path: str
    folder: str
    out_dir: str
    info: Optional[probe.MediaInfo] = None
    plan: Optional[rules.Plan] = None

    out_path: str = ""
    status: str = Status.PENDING
    progress: float = 0.0
    error: str = ""
    note: str = ""

    # 失败的三件套：哪一步出的错、ffmpeg 退出码、详情文件在哪。
    # 报告只显示一行摘要，完整的报错原文在 detail 指向的 txt 里。
    stage: str = ""          # failure.PROBE / ENCODE / VERIFY / WRITE / INTERNAL
    exit_code: Optional[int] = None
    detail: str = ""         # logs\failures\<文件名>.txt
    retries: int = 0         # 已经自动重试过几次
    final: bool = False      # 终态失败：本轮不再自动重试（只能手动「重试失败的文件」）
    from_last_run: bool = False   # 这个失败是上次运行留下的（重开软件恢复出来的）

    src_size: int = 0
    out_size: int = 0
    # 本次是否真的往输出目录写了文件。跳过策略为 skip 时保持 False，
    # 完成记录就不带产物路径 —— 否则 is_done() 会因文件不存在判成未完成。
    out_written: bool = False
    elapsed: float = 0.0
    speed: float = 0.0
    frames: int = 0
    vmaf: Optional[float] = None

    @property
    def filename(self) -> str:
        return os.path.basename(self.src_path)

    @property
    def will_encode(self) -> bool:
        return bool(self.plan and self.plan.will_encode)

    @property
    def duration(self) -> float:
        return self.info.duration if self.info else 0.0

    @property
    def saved_bytes(self) -> int:
        if self.status in (Status.DONE, Status.SKIPPED) and self.src_size and self.out_size:
            return max(0, self.src_size - self.out_size)
        return 0


@dataclass
class FolderJob:
    """一个路径（一个文件夹）的处理任务。"""

    path: str
    tasks: List[FileTask] = field(default_factory=list)
    status: str = "new"          # new / scanning / ready / running / done / error
    error: str = ""
    processed: int = 0
    scan_done: int = 0
    scan_total: int = 0
    scan_stage: str = ""
    # 当前正在探测/采样的文件（完整路径），界面状态栏显示用。
    # 并发时会互相覆盖，但状态栏只需要"知道在动"，取任一即可。
    scan_current: str = ""
    # 分级采样统计：粗算直接得出结果的数量、实际调用 ffmpeg 采样的数量
    coarse_count: int = 0
    sample_count: int = 0
    # 当前层里还有子文件夹 —— 本工具不会进去，界面上用橙色提醒
    # （输出目录 vsOutput 不算，见 probe.list_subdirs）
    subdir_names: List[str] = field(default_factory=list)
    # 输出目录的情况（路径下有 vsOutput = 以前处理过）
    has_output: bool = False     # vsOutput 是否存在
    reused_count: int = 0        # 本次直接复用、没再采样的成品数
    temp_removed: int = 0        # 清掉的上次中断留下的半成品数
    # 这条路径用哪条规则（id）。空 = 跟随"当前选中的规则"。
    # 扫描时按它取一份快照存进下面的 rule，之后跑批不再变。
    rule_id: str = ""
    # 用户取消了这次扫描。采样循环看到就开始收尾，已扫的部分不留。
    scan_cancelled: bool = False
    # 扫描这个路径时用的规则（快照）。跑批过程中不再变 ——
    # 用户改了规则必须重新扫描，见 Engine.apply_rule()。
    rule: Any = None
    # 扫描时用的编码器（快照，av1 / hevc）。编码器在应用配置里，改它要重扫。
    encoder: str = ""
    # 扫描时的编码并发（快照），只用于估算耗时；0 = 用引擎当前值
    encode_concurrency: int = 0
    # 拖拽文件建的任务（2026-12-18）：只处理这几个文件，不列整个目录。
    # 空 = 普通任务（处理 path 这一层全部视频）。
    # 同 path 可能同时存在普通 job 和文件 job —— 查找时要按这个字段区分。
    only_files: List[str] = field(default_factory=list)

    @property
    def has_subdirs(self) -> bool:
        return bool(self.subdir_names)

    @property
    def resume_hint(self) -> str:
        """
        一句话说清"这个路径上次处理到哪了"。

        路径下存在 vsOutput 就说明处理过，但处理过 ≠ 处理完了：
        闪退、暂停、关窗口都会留下一个做了一半的输出目录，用户需要知道。
        """
        if not self.has_output:
            return ""
        total = self.total_files
        done = self.processed
        parts = []
        if total and done >= total:
            parts.append(i18n.t("resume.done_all", n=self.reused_count))
        elif done:
            parts.append(i18n.t("resume.partial", done=done, total=total,
                                n=self.reused_count))
        else:
            parts.append(i18n.t("resume.mismatch"))
        if self.temp_removed:
            parts.append(i18n.t("resume.temp_removed", n=self.temp_removed))
        # 产物没写完（上次被打断）的文件数：单列出来，否则用户只看到
        # "上次处理到 13/45"，不知道其中几个其实要重做
        interrupted = sum(1 for t in self.tasks
                          if getattr(t, "was_interrupted", False))
        if interrupted:
            parts.append(i18n.t("resume.interrupted", n=interrupted))
        return "　".join(parts)

    def output_base(self) -> str:
        """
        成品目录的"上一层"：用户选的那个目录，或者默认的安装目录。

        `output_mode == custom` 但没选过目录时用软件安装目录 —— 这样用户
        切到"指定目录"立刻就有个可见的落点，而不是什么都不发生。
        """
        rule = self.rule
        if getattr(rule, "output_mode", "source") == "custom":
            base = (getattr(rule, "output_dir", "") or "").strip()
            return base or config.APP_DIR
        return self.path

    @property
    def out_dir(self) -> str:
        """
        成品目录。

        规则选了「指定目录」时，在那个目录下**再建一层 vsOutput**，
        不把成品直接摊在所选目录里 —— 那个目录可能是桌面、下载区，
        摊一地很难收。两种模式的目录名一致，用户看着也统一。
        规则还没绑定（扫描前）时按源文件夹处理。
        """
        return os.path.join(self.output_base(), config.OUTPUT_DIR_NAME)

    @property
    def failed_dir(self) -> str:
        return os.path.join(self.out_dir, config.FAILED_DIR_NAME)

    # ---- 汇总（界面列表用） ----

    @property
    def total_files(self) -> int:
        return len(self.tasks)

    @property
    def encode_count(self) -> int:
        """
        扫描阶段给「计划要压」的数量；跑完后给实际成功的数量。

        两者会不同：计划要压的文件里有一部分压完发现省得太少（闸门 2），
        会改判成跳过。列表和报告必须同口径，否则数字对不上。

        **必须排除已经有终态的文件**：复用输出目录里的成品时，
        `plan.will_encode` 还是扫描时算的 True，但 status 已经改成
        DONE/SKIPPED 了。只看 plan 的话，界面会一直显示"还有 N 个待压缩"，
        点开始却什么都不发生（2026-12-11 用户报的"任务无法开始"就是这个）。
        """
        if self.status == "done":
            return sum(1 for t in self.tasks if t.status == Status.DONE)
        return sum(1 for t in self.tasks
                   if t.plan and t.plan.will_encode
                   and t.status == Status.PENDING)

    @property
    def skip_count(self) -> int:
        """
        「已跳过」列：体积达标不压的 + 以前压过成品还在的。

        两者对用户是同一件事 —— **这次不需要动它**。分开展示会让
        「文件总数 - 可压缩 - 跳过」剩下一个说不清去向的数：用户看到
        5 / 0 / 4，会问"还有一个文件去哪了"（2026-12-11 报的）。
        合起来算，三个数就能对上。

        口径与 encode_count 对称：扫描阶段是计划值，跑完是实际跳过数。
        """
        if self.status == "done":
            return sum(1 for t in self.tasks if t.status == Status.SKIPPED)
        return sum(1 for t in self.tasks
                   if t.status == Status.SKIPPED
                   # 以前压过、成品还在：复用成 DONE，同样"这次不用动"
                   or t.status == Status.DONE
                   or (t.status == Status.PENDING
                       and t.plan and not t.plan.will_encode))

    @property
    def total_duration(self) -> float:
        return sum(t.duration for t in self.tasks)

    @property
    def total_size(self) -> int:
        return sum(t.info.size if t.info else 0 for t in self.tasks)

    @property
    def estimated_size(self) -> int:
        total = 0
        for task in self.tasks:
            if task.status in (Status.DONE, Status.SKIPPED) and task.out_size:
                # 已经完成的用产物真实体积 —— 比任何预估都准
                total += task.out_size
                continue
            if not task.plan:
                continue
            if task.plan.will_encode:
                total += task.plan.skip.estimated_size or task.info.size
            else:
                total += task.info.size
        return total

    @property
    def estimated_seconds(self) -> float:
        """按采样实测速度累加估算总耗时（已折算并发）。"""
        total = 0.0
        for task in self.tasks:
            if not (task.plan and task.plan.will_encode):
                continue
            if not (task.info and task.info.video):
                continue
            speed = getattr(task, "sample_speed", 0.0)
            if speed > 0:
                total += sampler.estimate_seconds(
                    task.info.total_frames, speed, task.info.video.fps,
                    self.encode_concurrency or config.CONCURRENCY)
        return total


# --------------------------------------------------------------------------
# 引擎
# --------------------------------------------------------------------------

class Engine:
    """任务调度引擎。GUI 通过回调感知变化，所有公开方法都可跨线程调用。"""

    def _migrate_skip_action(self) -> None:
        """
        2026-11-25 起「跳过处理」归压缩规则，旧版本存在 runtime.json 里。

        只在 rules.json 里还没有这个键时搬一次，避免覆盖用户已设的规则；
        搬完把 runtime.json 重写一遍，遗留字段自然消失。
        """
        try:
            with open(self.runtime.path, encoding="utf-8") as fh:
                legacy = json.load(fh).get("skip_action")
        except (OSError, ValueError):
            return
        if legacy not in presets.SKIP_ACTIONS:
            return
        try:
            with open(self.rules.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        if any(isinstance(r, dict) and "skip_action" in r
               for r in (data.get("rules") or [])):
            return
        for rule in self.rules.rules:
            rule.skip_action = str(legacy)
        self.rules.save()
        self.runtime.save()

    def __init__(self, sample_cache=None, state=None, rule_store=None,
                 runtime_store=None, job_store=None):
        self.cache = sample_cache or cache_mod.SampleCache()
        self.state = state or cache_mod.TaskState()
        # 草稿区 + 任务队列。和执行用的 self.jobs 分开：
        # jobs 是"当前这一轮要处理什么"，job_store.tasks 是"用户排的队"。
        self.job_store = job_store or jobstore.JobStore()
        # 规则（预设）在引擎里持有：GUI 的配置窗口和扫描/编码共用同一份，
        # 不各存一个 —— 否则"界面上改了但引擎还在用旧的"这种 bug 迟早出现。
        self.rules = rule_store or presets.RuleStore()
        # 应用配置（编码器 + 并发 + 优先级）同理由引擎持有。
        self.runtime = runtime_store or runtime.RuntimeStore()
        # 旧版本把「跳过处理」存在 runtime.json，现在归规则，搬一次
        self._migrate_skip_action()

        self.jobs: List[FolderJob] = []

        self._lock = threading.RLock()
        self._cancel_evt = threading.Event()
        self._pause_evt = threading.Event()
        self._running = False
        self._finished = threading.Event()
        self._dispatcher: Optional[threading.Thread] = None
        self._vmaf_counter = 0
        # 本批次允许处理的路径；None = 全部。开始压缩时按勾选锁定。
        self._batch_paths: Optional[set] = None
        # 当前占用的路径（空 = 没有）。并发只在这条路径内，
        # 所以任何时刻最多一条路径被锁，见 _next_pending()。
        self._active_path: str = ""
        # 当前被占用规则（界面据此锁规则页）
        self._active_rule_id: str = ""

        # ---- 扫描调度（多路径并行）----
        # 老实现在 GUI 里用一个 _scan_thread 标志位卡着，导致"上一个还在扫"
        # 时新加的路径被静默丢掉。改成队列 + 工作者池：路径随时入队，
        # 同时最多扫 SCAN_JOB_CONCURRENCY 个。
        self._scan_queue: "queue.Queue[FolderJob]" = queue.Queue()
        self._scan_workers: List[threading.Thread] = []
        # 扫描完成后回调：{路径: 函数}，见 enqueue_scan(on_done=)
        self._scan_done_hooks: Dict[str, Callable] = {}
        self._scan_lock = threading.Lock()
        self._quitting_scan = False
        # 全局采样池：所有路径的采样共享同一个池，总并发恒定
        # SAMPLE_CONCURRENCY，不会因为多路径并行变成 4×N 路打爆 GPU。
        self._sample_pool: Optional[ThreadPoolExecutor] = None

        # 计时：started_at 是起跑时刻，暂停时长单独累计并扣除，
        # 这样界面上的"已用"反映的是真正在干活的时间。
        # finished_at 一到就把用时冻结住（结束后界面仍能看到总用时）。
        self._paused_at = 0.0
        self._paused_total = 0.0
        self.finished_at = 0.0

        # 回调（由 GUI 注册）
        self.on_change: Optional[Callable[[], None]] = None
        self.on_file_done: Optional[Callable[[FileTask], None]] = None
        self.on_all_done: Optional[Callable[[], None]] = None

        # 运行统计
        self.started_at = 0.0
        self._started_wall = 0.0
        # 当前这条队列任务自己的起跑时刻（墙上 + 单调）。
        # 一条任务跑完时用它当批次 id 的时间部分、算这条任务的耗时 ——
        # 多条任务连跑时若都用整轮的 started_at，条目的时间都是同一个、
        # 耗时也都是累计值（2026-12-21 加批次落盘时一并修正）。
        self._task_started_wall = 0.0
        self._task_started_mono = 0.0
        # 本批次的硬件峰值/谷值/平均。放引擎而不是界面上：
        # 批次收尾时要连同耗时一起写进 state.json（报告要持久化），
        # 而落盘的活儿是引擎干的。
        self.hw_stats = hwstats.HwStats()
        self.done_count = 0
        self.saved_bytes = 0
        # 本轮是否已经为「最后一条任务」写过批次记录（防重复写，见 finally）
        self._batch_persisted = False
        # 本批次计划处理多少个文件。进度条按"本批次"算：
        # 复用的成品和历史跳过不该算进本次进度，否则一点开始就显示 91%
        # （2026-12-11 用户提的）。start() 时按 pending 数量填。
        self.batch_total = 0

    # ==================================================================
    # 规则（预设）
    # ==================================================================

    @property
    def rule(self) -> presets.Rule:
        """当前生效的规则。改它只能走 apply_rule()。"""
        return self.rules.active()

    @property
    def run(self) -> runtime.RuntimeConfig:
        """当前应用配置。改它只能走 apply_runtime()。"""
        return self.runtime.cfg

    @property
    def encoder(self) -> str:
        """
        当前规则用的编码格式（av1 / hevc / h264）。

        2026-11-29 起编码器归压缩规则：换编码器是换输出格式，和使用者
        拿这批素材做什么有关，跟机器无关。能不能用由界面按探测结果禁用。
        """
        return self.rules.active().encoder

    def codec(self) -> str:
        """
        实际调用的 ffmpeg 编码器名（av1_nvenc / libx265 …）。

        编码格式 + 软硬解偏好 → 具体编码器，由 encoder.resolve_codec 解析。
        机器上连软件编码都没有时返回空串，调用方必须当成错误处理 ——
        不要静默换一个别的编码器，那会让人以为设置生效了。
        """
        rule = self.rules.active()
        return encoder.resolve_codec(rule.encoder, rule.encoder_mode)

    def is_busy(self) -> bool:
        """
        能不能改配置：正在编码或正在扫描都不行。

        扫描也算忙 —— 扫描途中换规则，前半截用旧参数、后半截用新参数，
        同一批里混着两套规则，报告没法解释。
        """
        if self.is_running:
            return True
        with self._lock:
            return any(job.status == "scanning" or job.scan_stage
                       for job in self.jobs)

    def apply_rule(self, rule_id: str) -> Tuple[bool, str]:
        """
        切换当前规则，并**重扫所有路径**。

        为什么必须重扫：处理方案（分辨率/帧率/跳过判定）是扫描时算好的，
        不重扫就等于"界面换了、实际没换"。重扫不会重压已完成的东西 ——
        输出目录里的成品会被复用逻辑认回来。
        """
        if self.is_busy():
            return False, i18n.t("tip.busy_rules")
        if not self.rules.set_active(rule_id):
            return False, i18n.t("engine.rule_missing")

        warning = "" if self.rules.save() else i18n.t("engine.save_warn_rules")

        # 采样结果是**旧参数**算出来的，必须全部作废：换了 CQ 还拿旧预估
        # 判断"值不值得压"，等于用错尺子量。探测结果（media）留着，重扫很快。
        try:
            self.cache.invalidate_samples()
        except Exception:
            pass

        rule = self.rules.active()
        self._reset_for_rescan(rule)

        try:
            logger.event("switch rule", rule=rule.name,
                         params=rule.summary(self.encoder))
        except Exception:
            pass

        if self.jobs:
            self.enqueue_scan(list(self.jobs))
        self._notify()
        return True, warning

    def set_job_rule(self, path: str, rule_id: str) -> Tuple[bool, str]:
        """
        给单条路径指定规则，并重扫这条路径。

        只重扫这一条，别的路径不动 —— 各路径的规则本来就是独立的，
        为了一条路径换规则去重扫全部，白等。
        """
        job = _find_job(self.jobs, path, None)
        if job is None:
            job = next((j for j in self.jobs if j.path == path), None)
        if job is None:
            return False, i18n.t("engine.rule_missing")
        # 已经被占用（正在压这条路径里的文件）就不许换：
        # 中途换规则会让同一路径里混着两套参数
        if self.active_path == path:
            return False, i18n.t("tip.rule_locked_busy")
        if rule_id and self.rules.get(rule_id) is None:
            return False, i18n.t("engine.rule_missing")
        job.rule_id = rule_id
        return self._rescan_job(job)

    def _rescan_job(self, job: FolderJob) -> Tuple[bool, str]:
        """按 job 当前的 rule_id 重扫一条路径。"""
        hold = self.is_paused
        with self._lock:
            job.rule = self._rule_for(job)
            job.encoder = self.encoder
            job.encode_concurrency = self.run.encode_concurrency
            job.tasks = []
            job.status = "new"
            job.error = ""
            job.scan_stage = ""
            job.scan_done = 0
            job.scan_total = 0
            job.coarse_count = 0
            job.sample_count = 0
            job.processed = 0
            job.reused_count = 0
            job.temp_removed = 0
        if hold:
            self.pause()
        self.enqueue_scan([job])
        self._notify()
        return True, ""

    def _rule_for(self, job: FolderJob) -> presets.Rule:
        """
        这条路径该用哪条规则。

        job.rule_id 为空 = 跟随当前选中的规则（老数据的默认行为）；
        指定了但那条规则被删了，也回退到当前选中的 —— 不能让扫描
        因为规则没了就整条路径报错。
        """
        if job.rule_id:
            rule = self.rules.get(job.rule_id)
            if rule is not None:
                return rule
        return self.rules.active()

    def _reset_for_rescan(self, rule: presets.Rule) -> None:
        """把所有路径清回"未扫描"，等下一轮 enqueue_scan 重新算方案。"""
        encoder = self.encoder
        concurrency = self.run.encode_concurrency
        # 已暂停的话要一直保持暂停：恢复空闲时会 resolve_pause() 放行，
        # 不能在这里无条件清掉，否则一换规则就自动开跑。
        hold = self.is_paused
        with self._lock:
            for job in self.jobs:
                job.rule = rule
                job.encoder = encoder
                job.encode_concurrency = concurrency
                job.tasks = []
                job.status = "new"
                job.error = ""
                job.scan_stage = ""
                job.scan_done = 0
                job.scan_total = 0
                job.coarse_count = 0
                job.sample_count = 0
                job.processed = 0
                job.reused_count = 0
                job.temp_removed = 0
        if hold:
            self.pause()

    def set_auto_shutdown(self, on: bool) -> bool:
        """
        只改「完成后自动关机」这一项。**压缩中也允许改**。

        为什么单独开一个入口而不是放宽 `apply_runtime`：
        那个函数会换编码器、改并发、触发重扫，忙的时候做这些会出事；
        而这一项只是个开关，不碰任何正在跑的东西，随时改都安全。

        返回是否写盘成功。
        """
        with self._lock:
            # self.run 是 property，返回 self.runtime.cfg（RuntimeConfig 本体）
            self.run.auto_shutdown = bool(on)
        try:
            ok = self.runtime.save()
        except Exception:
            ok = False
        try:
            logger.event("auto shutdown set", on=bool(on))
        except Exception:
            pass
        return ok

    def apply_runtime(self, cfg: runtime.RuntimeConfig):
        """
        保存应用配置。返回 (成功, 提示, 是否需要重扫)。

        **仅当编码器变更时才需要重扫**：并发/优先级只影响速度和占用，不影响
        输出结果。改为并发后重新扫描会浪费等待时间，并可能与异常情况混淆。
        编码器变更时必须重扫 —— 采样基于旧编码器的基准，预估会系统性
        偏差约 15%，且 CQ 的换算也随之变化。
        """
        if self.is_busy():
            return False, i18n.t("tip.busy_settings"), False

        old_encoder = self.encoder
        old_concurrency = self.run.encode_concurrency

        self.runtime.replace(cfg)
        warning = "" if self.runtime.save() else i18n.t("engine.save_warn_settings")

        new_encoder = self.encoder
        need_rescan = old_encoder != new_encoder

        if need_rescan:
            # 采样结果是按旧编码器测的，全部作废（探测结果留着，重扫很快）
            try:
                self.cache.invalidate_samples()
            except Exception:
                pass
            self._reset_for_rescan(self.rules.active())

        # 并发改了但没重扫：估算耗时会变，界面要重算一次
        if not need_rescan and old_concurrency != self.run.encode_concurrency:
            with self._lock:
                for job in self.jobs:
                    job.encode_concurrency = self.run.encode_concurrency

        try:
            logger.event("switch settings",
                         params=self.runtime.cfg.summary(),
                         rescan=need_rescan or None)
        except Exception:
            pass

        # 优先级要立刻生效（不然要等下次启动）
        try:
            from . import power
            power.apply_nice_priority()
        except Exception:
            pass

        if need_rescan and self.jobs:
            self.enqueue_scan(list(self.jobs))
        self._notify()
        return True, warning, need_rescan

    # ==================================================================
    # 路径管理
    # ==================================================================

    def add_folder(self, path: str, scan: bool = True,
                   only_files: Optional[List[str]] = None) -> Optional[FolderJob]:
        """
        添加一个路径（只处理当前层，不进子目录）。

        scan=False 只登记不扫描 —— 队列化之后，扫描由「加入压缩任务」
        显式触发，加路径只是把这个路径摆到草稿区，用户还没决定要不要它。

        only_files 非空 = 拖拽文件建的任务（只处理这几个文件，
        2026-12-18）；同 path 可并存普通 job 与文件 job，按范围区分。
        """
        path = os.path.abspath(path)
        if not os.path.isdir(path):
            return None
        scope = [os.path.abspath(p) for p in (only_files or [])]
        with self._lock:
            # 普通任务（scope 空）只复用「普通 job」；
            # 文件任务按 same scope 复用 —— 同路径不同范围不能混用。
            job = _find_job(self.jobs, path, scope)
            if job is None:
                job = FolderJob(path=path, only_files=list(scope))
                self.jobs.append(job)
        # 磁盘 I/O 放在锁外面：目录不可读时不能拖住其它线程
        self._probe_subdirs(job)
        self._persist_folders()
        self._notify()
        return job

    def add_files_job(self, files: List[str]) -> Optional[FolderJob]:
        """
        拖拽视频文件建任务的 job（2026-12-18）。

        **不走 add_folder**：那是给「文件夹」用的 —— 它会探查子文件夹
        （_probe_subdirs）等目录相关的逻辑，对纯文件任务没意义，还可能
        在界面显示"有子文件夹"的提醒（这任务根本不扫目录）。
        这里只建一个带 only_files 的 job，范围就是这几个文件。

        同 path 可并存普通 job 和文件 job，靠 only_files 区分；
        已存在相同范围（同一组文件）的 job 就复用。
        """
        scope = sorted({os.path.abspath(p) for p in (files or []) if p})
        if not scope or not os.path.isdir(os.path.dirname(scope[0])):
            return None
        path = os.path.dirname(scope[0])
        with self._lock:
            job = _find_job(self.jobs, path, scope)
            if job is None:
                job = FolderJob(path=path, only_files=list(scope))
                self.jobs.append(job)
        self._persist_folders()
        self._notify()
        return job

    def has_folder(self, path: str) -> bool:
        """路径是否已经在列表里（加之前先查，用来区分「新增」和「重复」）。"""
        path = os.path.abspath(path)
        with self._lock:
            return any(job.path == path for job in self.jobs)

    @staticmethod
    def _probe_subdirs(job: "FolderJob") -> None:
        """
        记下这个路径当前层有没有子文件夹（界面据此标橙色提醒）。

        一次 scandir，开销可以忽略；但放在锁外面调用更安全 ——
        add_folder 是在界面线程跑的，不能因为目录不可读就卡住界面。
        """
        try:
            job.subdir_names = probe.list_subdirs(job.path)
        except OSError:
            job.subdir_names = []

    def remove_folder(self, path: str) -> None:
        """移除路径。采样缓存**保留**，下次加回来免重采。"""
        path = os.path.abspath(path)
        with self._lock:
            self.jobs = [j for j in self.jobs if j.path != path]
        self._persist_folders()
        self._notify()

    def drop_job(self, path: str) -> bool:
        """
        按路径摘掉**一条** job，返回是否摘到。

        和 remove_folder 的区别：那个按路径把同名 job 全清掉。
        批量清理已完成任务时，同一路径可能还挂着一条待执行的，
        用 remove_folder 会误删，所以这里只摘第一条。

        FolderJob 没有独立 id（和 QueueTask 靠 path 关联），
        所以只能按路径匹配。
        """
        target = os.path.abspath(str(path or ""))
        with self._lock:
            for i, j in enumerate(self.jobs):
                if j.path == target:
                    self.jobs.pop(i)
                    self._persist_folders()
                    self._notify()
                    return True
        return False

    def clear_folders(self) -> None:
        with self._lock:
            self.jobs = []
        self._persist_folders()
        self._notify()

    def _persist_folders(self) -> None:
        self.state.set_folders([j.path for j in self.jobs])
        self.state.save()

    # ==================================================================
    # 扫描与采样
    # ==================================================================

    def enqueue_scan(self, jobs: List[FolderJob],
                     on_done: Optional[Callable] = None) -> None:
        """
        把路径加入扫描队列并立即开始（不阻塞调用方）。

        可以随时追加 —— 正在扫的路径不受影响，新路径排队等着。
        这是修「加第二个路径时弹提示且不再被采样」那个 bug 的入口：
        GUI 不再自己管线程，交给这里的队列调度。

        on_done: 扫完（或失败）后回调，参数是 job。队列化之后用它
        把扫完的路径建成任务 —— 必须等扫完，队列里不能有没扫的条目。
        """
        if not jobs:
            return
        for job in jobs:
            if on_done is not None:
                with self._scan_lock:
                    self._scan_done_hooks[job.path] = on_done
            self._scan_queue.put(job)
        self._ensure_scan_workers()

    def cancel_scan(self, job: FolderJob) -> None:
        """
        取消一条正在扫的路径。

        尽力而为：已经在跑的 ffmpeg 采样会跑完当前这一段（强杀会留下
        半截文件），但不再继续取这个路径里的后续文件。
        """
        with self._lock:
            job.scan_cancelled = True
        self._notify()

    def _ensure_scan_workers(self) -> None:
        """按需拉起扫描线程，空闲超时后会自行退出，不常驻。"""
        with self._scan_lock:
            self._scan_workers = [t for t in self._scan_workers if t.is_alive()]
            need = config.SCAN_JOB_CONCURRENCY - len(self._scan_workers)
            for _ in range(max(0, need)):
                thread = threading.Thread(
                    target=self._scan_worker_loop,
                    name="vidslim-scan", daemon=True)
                thread.start()
                self._scan_workers.append(thread)

    def _scan_worker_loop(self) -> None:
        """扫描线程主循环：从队列取路径扫，队列空转一段时间后退出。"""
        try:
            while True:
                if self._quitting_scan:
                    return
                try:
                    job = self._scan_queue.get(
                        timeout=config.SCAN_WORKER_IDLE_TIMEOUT)
                except queue.Empty:
                    return
                try:
                    self.scan_job(job)
                except Exception as exc:  # 单个路径炸了不能拖垮整个线程
                    job.status = "error"
                    job.error = i18n.t("engine.scan_error", error=exc)
                    self._notify()
                finally:
                    self._scan_queue.task_done()
                    # 扫完（含失败、含取消）通知调用方
                    with self._scan_lock:
                        hook = self._scan_done_hooks.pop(job.path, None)
                    if hook is not None:
                        try:
                            hook(job)
                        except Exception:
                            # 带上堆栈：回调里出错不记原因的话，
                            # 表现就是"界面一直卡在正在创建"，很难查
                            logger.warn("scan on_done failed: "
                                        + traceback.format_exc(limit=3))
        finally:
            self.cache.save()

    def stop_scanning(self) -> None:
        """通知扫描线程尽快退出（退出流程用；已在跑的那个 job 会跑完）。"""
        self._quitting_scan = True

    def scan_jobs_wait(self, timeout: Optional[float] = None) -> bool:
        """等所有排队的路径扫完（CLI 用；GUI 不需要）。"""
        try:
            self._scan_queue.join()
            for thread in list(self._scan_workers):
                # 队列已空，工作者会在 idle 超时后退出，这里不等它
                _ = thread
            return True
        except Exception:
            return False

    def scan_job(self, job: FolderJob) -> bool:
        """
        扫描一个路径：探测 + 采样（尽量复用缓存），生成任务列表。

        返回是否成功。可在后台线程调用。

        ⚠️ 空闲时开头必须**清掉取消标志**：取消是给"当前这一批压缩"用的，
        扫完就该复位。否则用户暂停/停止之后再添加路径，`detect()` 一进来就
        return，所有文件都探测不到、被填成"已取消"，进而整批标成失败 ——
        表现为"刚加的路径莫名有 4 个失败"（2026-11-27 用户报过）。

        ⚠️ 但**压缩中扫描绝不能清**（2026-12-13 code review 的 S-2）：
        这两个事件是 cancel() 与 wait() 的唯一依据。扫描线程
        （`_scan_worker_loop`）和压缩线程之间没有互斥，压缩时用户
        从草稿区点「加入压缩任务」就会走到这里。无条件清掉的后果：
          · run_encode() 里的 cancel_evt.is_set() 恒为 False，
            用户点「取消」再也停不掉 ffmpeg；
          · _finished 被清空且永不置位，wait() 永久阻塞。
        所以只在**没在跑**的时候复位。
        """
        # 只取消"压缩"，不取消"扫描"：新一次扫描代表用户又要看结果了。
        # 但压缩正在进行时，这两个标志属于那一批，不能动。
        if not self._running:
            self._cancel_evt.clear()
            self._finished.clear()
        with self._lock:
            job.status = "scanning"
            job.error = ""
            job.scan_done = 0
            job.scan_total = 0
            # 规则快照：这次扫描从头到尾用同一套参数。
            # 用户要换规则得走 apply_rule()，那会重新扫描 —— 不允许
            # "扫到一半换参数"，否则同一个路径里会混着两套结果。
            # 编码器和并发同理（改编码器要走 apply_runtime()，也会重扫）。
            job.rule = self._rule_for(job)
            job.encoder = self.encoder
            job.encode_concurrency = self.run.encode_concurrency
        self._notify()

        # 同时刷新子文件夹情况（用户可能在添加后才放入子目录）
        self._probe_subdirs(job)

        if job.only_files:
            # 拖拽文件建的任务：只处理这几个，不列整个目录。
            # 按清单过滤掉已经不存在的（拖进来后被删掉/移走）。
            files = [p for p in job.only_files
                     if os.path.isfile(p) and probe.is_video_file(p)]
        else:
            try:
                files = probe.list_videos(job.path)
            except OSError as exc:
                job.status = "error"
                job.error = i18n.t("engine.dir_unreadable", error=exc)
                self._notify()
                return False

        if job.scan_cancelled:
            # 用户取消了：把已经扫出来的东西全部丢掉。
            # 取消往往是因为规则选错或文件动过，那份结果本来就不该用。
            job.tasks = []
            job.status = "new"
            job.scan_stage = ""
            job.scan_done = 0
            job.scan_total = 0
            self._notify()
            return False

        if not files:
            job.tasks = []
            job.status = "ready"
            job.scan_stage = i18n.t("scan.no_video")
            self._notify()
            return True

        # 采样缓存带"参数指纹"：换了编码器/CQ/分辨率之后，旧采样结果
        # 是用旧参数测的，不能拿来判断 —— lookup 会把它们丢掉，只留探测结果。
        cached = self.cache.lookup(job.path, files,
                                   sig=job.rule.signature() if job.rule else "")

        try:
            logger.event(
                "scan start",
                path=logger.short(job.path),
                files=len(files),
                cached=sum(1 for p in files
                           if os.path.basename(p) in cached),
            )
        except Exception:
            pass

        # ---------- 阶段 1：探测 ----------
        with self._lock:
            job.scan_stage = i18n.t("scan.probing")
            job.scan_total = len(files)
        self._set_step(i18n.t("scan.step_probe",
                              name=logger.short(job.path), n=len(files)))
        self._notify()

        infos: Dict[str, probe.MediaInfo] = {}
        sample_data: Dict[str, Dict] = {}

        # ffprobe 的开销几乎全在进程启动和读文件头，不吃 CPU/GPU，
        # 所以可以开很多路。实测串行 40 个文件 24.4 秒 → 8 路并发 1.8 秒。
        # （注意 cached 只读，多线程访问安全。）
        detect_lock = threading.Lock()
        detect_done = {"n": 0}

        def detect(path: str) -> None:
            if self._cancel_evt.is_set():
                return
            name = os.path.basename(path)
            with detect_lock:
                job.scan_current = path
            entry = cached.get(name)
            if entry and entry.media and not _media_is_broken(entry.media):
                info = entry.media_info(path)
            else:
                # 探测失败的**不认缓存**：坏文件的结论不该被固化。
                # 缓存里如果存着旧版的失败结果（例如"命令执行失败（退出码 1）"
                # 这种说不清原因的文案），复用它会让修好的说明永远不生效，
                # 也会让用户重拷一份好文件后仍然被判失败（2026-11-27 实测）。
                info = probe.probe(path)
            with detect_lock:
                infos[path] = info
                sample_data[path] = dict(entry.sample) if entry else {}
                detect_done["n"] += 1
                job.scan_done = detect_done["n"]
            self._notify()

        workers = min(self.run.probe_concurrency, max(1, len(files)))
        with ThreadPoolExecutor(max_workers=workers,
                                thread_name_prefix="vidslim-probe") as pool:
            list(pool.map(detect, files))

        # 被取消时可能有文件没探测到，补齐空槽避免后面 KeyError
        cancel_note = i18n.t("state.cancelled")
        cancelled_paths = set()
        for path in files:
            infos.setdefault(path, probe.MediaInfo(
                path=path, size=0, duration=0.0, format_name="",
                probe_error=cancel_note))
            sample_data.setdefault(path, {})
        for path, info in infos.items():
            if info.probe_error == cancel_note:
                cancelled_paths.add(path)

        # ---------- 阶段 1.5：复用输出目录里已有的成品 ----------
        # 放在探测之后、采样之前：探测只要读个文件头（8 路并发几乎白送），
        # 而采样要真跑一段 ffmpeg（约 7 秒/文件）—— 能不复用的才是大头。
        reused = self._collect_reusable_outputs(job, files, infos)
        job.reused_count = len(reused)
        if reused:
            try:
                logger.event(
                    "reuse outputs",
                    path=logger.short(job.path),
                    files=len(reused),
                    temp=job.temp_removed or None,
                )
            except Exception:
                pass

        # ---------- 阶段 2：粗算筛 + 精细采样（只处理缺结果的） ----------
        pending = [p for p in files
                   if p not in reused
                   and not sample_data.get(p, {}).get("estimated_size")]
        if pending:
            # 先执行一轮零成本粗算：可明确判断的直接得出结论，无法判断的才调用 ffmpeg。
            # 这是分级采样的核心 —— 采样成本约 7 秒/文件，每省一个都有收益。
            with self._lock:
                job.scan_stage = i18n.t("scan.estimate")
                job.scan_done = 0
                job.scan_total = len(pending)
            self._set_step(i18n.t("scan.step_estimate",
                                  name=logger.short(job.path), n=len(pending)))
            self._notify()

            need_sample: List[str] = []
            coarse_set = 0
            for path in pending:
                info = infos[path]
                est = rules.coarse_estimate(info, job.rule, self.encoder)
                saving = (rules.coarse_saving_ratio(info, est)
                          if est is not None and est > 0 else None)
                if saving is None:
                    # 算不出来（缺码率/帧率/分辨率）→ 交给精细采样
                    need_sample.append(path)
                    continue
                if (saving >= config.COARSE_BAND_HIGH
                        or saving < config.COARSE_BAND_LOW):
                    # 粗算可得出结论：节省较多 → 压缩；几乎不节省甚至变大 → 跳过。
                    # 标记 coarse，避免下次把它当成采样实测值复用。
                    sample_data[path] = {
                        "estimated_size": est,
                        "encode_speed": 0.0,
                        "bitrate_bps": est * 8 / max(info.duration, 1e-6),
                        "coarse": True,
                    }
                    coarse_set += 1
                else:
                    need_sample.append(path)

            job.coarse_count = coarse_set
            job.sample_count = len(need_sample)

            if need_sample:
                with self._lock:
                    job.scan_stage = i18n.t("scan.sample")
                    job.scan_done = 0
                    job.scan_total = len(need_sample)
                self._notify()
                self._set_step(i18n.t("scan.step_sample",
                                      name=logger.short(job.path),
                                      n=len(need_sample)))
                self._sample_batch(job, need_sample, infos, sample_data)

        if self._cancel_evt.is_set():
            return False

        # ---------- 生成任务 ----------
        self._build_tasks(job, files, infos, sample_data, reused,
                          cancelled_paths)

        # ---------- 写缓存 ----------
        # 每条采样结果都盖上"参数指纹"：下次换了规则就认得出这是旧参数测的，
        # 自动作废。没有这个字段的话，改完 CQ 还拿旧预估判断，结论全错。
        sig = job.rule.signature(self.encoder) if job.rule else ""
        entries: Dict[str, cache_mod.CachedEntry] = {}
        for path in files:
            name = os.path.basename(path)
            try:
                st = os.stat(path)
            except OSError:
                continue
            sample = dict(sample_data.get(path, {}))
            if sample:
                sample["sig"] = sig
            entries[name] = cache_mod.CachedEntry(
                name=name, size=st.st_size, mtime=st.st_mtime,
                media=probe.media_to_dict(infos[path]),
                sample=sample,
            )
        self.cache.store(job.path, files, entries)
        self.cache.save()

        with self._lock:
            job.status = "ready"
            job.scan_stage = ""
        self._set_step("")   # 扫完了，别让心跳还挂着"采样到一半"
        self._notify()

        try:
            logger.event(
                "scan done",
                path=logger.short(job.path),
                files=len(files),
                coarse=job.coarse_count,   # 粗算直接得出结论（未执行采样）
                sampled=job.sample_count,  # 真正跑了 ffmpeg 采样
                reused=job.reused_count or None,      # 复用输出目录里的成品
                temp=job.temp_removed or None,        # 清掉的半成品
                encode=job.encode_count,
                skip=job.skip_count,
            )
        except Exception:
            pass
        return True

    def _sample_batch(
        self,
        job: FolderJob,
        paths: List[str],
        infos: Dict[str, probe.MediaInfo],
        sample_data: Dict[str, Dict],
    ) -> None:
        """并发采样。

        实测吞吐：2 路 11.3x、4 路 14.3x（+27%）、6 路 14.1x 不再涨，
        所以取与编码一致的 4 路。

        用的是**全局池**而不是每个路径各开一个：多路径并行扫描时，
        per-job 池会让总并发变成 4×N 路，反而拖慢。全局池保证
        所有路径加起来恒定为 SAMPLE_CONCURRENCY。
        """
        lock = threading.Lock()
        counter = {"done": 0}

        def work(path: str) -> None:
            if self._cancel_evt.is_set() or job.scan_cancelled:
                return
            info = infos[path]
            with lock:
                job.scan_current = path
            plan0 = rules.build_plan(info, estimated_size=0, rule=job.rule,
                                     encoder=self.encoder)
            result = sampler.sample_file(info, plan0, cancel_evt=self._cancel_evt)
            with lock:
                if result.ok:
                    sample_data[path] = {
                        "estimated_size": result.estimated_size,
                        "encode_speed": result.encode_speed,
                        "bitrate_bps": result.bitrate_bps,
                    }
                else:
                    sample_data[path] = {"error": result.error}
                counter["done"] += 1
                job.scan_done = counter["done"]
            self._notify()

        # pool.map 会一次性提交全部任务，但池只有 N 个线程，
        # 所以实际并发就是 N —— 用全局池即自动限流。
        list(self._get_sample_pool().map(work, paths))

    def _get_sample_pool(self) -> ThreadPoolExecutor:
        """懒创建全局采样池（空闲时不占资源，线程阻塞在队列上）。"""
        with self._lock:
            if self._sample_pool is None:
                self._sample_pool = ThreadPoolExecutor(
                    max_workers=self.run.sample_concurrency,
                    thread_name_prefix="vidslim-sample")
            return self._sample_pool

    def _build_tasks(
        self,
        job: FolderJob,
        files: List[str],
        infos: Dict[str, probe.MediaInfo],
        sample_data: Dict[str, Dict],
        reused: Optional[Dict[str, Dict]] = None,
        cancelled_paths: Optional[set] = None,
    ) -> None:
        """根据探测与采样结果生成任务列表，并处理输出重名。"""
        cancelled_paths = cancelled_paths or set()
        out_dir = job.out_dir
        used: Dict[str, str] = {}
        tasks: List[FileTask] = []
        reused = reused or {}

        for path in files:
            info = infos[path]
            sample = sample_data.get(path, {})
            estimated = int(sample.get("estimated_size") or 0)
            if not estimated and path in reused:
                # 成品已经在了：直接用它的真实体积当预估，不必再采样
                estimated = int(reused[path].get("out_size") or 0)

            plan = rules.build_plan(info, estimated, job.rule)
            out_path = self._resolve_out_path(path, out_dir, used)

            task = FileTask(
                src_path=path,
                folder=job.path,
                out_dir=out_dir,
                info=info,
                plan=plan,
                out_path=out_path,
                src_size=info.size,
            )
            # 采样速度挂到任务上（估算耗时用）；粗算分支没有，稍后统一补
            setattr(task, "sample_speed", float(sample.get("encode_speed") or 0.0))
            # 体积预估是谁给的，报告里要能区分（粗算 vs 采样实测）
            setattr(task, "estimate_coarse", bool(sample.get("coarse")))

            if info.probe_error:
                if path in cancelled_paths:
                    # 扫描被打断，文件根本没探测 —— 这不是文件的错，
                    # 不能记成失败（否则界面顶着红字、用户以为文件坏了）。
                    # 保持 PENDING，下次扫描重新探测它。
                    tasks.append(task)
                    continue
                task.stage = failure.PROBE
                task.status = Status.FAILED
                task.error = failure.summarize(failure.PROBE, info.probe_error)

            # 上次测过"压不动"的，这次连编码都省了
            if sample.get("incompressible"):
                plan.skip.skip = True
                plan.skip.reason = i18n.t("task.incompressible_cached")
                task.note = i18n.t("task.incompressible_cached")

            tasks.append(task)

        # 已有完成记录的标记为完成，避免重复劳动
        for task in tasks:
            if task.status == Status.FAILED:
                continue
            # 上次失败的要**原样恢复**，不能当成没处理过。
            # 放在复用判断前面：失败时复制进输出目录的是完整的原文件，
            # 一走复用就会被当成成品，失败数凭空归零 —— 这正是"报告会变"的原因。
            last = self.state.get(task.src_path)
            if last and (last.get("action") or "") == "failed":
                if _record_is_stale(last):
                    # 输出目录整个被删了：用户主动清的，这条失败对现在没有
                    # 意义。当"没处理过"，本次重新压 —— 否则用户删了 vsOutput
                    # 再添加路径，一进来就顶着几个红字，还以为出了新问题。
                    self.state.forget(task.src_path)
                    continue
                if _record_was_interrupted(last):
                    # 目录还在、产物没了：上次多半被关机/强杀打断了（或成品
                    # 被搬走）。**不能静默丢掉**，排队重做并留一句提示，
                    # 让人知道"上次没跑完"——否则用户会以为文件早就处理过了。
                    self.state.forget(task.src_path)
                    task.note = i18n.t("task.interrupted_before")
                    setattr(task, "was_interrupted", True)
                    continue
                if _looks_incompressible(last.get("note")):
                    # 旧记录把"压完没变小"记成了失败，按现在的规则是跳过：
                    # 状态改成跳过（红字清零），同时记住别再压一遍。
                    task.status = Status.SKIPPED
                    task.out_size = int(last.get("out_size") or 0)
                    task.note = i18n.t("task.incompressible_legacy",
                                       enc=self.encoder.upper())
                    self._remember_incompressible(task)
                    continue
                task.status = Status.FAILED
                task.from_last_run = True
                task.final = True
                task.error = last.get("note") or i18n.t("task.failed_no_reason")
                task.stage = _stage_from_error(task.error)
                task.out_size = int(last.get("out_size") or 0)
                task.note = i18n.t("task.failed_before")
                continue
            done_info = reused.get(task.src_path)
            if done_info:
                # 输出目录里已有成品 → 直接算完成，不采样也不编码
                task.status = (Status.DONE if done_info.get("action") == "encoded"
                               else Status.SKIPPED)
                task.out_size = int(done_info.get("out_size") or 0)
                task.note = i18n.t("task.reused_output")
                continue
            if self.state.is_done(task.src_path):
                record = self.state.get(task.src_path) or {}
                # 参数换过就不能算完成。这里原来只问 is_done（记录在不在、
                # 产物在不在），完全不看 rule_sig —— 于是用户把 CQ 从 34 调到 51
                # 重扫一遍，仍然全判"之前已完成"，一个都不重压
                # （2026-12-11 用户报的）。
                #
                # 空指纹单独处理：那是加这个字段之前留下的老记录，**不能**
                # 因为"没见过"就全部重压（那会把老用户的历史成果全作废）。
                # 只有两边都有指纹且不一致，才认定参数变了。
                cur_sig = job.rule.signature(self.encoder) if job.rule else ""
                old_sig = record.get("rule_sig") or ""
                params_changed = bool(cur_sig and old_sig and old_sig != cur_sig)
                if not params_changed:
                    # 参数没变（或老记录无从比较）→ 沿用上次的结论
                    action = record.get("action")
                    task.status = (Status.DONE if action == "encoded"
                                   else Status.SKIPPED)
                    task.out_size = int(record.get("out_size") or 0)
                    task.note = i18n.t("task.done_before")
                # 参数变了：什么都不设，让它落回下面的正常流程重新判定

        self._fill_missing_speeds(tasks)

        with self._lock:
            job.tasks = tasks
            # 失败也算"已经过手"——它确实被处理过（还复制了原文件进输出
            # 目录），进度提示里要体现出来，不然看起来像没动过
            job.processed = sum(
                1 for t in tasks
                if t.status in (Status.DONE, Status.SKIPPED, Status.FAILED))

    def _fill_missing_speeds(self, tasks: List[FileTask]) -> None:
        """
        给没有实测编码速度的任务补一个估算值。

        走粗算分支的文件没跑过采样，拿不到 encode_speed；不补的话
        「预计耗时」会把它们当成 0 秒，整批耗时被严重低估。
        优先取同批次实测速度的中位数，整批都没有才退回经验值。
        """
        measured = [getattr(t, "sample_speed", 0.0) for t in tasks]
        measured = [s for s in measured if s > 0]
        fallback = (statistics.median(measured) if measured
                    else config.FALLBACK_ENCODE_SPEED)
        for task in tasks:
            if getattr(task, "sample_speed", 0.0) <= 0:
                setattr(task, "sample_speed", fallback)

    # ==================================================================
    # 复用输出目录里已有的成品
    # ==================================================================

    def _collect_reusable_outputs(
        self,
        job: FolderJob,
        files: List[str],
        infos: Dict[str, probe.MediaInfo],
    ) -> Dict[str, Dict]:
        """
        找出输出目录里**能直接复用**的成品，这些文件不再采样、不再计算。

        路径下有 vsOutput 就说明以前处理过（可能是上次正常做完，
        也可能是闪退/暂停/关窗口留下的半截）。三种东西要分开对待：

          1. 完整成品           → 直接算完成，跳过采样（采样约 7 秒/文件，
                                  是全流程最贵的一步，能省一个是一个）
          2. .vidslim_tmp_ 残骸 → 上次中断留下的半成品，删掉
          3. 不完整的正式名文件 → **不删**，重做时会被原子替换覆盖
                                  （主动删用户的文件太危险，没必要）

        关于"能不能接着压"：不能。MP4 的索引（moov）在文件末尾，
        中断的文件既没有完整索引也没有完整数据，ffmpeg 没有可靠的
        断点续编能力 —— 半成品只能重来。好在编码流程是"写临时文件 →
        校验 → 改名"，所以正式名的文件要么完整、要么是被中断的直复制，
        重做会覆盖它，不需要手动清理。

        可信度分两级，能不探测就不探测：
          · state.json 有完成记录 → 直接信（还能认出"上次失败"要重来）
          · 没有记录（state 被删 / 从别的机器拷来）→ 探测成品比对时长
        """
        out_dir = job.out_dir
        reused: Dict[str, Dict] = {}

        if not os.path.isdir(out_dir):
            job.has_output = False
            return reused
        job.has_output = True

        # ---- 1) 清掉上次中断留下的半成品 ----
        try:
            names = os.listdir(out_dir)
        except OSError:
            names = []

        existing: Dict[str, str] = {}   # 小写路径 → 实际路径
        removed = 0
        for name in names:
            full = os.path.join(out_dir, name)
            if name.startswith(encoder.TEMP_PREFIX):
                # 前缀是我们自己的，而且编码一定是"先写临时文件、校验通过才
                # 改名"，所以带这个前缀的一定是没跑完的残骸，删掉没有风险。
                try:
                    os.remove(full)
                    removed += 1
                except OSError:
                    pass
                continue
            if os.path.isfile(full):
                existing[full.lower()] = full
        job.temp_removed = removed

        # ---- 2) 按与 _build_tasks 完全相同的顺序分配输出路径 ----
        # 顺序一致才能保证重名时的 _2、_3 编号对得上
        used: Dict[str, str] = {}
        pairs: List[Tuple[str, str]] = []
        for path in files:
            out_path = self._resolve_out_path(path, out_dir, used)
            hit = existing.get(out_path.lower())
            if hit:
                pairs.append((path, hit))
        if not pairs:
            return reused

        # ---- 3) 有记录的完全按记录判断，不去猜文件 ----
        # 注意不能反过来"记录说失败就当作没记录去探测"：失败时复制进去的是
        # 原文件，它本身是完整的，一探测就会被当成成品复用 —— 失败品永远
        # 等不到重压。所以只要有记录，就以记录为准。
        # 当前规则的指纹：旧成品如果不是用这套参数压的，不能直接复用。
        # 历史问题：用户对压过一次的路径切换为更低画质档位后，文件全部被跳过 ——
        # 原因是此处直接以旧成品体积作为预估，而旧成品为高画质、体积较大，
        # 比较后往往判定"节省不足"，导致降低画质也无法产生收益。
        cur_sig = job.rule.signature(self.encoder) if job.rule else ""

        need_verify: List[Tuple[str, str]] = []
        for src, out_path in pairs:
            record = self.state.get(src)
            if record:
                action = record.get("action") or "encoded"
                if action == "failed":
                    continue        # 上次没压成，这次重来
                if not self.state.is_done(src):
                    continue        # 产物被搬走了，重做
                # 参数换了：旧成品作废，走正常流程重新采样与判断。
                # 空的 rule_sig 是加这个字段之前留下的老记录，同样按"不确定"
                # 处理 —— 宁可多采一次样，也不要给出错误的"跳过"结论。
                old_sig = record.get("rule_sig") or ""
                if cur_sig and old_sig != cur_sig:
                    continue
                reused[src] = {
                    "out_path": out_path,
                    "out_size": int(record.get("out_size") or 0) or _file_size(out_path),
                    "action": action,
                }
            else:
                need_verify.append((src, out_path))

        # ---- 4) 没记录的：探测成品，确认它是完整的 ----
        if need_verify:
            with self._lock:
                job.scan_stage = i18n.t("scan.verify")
                job.scan_done = 0
                job.scan_total = len(need_verify)
            self._set_step(i18n.t("scan.step_verify",
                                  name=logger.short(job.path),
                                  n=len(need_verify)))
            self._notify()

            lock = threading.Lock()
            done = {"n": 0}

            def verify(item: Tuple[str, str]) -> None:
                src, out_path = item
                if self._cancel_evt.is_set():
                    return
                ok = self._output_is_complete(infos.get(src), out_path)
                with lock:
                    done["n"] += 1
                    job.scan_done = done["n"]
                    if ok:
                        reused[src] = {
                            "out_path": out_path,
                            "out_size": _file_size(out_path),
                            "action": "encoded",
                        }
                self._notify()

            workers = min(self.run.probe_concurrency, max(1, len(need_verify)))
            with ThreadPoolExecutor(max_workers=workers,
                                    thread_name_prefix="vidslim-verify") as pool:
                list(pool.map(verify, need_verify))

        return reused

    @staticmethod
    def _output_is_complete(src_info: Optional[probe.MediaInfo],
                            out_path: str) -> bool:
        """
        输出目录里的成品是否完整可用。

        走到这儿说明 state.json 里没有记录，只能看文件本身。判据是时长：
        压好的成品时长应当和源一致；中断的直复制缺 moov，探测会失败或
        时长明显偏短。

        容差取"相对 2% 与绝对 1 秒的较大者" —— 短视频只用相对容差
        （6 秒的 2% 只有 0.12 秒）会误判。
        """
        if not os.path.isfile(out_path):
            return False
        try:
            info = probe.probe(out_path)
        except Exception:
            return False
        if info.probe_error or not info.video:
            return False
        if src_info and src_info.duration > 0:
            tol = max(src_info.duration * 0.02, 1.0)
            if abs(info.duration - src_info.duration) > tol:
                return False
        return True

    def _resolve_out_path(self, src_path: str, out_dir: str,
                          used: Dict[str, str]) -> str:
        """算出输出文件路径，同批重名就加序号（不静默覆盖）。"""
        stem = os.path.splitext(os.path.basename(src_path))[0]
        candidate = os.path.join(out_dir, stem + ".mp4")

        key = candidate.lower()
        if key in used and used[key] != src_path:
            index = 2
            while True:
                alt = os.path.join(out_dir, f"{stem}_{index}.mp4")
                if alt.lower() not in used:
                    candidate = alt
                    break
                index += 1

        used[candidate.lower()] = src_path
        return candidate

    # ==================================================================
    # 运行控制
    # ==================================================================

    # ==================================================================
    # 任务队列：指纹复核
    # ==================================================================

    @staticmethod
    def read_fingerprint(folder: str) -> Dict[str, List[Any]]:
        """
        目录里视频文件的指纹：{文件名: [大小, 修改时间]}。

        扫描时存一份，任务轮到自己时再算一次对比。只读目录项、不跑 ffprobe，
        一个目录几十个文件也就几毫秒。
        """
        fp: Dict[str, List[Any]] = {}
        try:
            full_paths = probe.list_videos(folder)
        except OSError:
            return fp
        for full in full_paths:
            # 用文件名作键，不用完整路径：文件夹被整体挪走时，
            # 路径变了但内容没变，不该判成"文件有变化"
            name = os.path.basename(full)
            try:
                st = os.stat(full)
            except OSError:
                continue
            fp[name] = [st.st_size, int(st.st_mtime)]
        return fp

    def check_task_fingerprint(self, task: "jobstore.QueueTask") -> Tuple[bool, str]:
        """
        任务轮到自己时，确认文件夹内容和扫描时一致。

        返回 (可以处理, 原因)。不一致就跳过 —— 扫描方案是按旧文件算的，
        用户可能改了规则、换了文件，那份预估已经不可信。

        判据是"文件集合 + 大小 + 修改时间"三项全等。只比名字不够：
        用户可能用同名文件覆盖，名字没变但内容完全不同。
        """
        now_fp = self.read_fingerprint(task.path)
        old_fp = task.fingerprint or {}
        if not old_fp:
            # 没有指纹（老任务）就不拦，否则升级后所有老任务都卡住
            return True, ""
        if set(now_fp) != set(old_fp):
            return False, "changed"
        for name, (size, mtime) in now_fp.items():
            old = old_fp.get(name) or [None, None]
            if old[0] != size or old[1] != mtime:
                return False, "changed"
        return True, ""

    def activate_next_task(self) -> Optional["jobstore.QueueTask"]:
        """
        把队首待执行的任务变成"当前批次"。

        顺序按队列，不是按 self.jobs 的添加顺序 —— 用户调整过顺序，
        那个顺序才是他要的执行顺序。
        """
        task = self.job_store.next_pending_task()
        if task is None:
            return None
        if _find_job(self.jobs, task.path,
                     getattr(task, "only_files", None)) is None:
            # 队列里有、引擎里没有：路径被移走过，跳过这条
            return None
        # 只处理这一条：并发在任务内部，任务之间严格串行
        self._batch_paths = {task.path}
        return task

    def mark_task_running(self, task: "jobstore.QueueTask") -> None:
        with self._lock:
            task.state = jobstore.RUNNING
        self.job_store.save()

    def finish_task(self, task: "jobstore.QueueTask", state: str,
                    reason: str = "") -> None:
        with self._lock:
            task.state = state
            if reason:
                task.reason = reason
        self.job_store.save()

    def _revive_jobs_for(self, paths: Set[str]) -> bool:
        """
        给队列里有、引擎里没有的路径补建 FolderJob 并异步扫描。

        **为什么需要**：`self.jobs` 只活在内存里（没有 folders.json），
        重启后必然是空的；而队列任务存在 queue.json，界面上照样显示
        上次的 file_count，于是出现"界面正常、点开始没反应"
        （2026-12-12 用户报的，日志是 start rejected reason=no_pending）。

        返回 True 表示至少补建了一条，调用方应放弃本次启动 ——
        扫描是异步的，等它扫完再由回调自动重新开始。
        """
        revived = 0
        for path in paths:
            if not os.path.isdir(path):
                continue          # 目录没了，交给后面正常拒绝
            # 重启后补建时也要带上 only_files（拖拽文件建的任务）：
            # 不带的话会把整个目录的视频都扫进来，把"只压这几个"变成"全压"。
            scope = None
            if self.job_store is not None:
                for qt in self.job_store.tasks:
                    if qt.path == path and getattr(qt, "only_files", None):
                        scope = qt.only_files
                        break
            with self._lock:
                if _find_job(self.jobs, path, scope) is not None:
                    continue
                job = FolderJob(path=path,
                                only_files=list(scope) if scope else [])
                job.rule = self.rule
                job.encoder = self.encoder
                job.encode_concurrency = self.run.encode_concurrency
                self.jobs.append(job)
            self._probe_subdirs(job)
            revived += 1

        if not revived:
            return False

        try:
            logger.event("start: revived jobs", paths=",".join(sorted(paths)))
        except Exception:
            pass

        # 扫完自动再点一次开始：用户已经按过开始，不该让他再按一次。
        # 但要再确认一遍任务还在排队 —— 扫描可能跑几十秒，中途用户
        # 完全可能取消勾选、删任务、或直接点了暂停。
        def _resume_after_scan(_job):
            try:
                task = self.job_store.next_pending_task()
                if task is None:
                    return          # 队列空了或都取消了，别擅自开跑
                if task.path != _job.path:
                    return          # 队首换人了，交给用户自己决定
                self.start()
            except Exception:
                logger.warn("auto start after revive failed: "
                            + traceback.format_exc(limit=3))

        self.enqueue_scan([j for j in self.jobs if j.path in paths],
                          on_done=_resume_after_scan)
        self._notify()
        return True

    def start(self, paths: Optional[Iterable[str]] = None) -> bool:
        """开始处理。paths 给出本批次允许的路径；不传则处理全部。"""
        with self._lock:
            if self._running:
                try:
                    logger.event("start rejected", reason="already_running")
                except Exception:
                    pass
                return False
            # 暂停中还点了开始：先把暂停放行，否则派发线程起来就一直空转。
            hold = self._pause_evt.is_set()
            self._pause_evt.clear()
            batch = set(paths) if paths is not None else None
            # 队列化之后：没指定 paths 就按队列顺序取第一条
            if batch is None:
                first = self.job_store.next_pending_task()
                if first is not None:
                    batch = {first.path}
            pending = [t for job in self.jobs
                       if batch is None or job.path in batch
                       for t in job.tasks
                       if t.status == Status.PENDING]

            # ---- 重启后 self.jobs 是空的（路径只存在 queue.json 里）----
            # 队列任务的扫描结果（file_count 等）是上次写盘的，界面照样显示，
            # 但引擎侧没有 FolderJob、也就没有 tasks，这里会判成"没东西可压"
            # 直接拒绝，用户看到的就是"界面正常、点开始没反应"
            # （2026-12-12 用户报的）。
            #
            # 处理：batch 里的路径在引擎里不存在就从磁盘补建一个，
            # 并按当前规则重扫一遍，再重新收集 pending。
            if not pending and batch:
                revived = self._revive_jobs_for(batch)
                if revived:
                    pending = [t for job in self.jobs
                               if job.path in batch
                               for t in job.tasks
                               if t.status == Status.PENDING]
            # 队列里待执行的任务可能还没扫描（tasks 为空），
            # 这时不要直接拒绝，交给上层提示"请先加入压缩任务"
            if not pending:
                # 这里静默返回 False 会让界面"点了没反应"，什么都不显示。
                # 把判断依据记下来，否则只能靠猜（2026-12-11 排查过一次）。
                try:
                    logger.event(
                        "start rejected",
                        reason="no_pending",
                        batch=",".join(sorted(batch)) if batch else "(all)",
                        jobs=len(self.jobs),
                        detail="; ".join(
                            "%s[%d files: %s]" % (
                                os.path.basename(j.path) or j.path,
                                len(j.tasks),
                                ",".join(sorted({t.status for t in j.tasks})) or "-")
                            for j in self.jobs
                            if batch is None or j.path in batch) or "-")
                except Exception:
                    pass
                return False
            self._batch_paths = batch
            # 锁定这条任务：执行期间它不能被移除、不能被调序。
            # batch 里只会有当前这条路径（并发在任务内部，任务间串行）。
            locked = None
            if batch:
                locked = self.job_store.task_of_path(sorted(batch)[0])
            if locked is not None and locked.state == jobstore.PENDING:
                locked.state = jobstore.RUNNING
                self.job_store.save()

        # 恢复出来的暂停：批次已就绪（扫描完、任务在列表里），但仍挂着不动，
        # 等用户点「继续压缩」。选完路径不该自己开跑。
        if hold:
            self.pause()
            self._notify()
            return True

        # ---- 以下才是「真开跑」才该做的初始化 ----
        #
        # 这一整段原来在 hold 判断之前（和 locked.state 一起在锁内），
        # 于是 hold 一 return 就留下了「_running=True 但派发线程没起」的
        # 中间态（2026-12-13 code review 的 S-3）：
        #   · is_running 为真 → 再点「开始」被 already_running 拒掉
        #   · _finished 已 clear 且永不 set → wait() 永不返回，
        #     cli.py 的 `while not eng.wait(1.0)` 变成死循环
        # started_at / hw_stats 同理：提前置会让计时起点早于真正开跑。
        #
        # locked.state = RUNNING 保留在上面的锁内 —— 它不是"运行中"的
        # 计时状态，而是「这条任务已锁定、不许移除/调序」，hold 期间
        # 也需要这层保护。
        with self._lock:
            self._running = True
            self._cancel_evt.clear()
            self._finished.clear()
            self.started_at = time.monotonic()
            # 起跑的真实时刻（墙上时间）。批次记录要用它当批次标识的一部分，
            # started_at 是单调时钟，没法还原成日期。
            self._started_wall = time.time()
            # 第一条任务也从这一刻算起（换任务时由 _advance_queue 更新）
            self._task_started_wall = self._started_wall
            self._task_started_mono = self.started_at
            # 新一批：上批的硬件统计清零，别把两批混在一起
            self.hw_stats.start()
            self._batch_persisted = False
            self._paused_at = 0.0
            self._paused_total = 0.0
            self.finished_at = 0.0
            self.done_count = 0
            self.saved_bytes = 0
            self._vmaf_counter = 0
            # 进度条的分母 = 本批次**真要压缩**的文件数。
            # 原来用 len(pending)（含判定为不用压的），于是界面出现
            # 「0 / 27」而实际上只有 4 个要压 —— 那 23 个是"源已够小、
            # 跳过"，它们不该占进度条的位置（2026-12-13 用户指出）。
            # 跳过的仍然会被派发、仍然走 _after_task，只是不推进这个计数。
            self.batch_total = sum(
                1 for t in pending if t.plan and t.plan.will_encode)

        total_bytes = sum(t.src_size for t in pending)
        try:
            logger.event(
                "batch start",
                files=len(pending),
                gb=round(total_bytes / (1024 ** 3), 2),
                concurrency=self.run.encode_concurrency,
                codec=self.codec(),
                rule=self.rule.name,
            )
        except Exception:
            pass

        self._dispatcher = threading.Thread(target=self._dispatch_loop,
                                            name="vidslim-dispatch", daemon=True)
        self._dispatcher.start()
        try:
            from . import power
            power.prevent_sleep()
        except Exception:
            pass
        self._notify()
        return True

    def pause(self) -> None:
        """暂停：不再派发新任务，**当前正在编码的文件会跑完**再挂起。"""
        with self._lock:
            if not self._pause_evt.is_set():
                self._paused_at = time.monotonic()
            self._pause_evt.set()
        self.state.set_paused(True)
        self._notify()

    def resume(self) -> None:
        with self._lock:
            if self._pause_evt.is_set():
                if self._paused_at:
                    self._paused_total += time.monotonic() - self._paused_at
                self._paused_at = 0.0
            self._pause_evt.clear()
        self.state.set_paused(False)
        self._notify()

    def resolve_pause(self) -> bool:
        """
        恢复上次退出时的暂停状态。返回 True 表示现在是暂停态。

        批次还没跑（第一次点开始）也没有活动任务时，撤掉暂停标记 ——
        否则用户重启后看到"已暂停"却没有任何东西可继续，界面永远停在
        「继续压缩」，得先点它才回到正常。
        """
        if not self._pause_evt.is_set():
            return False
        if not self._running and not self._next_pending():
            self._pause_evt.clear()
            self._paused_at = 0.0
            self.state.set_paused(False)
            self._notify()
            return False
        return True

    def _persist_batch(self, paths: Set[str]) -> None:
        """
        把这一批的耗时与硬件指标写进 state.json。

        paths 是本批次涉及的路径（通常只有一条 —— 任务之间严格串行）。
        每批记一条，同路径重跑是两条不同记录（batch_id 带起跑时刻）。

        起跑时刻优先用**当前这条任务**的 `_task_started_wall`（多条任务
        连跑时每条各记各的）；没有时退回整轮的 `_started_wall`。
        """
        if not paths:
            return
        try:
            hw = {
                "enc": self.hw_stats.summary("enc"),
                "io": self.hw_stats.summary("io"),
                "speed": self.hw_stats.summary("speed"),
                # 折线图用的点列：[[进度%, 值], ...]（每条最多 120 个点）。
                # 没数据时是 None，前端不画曲线。
                "points": {
                    k: self.hw_stats.points(k)
                    for k in ("enc", "io", "speed")
                },
                # 2026-12-24：显卡硬件三项只进「悬停详细小窗」的采样点列，
                # 不画曲线。键名与 hwstats.HWD_KEYS 一致。
                "hw_detail": {
                    k: self.hw_stats.points(k)
                    for k in getattr(self.hw_stats, "HWD_KEYS",
                                      ("dec", "temp", "power", "vram"))
                },
            }
            # 单条任务的耗时：从它自己起跑算起（暂停时长同样剔除）。
            # 整轮总耗时（elapsed_seconds）在换任务时会把前一条的时间也算进来。
            mono = getattr(self, "_task_started_mono", 0.0) or 0.0
            wall = getattr(self, "_task_started_wall", 0.0) or 0.0
            if mono and wall:
                end = self.finished_at or time.monotonic()
                elapsed = max(0.0, end - mono)
                started = time.strftime("%Y-%m-%d %H:%M:%S",
                                        time.localtime(wall))
            else:
                elapsed = self.elapsed_seconds()
                started = time.strftime(
                    "%Y-%m-%d %H:%M:%S",
                    time.localtime(getattr(self, "_started_wall", 0)
                                   or time.time() - elapsed))
            for path in paths:
                # 同 path 可能并存普通 job 与文件 job（拖拽文件建的）。
                # 这里只拿到了 path，优先取「非文件任务」的那条 —— 文件任务
                # 的批次归各自 job 的 tasks，靠 mark_batch 的 path 区分不了，
                # 但不影响计数（mark_batch 只记汇总，用于报告展示）。
                job = _find_job(self.jobs, path, None)
                if job is None:
                    job = next((j for j in self.jobs if j.path == path), None)
                if job is None:
                    continue
                tasks = job.tasks
                ok = sum(1 for t in tasks if t.status == Status.DONE)
                skip = sum(1 for t in tasks if t.status == Status.SKIPPED)
                err = sum(1 for t in tasks if t.status == Status.FAILED)
                # 规则快照（2026-12-24）：任务级，写一次就够。
                # 用 job.rule（扫描时拍的快照）而不是当前规则 ——
                # 跑批中途改了规则不能影响这条记录的描述。
                rule_snap = _rule_snapshot(getattr(job, "rule", None),
                                           self.encoder)
                self.state.mark_batch(
                    path=path, started_at=started, elapsed=elapsed,
                    files=len(tasks), hw=hw, ok=ok, skip=skip, err=err,
                    rule=rule_snap)
            self.state.save()
        except Exception:
            # 报告数据写失败不能影响收尾流程
            logger.warn("persist batch failed: "
                        + traceback.format_exc(limit=2))

    def elapsed_seconds(self) -> float:
        """
        已用时间（秒）。暂停的时长**不算进去** —— 用户要的是"干活用了多久"。

        未开始 / 从未开始过则返回 0。已完成时保留最终用时（不再增长）。
        """
        with self._lock:
            if not self.started_at:
                return 0.0
            end = self.finished_at or time.monotonic()
            total = end - self.started_at - self._paused_total
            if self._pause_evt.is_set() and self._paused_at:
                total -= (end - self._paused_at)
            return max(0.0, total)

    def cancel(self) -> None:
        """取消：立即终止正在运行的 ffmpeg（会产生不完整文件，由引擎清理）。"""
        self._cancel_evt.set()
        self._notify()

    def jobs_snapshot(self) -> List["FolderJob"]:
        """
        在锁内取一份 jobs 列表的副本，给界面层遍历用。

        为什么需要：`bridge.snapshot()` 每秒遍历一次 `self.jobs`，
        而 `remove_folder()` / `drop_job()` / `clear_folders()` 会在锁内
        pop / 替换这个列表。CPython 下并发迭代 + 删除不抛异常，但会
        **跳过元素** —— 表现为快照里少一条任务、界面闪一下
        （2026-12-13 code review 的 M-6）。概率低但属于无保护共享状态。

        调用方拿到的是浅拷贝：列表本身安全了，元素对象仍然共享
        （它们是同一个 FolderJob，本来就是让界面读的）。
        """
        with self._lock:
            return list(self.jobs)

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._pause_evt.is_set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_evt.is_set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._finished.wait(timeout)

    def retry_failed(self, folders: Optional[List[str]] = None) -> int:
        """
        把终态失败的任务重新排队（右键「重试失败的文件」）。

        返回重新排队的个数；调用方负责再 start() 一次。
        什么时候用：换过显卡驱动、关掉了占用文件的播放器之后。
        已经自动重试过、仍然失败的文件才会被收进来 —— 本轮的新失败也在此列。
        """
        picked: List[FileTask] = []
        with self._lock:
            for job in self.jobs:
                if folders and job.path not in folders:
                    continue
                for task in job.tasks:
                    if task.status != Status.FAILED:
                        continue
                    task.status = Status.PENDING
                    task.final = False
                    task.from_last_run = False
                    task.retries = 0
                    task.progress = 0.0
                    task.error = ""
                    task.stage = ""
                    task.exit_code = None
                    task.detail = ""
                    task.note = ""
                    picked.append(task)

        if not picked:
            return 0

        for task in picked:
            self.state.forget(task.src_path)
        self.state.save()
        try:
            logger.event("retry failed", count=len(picked))
        except Exception:
            pass
        self._notify()
        return len(picked)

    def _advance_queue(self) -> bool:
        """
        当前任务的文件都跑完了：结算它，换下一条。

        返回 True 表示换上了新任务（继续派发），False 表示队列空了。
        """
        task = self.job_store.running_task()
        if task is not None:
            self._settle_task(task)
            # 当前这条任务跑完了：把它的耗时与硬件指标落盘。
            # 以前只在整轮 run_encode 结束时写一次 —— 多条任务连跑时
            # `_batch_paths` 清空后只剩最后一条，前几条的数据全丢，
            # 报告页只剩「指标 —」（2026-12-21 用户报）。
            # 落盘后把统计清零，给下一条任务一轮干净的采样。
            # 记下已经写过：finally 里不再重复写同一份。
            self._persist_batch(set(self._batch_paths or ()))
            self._batch_persisted = True
            self.hw_stats.start()

        nxt = self.job_store.next_pending_task()
        if nxt is None:
            return False
        if not any(j.path == nxt.path for j in self.jobs):
            # 路径已经不在引擎里（被移除），跳过这一条继续往下
            self.finish_task(nxt, jobstore.DONE, "missing")
            return self._advance_queue()

        # 复核：用户可能在创建任务之后动过文件
        ok, reason = self.check_task_fingerprint(nxt)
        if not ok:
            self.finish_task(nxt, jobstore.STALE, reason)
            return self._advance_queue()

        self.mark_task_running(nxt)
        self._batch_paths = {nxt.path}
        self._active_path = ""
        # 新任务的起跑时刻（耗时与批次 id 的时间部分都按它算）
        self._task_started_wall = time.time()
        self._task_started_mono = time.monotonic()
        self._notify()
        return True

    def _settle_task(self, task: "jobstore.QueueTask") -> None:
        """按这条路径的实际结果结算任务（写回数字供界面显示）。"""
        job = _find_job(self.jobs, task.path,
                        getattr(task, "only_files", None))
        if job is None:
            self.finish_task(task, jobstore.DONE, "missing")
            return
        with self._lock:
            task.done_count = sum(
                1 for t in job.tasks if t.status == Status.DONE)
            task.failed_count = sum(
                1 for t in job.tasks if t.status == Status.FAILED)
            task.saved_bytes = sum(
                t.saved_bytes for t in job.tasks
                if t.status in (Status.DONE, Status.SKIPPED))
        self.finish_task(task, jobstore.DONE)

    def _dispatch_loop(self) -> None:
        """派发线程：维护最多 CONCURRENCY 个并发任务。"""
        pool = ThreadPoolExecutor(max_workers=self.run.encode_concurrency,
                                  thread_name_prefix="vidslim-worker")
        futures: Dict[Future, FileTask] = {}

        try:
            while True:
                if self._cancel_evt.is_set():
                    break

                # 派发新任务（暂停时不派发）
                if not self._pause_evt.is_set():
                    while len(futures) < self.run.encode_concurrency:
                        task = self._next_pending()
                        if task is None:
                            break
                        task.status = Status.ENCODING
                        if not task.note:
                            task.note = i18n.t("status.encoding_short") if task.will_encode else i18n.t("status.copying")
                        task.progress = 0.0
                        futures[pool.submit(self._process_one, task)] = task
                        self._notify()

                if not futures:
                    # 没有在跑的文件了：要么全做完，要么暂停中
                    if self._pause_evt.is_set() and not self._cancel_evt.is_set():
                        time.sleep(0.2)
                        continue
                    # 队列里还有下一条就接着跑，整批结束才退出。
                    # 一条任务跑完不等于整个队列跑完 —— 以前这里直接 break，
                    # 队列化之后那样会导致"只处理第一条、剩下的不动"。
                    if self._advance_queue():
                        continue
                    break

                done, _ = wait(list(futures.keys()),
                               timeout=0.3, return_when=FIRST_COMPLETED)
                for future in done:
                    task = futures.pop(future, None)
                    if task is None:
                        continue
                    try:
                        future.result()
                    except Exception as exc:  # 兜底：工作线程里的意外异常
                        self._fail(task, i18n.t("error.internal", error=exc),
                                   stage=failure.INTERNAL)
                    self._after_task(task)

        finally:
            pool.shutdown(wait=True)
            with self._lock:
                self._running = False
                # 下面写批次记录要用，先存一份再清空
                finished_paths = set(self._batch_paths or ())
                self._batch_paths = None
                self._active_path = ""
                self._active_rule_id = ""
                if not self.finished_at:
                    self.finished_at = time.monotonic()
            self._finished.set()
            try:
                from . import power
                power.allow_sleep()
            except Exception:
                pass

            # 批次级报告数据：耗时 + 硬件指标。以前只活在内存里，
            # 重启就没了 —— 报告只剩"改了什么"，缺了"跑得怎么样"，
            # 而后者恰恰是看报告的主要目的（用户 2026-12-13 指出）。
            # 正常跑完时 _advance_queue 已经为最后一条任务写过（_batch_persisted），
            # 这里只兜底「没走 _advance_queue 就退出」的情况（如取消）。
            if not getattr(self, "_batch_persisted", False):
                self._persist_batch(finished_paths)

            try:
                tasks = [t for job in self.jobs for t in job.tasks]
                logger.event(
                    "batch end",
                    done=sum(1 for t in tasks if t.status == Status.DONE),
                    skipped=sum(1 for t in tasks if t.status == Status.SKIPPED),
                    failed=sum(1 for t in tasks if t.status == Status.FAILED),
                    min=round(self.elapsed_seconds() / 60, 1),
                    saved_gb=round(self.saved_bytes / (1024 ** 3), 2),
                )
            except Exception:
                pass

            self._persist_folders()
            self.state.save()
            self.cache.save()
            # 报告不落盘：输出目录只放视频成品。
            # 看报告走列表右键 →「查看处理报告」（实时从任务状态渲染）。
            self._notify()
            if self.on_all_done:
                try:
                    self.on_all_done()
                except Exception:
                    pass

    def _eligible_jobs(self) -> List[FolderJob]:
        """
        本批次允许处理的路径，按列表顺序（= 队列顺序）。

        **"还有活"包括正在编码中的文件**，不能只看 PENDING ——
        只看 PENDING 的话，一条只剩 1 个文件的路径刚派发出去就被
        判为"已跑完"，立即切换下一条，两条路径同时被占用（历史问题）。
        """
        batch = self._batch_paths
        return [j for j in self.jobs
                if (batch is None or j.path in batch)
                and any(t.status in (Status.PENDING, Status.ENCODING)
                        for t in j.tasks)]

    def _active_job(self) -> Optional[FolderJob]:
        """当前占用中的路径（界面据此锁规则）。没有在跑则为 None。"""
        with self._lock:
            if not self._running:
                return None
            path = self._active_path
            if not path:
                return None
            return next((j for j in self.jobs if j.path == path), None)

    @property
    def active_path(self) -> str:
        """当前正在处理的路径。空串表示没有路径被占用。"""
        return self._active_path if self._running else ""

    def _next_pending(self) -> Optional[FileTask]:
        """
        取下一个要处理的文件。

        **只在当前路径内取，不跨路径**：并发是"一条路径里同时压几个文件"，
        不是"同时压几条路径"。这样锁总是只锁一条路径、一条规则，
        用户能改别的路径和别的规则。逐个路径跑完再切下一条。

        路径里没有待处理文件了就切到下一条 —— 切换只发生在
        "这条路径全跑完"的时刻，所以不会出现两条路径同时占用的中间态。
        """
        with self._lock:
            jobs = self._eligible_jobs()
            if not jobs:
                self._active_path = ""
                return None

            # 当前路径还有活就继续用它
            cur = next((j for j in jobs if j.path == self._active_path), None)
            if cur is not None:
                for task in cur.tasks:
                    if task.status == Status.PENDING:
                        return task
                # 这条路径还有文件在编码中：本次不派发。
                # 返回 None 让派发循环等它们跑完，再切下一条路径。
                if any(t.status == Status.ENCODING for t in cur.tasks):
                    return None

            # 当前路径真的跑完了（或还没选路径）：切下一条
            nxt = jobs[0]
            self._active_path = nxt.path
            for task in nxt.tasks:
                if task.status == Status.PENDING:
                    # 切换路径后要重算并发数：新路径可能只有 1 个文件
                    self._active_rule_id = getattr(nxt.rule, "id", "")
                    return task
        return None

    def _after_task(self, task: FileTask) -> None:
        with self._lock:
            job = next((j for j in self.jobs if j.path == task.folder), None)
            if job:
                job.processed = sum(
                    1 for t in job.tasks
                    if t.status in (Status.DONE, Status.SKIPPED, Status.FAILED))
                if job.total_files and job.processed >= job.total_files:
                    job.status = "done"
            # 进度口径：**只数要压缩的**。
            # 跳过的不进分子也不进分母 —— 进度条上那行是「已压 / 可压缩」，
            # 把"判定为不用压"的文件也算进去，用户会看到 27 个待处理里
            # 有 23 个瞬间完成（2026-12-13 用户指出：进度条应该是可压缩
            # 的总数，不是压缩+跳过的总数）。
            if task.status == Status.DONE:
                self.done_count += 1
                self.saved_bytes += task.saved_bytes
            elif task.status == Status.SKIPPED:
                # 跳过不推进压缩进度，但要累计已省体积
                self.saved_bytes += task.saved_bytes
            elif task.status == Status.FAILED:
                # 失败也算"这一路处理完了"——不算的话进度会卡在 90%
                # 这种地方永远不到头。但只对**本来要压**的才算，
                # 否则分母里没有它，加了就会顶到 100% 以上。
                if task.plan and task.plan.will_encode:
                    self.done_count += 1

            # 写完成记录（成功/跳过/失败都记，失败的不算完成）
            if task.status in (Status.DONE, Status.SKIPPED):
                # 记下压这个文件用的规则指纹：下次换参数时靠它判断
                # 旧成品还算不算数（见 _collect_reusable_outputs）
                _r = getattr(task.plan, "rule", None) if task.plan else None
                self.state.mark_done(
                    task.src_path,
                    action="encoded" if task.status == Status.DONE else "skipped",
                    out_path=task.out_path if task.out_written else "",
                    src_size=task.src_size,
                    out_size=task.out_size,
                    note=task.note,
                    rule_sig=_r.signature(self.encoder) if _r is not None else "",
                    # 报告表的「耗时」列。跳过的不花时间，传 0。
                    elapsed=(task.elapsed
                             if task.status == Status.DONE else 0.0),
                )
            elif task.status == Status.FAILED:
                self.state.mark_done(
                    task.src_path, action="failed",
                    out_path=task.out_path if task.out_written else "",
                    src_size=task.src_size, out_size=task.out_size,
                    note=task.error,
                    elapsed=task.elapsed,
                )

        self.state.save()

        try:
            logger.event(
                "processing end",
                file=task.filename,
                result=task.status,
                sec=f"{task.elapsed:.1f}" if task.elapsed else "",
                src_mb=round(task.src_size / (1024 * 1024), 1),
                out_mb=round(task.out_size / (1024 * 1024), 1),
                err=(task.error or "")[:200],
            )
        except Exception:
            pass

        if self.on_file_done:
            try:
                self.on_file_done(task)
            except Exception:
                pass
        self._notify()

    # ==================================================================
    # 单任务处理
    # ==================================================================

    def _process_one(self, task: FileTask) -> None:
        """处理一个文件（在工作线程中执行）。"""
        # 这里**不建输出目录**。全跳过的任务根本不产出文件，
        # 提前 makedirs 会留下一个空文件夹（用户 2026-12-13 指出）。
        # 真正要写的时候由 _write_output 里的 makedirs 兜住 ——
        # 那句在各个 _place_output 分支之前，覆盖所有写出路径。
        # 别处的 isdir 判断（_collect_reusable_outputs / 清理）本来就
        # 容忍目录不存在，所以这里去掉是安全的。

        # 每个文件都记一笔开始：万一崩在这个文件上，日志最后一行就是它
        try:
            logger.event(
                "processing start",
                file=task.filename,
                act="encode" if (task.plan and task.plan.will_encode) else "skip",
                src_mb=round(task.src_size / (1024 * 1024), 1),
                dur=f"{task.duration:.0f}s" if task.duration else "",
            )
        except Exception:
            pass

        if task.info is None or task.plan is None or task.info.probe_error:
            # 探测失败是确定性的（同一个文件再读一次还是读不出来），
            # 直接定格，别浪费一次重试
            self._fail(task, task.info.probe_error if task.info else i18n.t("error.probe_failed"),
                       stage=failure.PROBE)
            task.final = True
            return

        if self._cancel_evt.is_set():
            task.status = Status.CANCELLED
            return

        # 源文件已经不存在了（同样是确定性的，重试没意义）
        if not os.path.isfile(task.src_path):
            self._fail(task, i18n.t("error.src_missing"), stage=failure.PROBE)
            task.final = True
            return

        if task.plan.will_encode:
            # 编码要往输出目录写成品，这里必须先把目录备好 ——
            # _encode 内部不建目录（它只管调 ffmpeg）。
            os.makedirs(task.out_dir, exist_ok=True)
            self._encode(task)
        else:
            # 跳过分三种落地方式（不产出 / 复制 / 重封装），
            # 要不要建目录、要不要写文件都由 _skip 自己判断 ——
            # 纯跳过时它直接 return，不留空文件夹
            # （用户 2026-12-13 指出：全跳过的任务不该创建 out）。
            self._skip(task)

        # ---- 自动重试 ----
        # 编码、写入类失败常由瞬时冲突引起（显卡编码器已占满、目标文件
        # 被播放器锁定），等待后重试通常即可成功。探测与校验是确定性的
        # —— 相同输入必然得到相同结果，重试没有意义。
        rule = task.plan.rule if task.plan else None
        retry_limit = int(rule.retries) if rule is not None else config.RETRY_TIMES
        if (task.status == Status.FAILED
                and task.retries < retry_limit
                and failure.retryable(task.stage)
                and not self._cancel_evt.is_set()):
            task.retries += 1
            task.status = Status.ENCODING
            task.note = i18n.t("task.attempt", n=task.retries + 1)
            task.error = ""
            task.progress = 0.0
            self._notify()
            try:
                logger.event("auto retry", file=task.filename,
                             stage=failure.label(task.stage),
                             n=task.retries)
            except Exception:
                pass
            # 等一会儿：给占用它的程序一点松手的时间。
            # 这会占住一个并发槽，但重试是少数情况，不值得为此单开调度。
            #
            # 用 _cancel_evt.wait 而不是 time.sleep：取消要能立刻穿透。
            # 裸 sleep 的话，用户点了取消还得等满 RETRY_DELAY_SEC，
            # 而 pool.shutdown(wait=True) 会一起等，表现为"点了没反应"
            # （2026-12-13 code review 的补充项）。
            if self._cancel_evt.wait(config.RETRY_DELAY_SEC):
                # wait 返回 True = 等待期间被 set 了 = 用户取消
                task.status = Status.CANCELLED
                return
            if self._cancel_evt.is_set():
                task.status = Status.CANCELLED
                return
            if task.plan.will_encode:
                # 和首次调用一致：编码前确保目录在（第一次可能因为
                # 权限/占用没建成，重试时再试一次）
                try:
                    os.makedirs(task.out_dir, exist_ok=True)
                except OSError:
                    pass
                self._encode(task)
            else:
                self._skip(task)

        if task.status == Status.FAILED:
            # 重试机会用完了（或这类失败根本不该重试）→ 定格，
            # 本轮不再碰它，只能靠右键「重试失败的文件」手动重来
            task.final = True

    def _encode(self, task: FileTask) -> None:
        """编码 → 校验 → 改名。任一步失败都作废输出，源文件不动。"""
        tmp_path = encoder.temp_output_path(task.out_path)
        encoder.cleanup(tmp_path)

        try:
            cmd = encoder.build_command(task.info, task.plan, tmp_path)
        except (ValueError, KeyError) as exc:
            self._fail(task, i18n.t("error.build_cmd", error=exc),
                       stage=failure.INTERNAL)
            return

        def on_progress(frac: float, status: Dict[str, float]) -> None:
            task.progress = frac
            task.speed = status.get("speed", 0.0)
            task.frames = int(status.get("frame", 0))
            self._notify()

        result = encoder.run_encode(cmd, total_duration=task.info.duration,
                                    progress_cb=on_progress,
                                    cancel_evt=self._cancel_evt)
        task.elapsed = result.elapsed
        task.speed = result.speed or task.speed
        task.frames = result.frames or task.frames
        task.note = "；".join(cmd.notes) if cmd.notes else ""

        if result.cancelled or self._cancel_evt.is_set():
            encoder.cleanup(tmp_path)
            task.status = Status.CANCELLED
            return

        if not result.ok:
            encoder.cleanup(tmp_path)
            self._fail(task, result.error or i18n.t("error.encode_failed"),
                       stage=failure.ENCODE, exit_code=result.returncode,
                       log_text=result.log)
            return

        # ---- 强制校验 ----
        verification = verify.verify_output(task.info, task.plan, tmp_path)
        if not verification.ok:
            encoder.cleanup(tmp_path)
            if _only_size_issue(verification):
                # 技术上没问题，只是没变小 —— 这不是故障，是源本身已经够紧凑，
                # 换上压过的版本只会平白损失一点画质。按"跳过"处理。
                self._mark_incompressible(task, task.src_size)
            else:
                self._fail(task,
                           i18n.t("engine.verify_failed",
                                  detail=verification.summary()),
                           stage=failure.VERIFY)
            return

        # ---- 省得太少就别换了 ----
        # 走到这儿说明产物本身是合格的，只是省下的空间微不足道
        # （低于 MIN_SAVING_RATIO）。这种情况留原文件更划算。
        out_size = _file_size(tmp_path)
        if not _worth_keeping(task.src_size, out_size,
                              task.plan.rule if task.plan else None):
            encoder.cleanup(tmp_path)
            self._mark_incompressible(task, out_size)
            return

        # ---- VMAF 抽检 ----
        self._maybe_check_vmaf(task, tmp_path, verification)

        # ---- 通过：改名落地 ----
        try:
            if os.path.exists(task.out_path):
                os.remove(task.out_path)
            os.replace(tmp_path, task.out_path)
        except OSError as exc:
            encoder.cleanup(tmp_path)
            self._fail(task, i18n.t("error.write_output", error=exc),
                       stage=failure.WRITE)
            return

        task.out_size = os.path.getsize(task.out_path)
        task.out_written = True
        task.progress = 1.0
        task.status = Status.DONE
        if task.note:
            task.note = task.note + i18n.t("task.verified_suffix")
        else:
            task.note = i18n.t("task.verified")

    def _maybe_check_vmaf(self, task: FileTask, dist_path: str,
                          verification: verify.VerifyResult) -> None:
        """按抽样频率做 VMAF 校验（0 表示全部校验）。"""
        rule = task.plan.rule if task.plan else None
        every = int(rule.vmaf_every) if rule is not None else config.VMAF_SAMPLE_EVERY
        with self._lock:
            self._vmaf_counter += 1
            index = self._vmaf_counter
        # 每 N 个抽 1 个；第一个总是抽 —— 否则处理不足 N 个的批次
        # （用户常见的一次几十个）永远拿不到画质数据
        if every > 0 and index != 1 and index % every != 0:
            return

        video = task.info.video
        if video is None:
            return

        # 只有**降过帧**的输出才需要把参考流也转到同一帧率。
        # 没降帧时必须传 None —— 否则 `fps=23.976` 这类小数帧率会引入精度漂移
        # （真实是 24000/1001），两路帧数对不上，VMAF 会崩到 20 分那种离谱值。
        fps = task.plan.fps.fps if task.plan.fps.changed else None

        start, span = verify.pick_vmaf_window(task.info)
        score = verify.compute_vmaf(
            dist_path, task.src_path,
            width=task.plan.resolution.width,
            height=task.plan.resolution.height,
            fps=fps,
            ref_start=start,
            duration=span,
            dist_start=start,
        )
        if score is None:
            return

        # 只作为参考值记录，不当失败条件。
        # 实测：源本身是 H.264 这类有损编码时，它的压缩伪影和重编码产生的新伪影
        # 并不相同，VMAF（拿源当参考）会天然低估 —— 把码率加倍（CQ 20，
        # 体积甚至超过源）分数也只从 81 升到 84。所以低分不代表观感差。
        task.vmaf = score
        verification.vmaf = score

    def _mark_incompressible(self, task: FileTask, out_size: int) -> None:
        """
        压不动：源本身已经够紧凑，AV1 在这个画质目标下榨不出空间。

        **这不是故障**，所以状态是"跳过"而不是"失败" —— 报告里不该出现
        一个吓人的红字。落地方式与其它跳过一样，由应用配置的「跳过处理」决定。

        结论会记进缓存（cache.json），下次遇到同一个文件连编码都省掉
        —— 这类文件往往要十几分钟才能压完，白跑一次很心疼。
        """
        from . import report      # 只用它的体积格式化；顶层 import 会成环

        rule = task.plan.rule if task.plan else None
        need = float(rule.min_saving) if rule is not None else config.MIN_SAVING_RATIO
        enc = {"av1": "AV1", "hevc": "HEVC"}.get(self.encoder, "AV1")

        src, out = task.src_size, out_size
        if src and out:
            delta = src - out
            if delta <= 0:
                why = i18n.t("reason.bigger", size=report.human_size(abs(delta)))
            else:
                why = i18n.t("reason.low_saving",
                             pct=f"{delta / src * 100:.1f}",
                             need=f"{need * 100:.0f}")
        else:
            why = i18n.t("reason.no_smaller")

        # 复用跳过流程：把原文件（或重封装成 MP4）放进输出目录
        self._skip(task)
        if task.status == Status.SKIPPED:
            task.note = i18n.t("task.incompressible", enc=enc, why=why)
            task.stage = ""
            task.error = ""
            self._remember_incompressible(task)
        # _skip 内部失败的话维持它的失败结论（连复制都做不到是真失败）

    def _remember_incompressible(self, task: FileTask) -> None:
        """把"这个文件压不动"记进缓存，下次直接跳过。"""
        if self.cache is None or not task.folder:
            return
        try:
            self.cache.mark_incompressible(task.folder, task.filename)
        except Exception:
            pass        # 记不进去也不该影响处理流程

    def _place_output(self, src: str, dst: str, writer,
                      cancel_evt=None) -> Tuple[bool, int, str]:
        """
        把产物安全地放到 `dst`：**只有确认能播才给正式文件名**。

        流程：先写到临时名 → 校验是不是一个能正常播放的视频 → 通过才改名。

        为什么必须这样：
        用户的习惯是把 `vsOutput` 里的成品整批剪切回源目录**覆盖**同名源文件。
        中断留下的文件是"同名、有体积、但没写 moov 播不了"，
        这个覆盖动作会把还能用的原片永久毁掉。

        所以判据是"**确认成功**"而不是"操作没报错"：
        · 写入成功但校验不过 → 删掉临时文件，不留正式名；
        · 进程被杀/关机 → 只有临时名残留，用户剪切也覆盖不到源文件。

        `writer(tmp)` 负责真正写文件，返回 (是否成功, 字节数, 错误说明)。
        返回 (是否落地成功, 字节数, 失败原因)。
        """
        tmp = encoder.temp_output_path(dst)
        encoder.cleanup(tmp)
        try:
            ok, size, error = writer(tmp)
            if not ok:
                encoder.cleanup(tmp)
                return False, 0, error or i18n.t("error.write_output", error="")
            if cancel_evt is not None and cancel_evt.is_set():
                # 已取消：不确认产物，删掉临时文件（取消不是"成功"）
                encoder.cleanup(tmp)
                return False, 0, i18n.t("state.cancelled")
            playable, why = verify.is_playable_video(tmp)
            if not playable:
                encoder.cleanup(tmp)
                return False, 0, i18n.t("verify.not_playable") + f"：{why}"
            try:
                if os.path.exists(dst):
                    os.remove(dst)
                os.replace(tmp, dst)
            except OSError as exc:
                encoder.cleanup(tmp)
                return False, 0, i18n.t("error.write_output", error=exc)
            return True, size or os.path.getsize(dst), ""
        except Exception as exc:      # 写盘这一步不能再抛出去拖垮整批
            encoder.cleanup(tmp)
            return False, 0, i18n.t("error.write_output", error=exc)

    def _skip(self, task: FileTask) -> None:
        """
        跳过编码的文件按应用配置的「跳过处理」落地。

        skip  = 输出目录不生成文件
        copy  = 原样复制，保留源扩展名
        remux = MP4 直接复制；其他容器用 -c copy 重封装为 MP4
        三条路径都算完成，只有真正写了产物才记 out_written。
        """
        rule = getattr(task.plan, "rule", None) if task.plan else None
        action = (rule.skip_action if rule is not None
                  else str(config.SKIP_ACTION))
        src = task.src_path

        if action == "skip":
            task.out_size = 0
            task.out_written = False
            task.status = Status.SKIPPED
            task.note = i18n.t("task.skip_no_file")
            task.progress = 1.0
            return

        os.makedirs(task.out_dir, exist_ok=True)

        if action == "copy":
            ext = os.path.splitext(src)[1] or ".mp4"
            dst = os.path.splitext(task.out_path)[0] + ext
            task.out_path = dst
            ok, size, error = self._place_output(
                src, dst,
                lambda tmp: self._copy_to(src, tmp))
            if ok:
                task.out_size = size
                task.out_written = True
                task.status = Status.SKIPPED
                task.note = i18n.t("task.copy_original")
                task.progress = 1.0
            else:
                self._fail(task, error, stage=failure.WRITE)
            return

        # remux：保持「使用 MP4 复制」的既有行为
        dst = task.out_path
        if os.path.splitext(src)[1].lower() == ".mp4":
            # 已经是 MP4：字节级复制最快
            ok, size, error = self._place_output(
                src, dst, lambda tmp: self._copy_to(src, tmp))
            if ok:
                task.out_size = size
                task.out_written = True
                task.status = Status.SKIPPED
                task.note = i18n.t("task.thin_copied")
                task.progress = 1.0
                return
            self._fail(task, error, stage=failure.WRITE)
            return

        # 其他容器：只换容器不重编码，零画质损失
        ok, size, error = self._place_output(
            src, dst,
            lambda tmp: self._remux_to(src, tmp),
            cancel_evt=self._cancel_evt)
        if ok:
            task.out_size = size
            task.out_written = True
            task.status = Status.SKIPPED
            task.note = i18n.t("task.thin_remuxed")
            task.progress = 1.0
            return

        if self._cancel_evt.is_set():
            task.status = Status.CANCELLED
            return

        # 重封装失败（老编码嵌不进去）→ 原样复制兜底，保证不丢文件。
        # 同样走 _place_output：确认能播才给正式名。
        ok, size, error = self._place_output(
            src, dst, lambda tmp: self._copy_to(src, tmp))
        if ok:
            task.out_size = size
            task.out_written = True
            task.status = Status.SKIPPED
            task.note = i18n.t("task.thin_remux_failed")
            task.progress = 1.0
        else:
            self._fail(task, error, stage=failure.WRITE)

    # ---- 写盘的三种方式（统一给 _place_output 用） ----

    @staticmethod
    def _copy_to(src: str, tmp: str) -> Tuple[bool, int, str]:
        """字节级复制到临时路径。"""
        result = encoder.copy_file(src, tmp)
        if result.ok:
            return True, result.size, ""
        return False, 0, result.error or ""

    def _remux_to(self, src: str, tmp: str) -> Tuple[bool, int, str]:
        """只换容器（-c copy）到临时路径。"""
        result = encoder.remux_to_mp4(src, tmp, cancel_evt=self._cancel_evt)
        if result.ok:
            return True, os.path.getsize(tmp) if os.path.exists(tmp) else 0, ""
        return False, 0, result.error or ""

    def _fail(self, task: FileTask, reason: str,
              stage: str = "", exit_code: Optional[int] = None,
              log_text: str = "") -> None:
        """
        失败处理：**不产出任何文件**，只记录失败原因。

        为什么不再复制原文件（2026-11-27 用户定的）：
        以前失败会把原文件复制进输出目录并给它正式文件名，理由是
        "用户整批替换回去时不会少片子"。这个理由不成立 ——
        用户剪切回去覆盖的是**源目录**，而 VidSlim 从不动源文件，
        源片本来就在那儿，不会少。反而复制出来的那份会被误当成压缩成果，
        一旦源文件本身是坏的，就真的把好文件覆盖了。

        现在的规则只有一条：**只有确认成功才有正式文件名**。
        失败只留两样：界面/报告里的原因，和 logs\\failures 里的详情。

        stage 决定两件事：报告里怎么写（中文阶段名），以及要不要自动重试
        （见 failure.retryable —— 探测、校验这类确定性失败重试没意义）。
        """
        stage = stage or failure.INTERNAL
        task.status = Status.FAILED
        task.stage = stage
        task.exit_code = exit_code
        task.error = failure.summarize(stage, reason, exit_code, log_text)
        task.detail = failure.save_detail(
            task.src_path, stage, reason, exit_code=exit_code,
            log_text=log_text, src_size=task.src_size, out_path=task.out_path,
            attempt=task.retries + 1)

        # 清掉可能残留的半成品：本次早先也许已经写过临时文件
        task.out_written = False
        task.out_size = 0
        if task.out_path:
            try:
                encoder.cleanup(encoder.temp_output_path(task.out_path))
            except Exception:
                pass
        task.note = i18n.t("task.fail_plain", reason=reason)

    # ==================================================================
    # 清理与统计
    # ==================================================================

    def cleanup_temp_files(self) -> int:
        """
        清掉上次中断留下的临时文件：
          1. 输出目录里被中断的编码产物（.vidslim_tmp_*）—— 占空间且放不了
          2. 工具目录里被强杀时残留的写文件临时件（.vidslim_*.tmp）
        """
        removed = 0

        # 1. 输出目录里的不完整产物
        for job in self.jobs:
            out_dir = job.out_dir
            if not os.path.isdir(out_dir):
                continue
            try:
                for name in os.listdir(out_dir):
                    if name.startswith(encoder.TEMP_PREFIX):
                        try:
                            os.remove(os.path.join(out_dir, name))
                            removed += 1
                        except OSError:
                            pass
            except OSError:
                pass

        # 2. 工具目录里的写文件残骸
        try:
            for name in os.listdir(config.APP_DIR):
                if name.startswith(".vidslim_") and name.endswith(".tmp"):
                    try:
                        os.remove(os.path.join(config.APP_DIR, name))
                        removed += 1
                    except OSError:
                        pass
        except OSError:
            pass

        return removed

    def output_need(self, job: FolderJob) -> int:
        """
        这个路径本次会往 vsOutput 写多少字节。

        「跳过处理」决定跳过的文件占不占空间：skip 不写；copy / remux 写一份
        约等于源体积的文件。已完成的任务用真实产物体积，最准。
        """
        total = 0
        for task in job.tasks:
            if task.status in (Status.DONE, Status.SKIPPED):
                total += max(0, int(task.out_size or 0))
                continue
            if not task.plan:
                continue
            if task.plan.will_encode:
                total += int(task.plan.skip.estimated_size
                             or (task.info.size if task.info else 0))
                continue
            rule = getattr(task.plan, "rule", None) or job.rule
            action = (rule.skip_action if rule is not None
                      else str(config.SKIP_ACTION))
            if action != "skip":
                total += int(task.src_size
                             or (task.info.size if task.info else 0))
        return total

    def check_disk_space_queue(self) -> Dict[str, Any]:
        """
        队列级空间检查：**按磁盘分组**统计本次要写多少。

        为什么要按磁盘而不是按路径：同一个盘上放三个路径，各自看都"够"，
        合起来就不够了。所以先把要写的字节按盘累加，再跟该盘可用空间比。

        这一版取代了原来"每个任务单独提示"的做法 —— 现在可以排队
        一串任务并且压完自动关机，逐条提示会在无人值守时弹给空椅子看。
        改成只在**用户在场的那一刻**检查：点开始时、往队列添加时。

        返回 {"ok": True, "groups": [...]}，每组：
          {anchor, drive, need, free, tasks:[路径...]}
        """
        groups: Dict[str, Dict] = {}
        with self._lock:
            jobs = list(self.jobs)

        # 只算勾选的路径。没勾选的是"等待排队"，用户可能只是想先排着，
        # 把它算进空间需求会让提示凭空变严重。
        store = self.job_store
        for job in jobs:
            task = store.task_of_path(job.path) if store else None
            if task is not None and not getattr(task, "checked", True):
                continue

            need = self.output_need(job)
            if need <= 0:
                continue
            anchor = job.path if os.path.isdir(job.path) else os.path.dirname(job.path)
            try:
                drive = os.path.splitdrive(os.path.abspath(anchor))[0].upper()
            except Exception:
                drive = anchor
            g = groups.setdefault(drive, {"anchor": anchor, "drive": drive,
                                          "need": 0, "free": 0, "tasks": []})
            g["need"] += need
            g["tasks"].append(job.path)

        # 可用空间取该盘当前值（同一盘重复取一次就够）
        for g in groups.values():
            try:
                g["free"] = shutil.disk_usage(g["anchor"]).free
            except OSError:
                g["free"] = -1          # 取不到就不判断，别误报

        out = []
        for g in groups.values():
            if g["free"] < 0:
                continue
            # 留 20% 余量：编码过程有临时文件，卡着算容易半路写满
            if g["free"] < g["need"] * 1.2:
                g["short"] = int(g["need"] * 1.2) - g["free"]
                out.append(g)

        out.sort(key=lambda x: -x.get("short", 0))
        return {"ok": True, "groups": out}

    def check_disk_space(self, paths: Optional[Iterable[str]] = None) -> List[str]:
        """
        开工前检查磁盘空间，不够就说明要多少。返回警告列表。

        只统计本批次（勾选的路径）；输出占用按当前「跳过处理」估算。
        """
        batch = set(paths) if paths is not None else None
        warnings: List[str] = []
        for job in self.jobs:
            if batch is not None and job.path not in batch:
                continue
            need = self.output_need(job)
            if need <= 0:
                continue
            anchor = job.path if os.path.isdir(job.path) else os.path.dirname(job.path)
            try:
                free = shutil.disk_usage(anchor).free
            except OSError:
                continue
            # 留 20% 余量
            if free < need * 1.2:
                warnings.append(i18n.t("disk.low_space",
                                       path=job.path, need=_gb(need),
                                       free=_gb(free)))
        return warnings

    # ==================================================================
    # 汇总（界面用）
    # ==================================================================

    def snapshot(self) -> Dict:
        """线程安全地取一份状态快照给界面渲染。"""
        with self._lock:
            jobs = list(self.jobs)
            running = self._running
            paused = self._pause_evt.is_set()

            # 统计条只算**勾选的**路径。没勾选的是"等待排队"，
            # 它不参与执行，把它算进合计会让"预计耗时"凭空变长。
            # 用 path 去队列里查勾选状态（engine 不持有任务对象本身）。
            checked_paths = None
            try:
                tasks = list(self.job_store.tasks)
                queued = {t.path for t in tasks}
                checked_paths = {t.path for t in tasks
                                 if getattr(t, "checked", True)}
                # 引擎里有、队列里**根本没有**的路径（刚 add_folder 还没
                # enqueue、或队列文件被清理过）：不能当成"未勾选"排除掉，
                # 否则统计条和进度条会一起归零，看起来像数据没了。
                # 只有明确在队列里且 checked=False 的才算不参与。
                loose = {j.path for j in jobs if j.path not in queued}
                if loose:
                    checked_paths |= loose
            except Exception:
                checked_paths = None      # 拿不到就按全选处理，别让统计消失

            def _counted(job) -> bool:
                return checked_paths is None or job.path in checked_paths

            counted = [j for j in jobs if _counted(j)]

            totals = {
                "files": sum(j.total_files for j in counted),
                "encode": sum(j.encode_count for j in counted),
                "skip": sum(j.skip_count for j in counted),
                "duration": sum(j.total_duration for j in counted),
                "size": sum(j.total_size for j in counted),
                "estimated": sum(self.output_need(j) for j in counted),
                "estimated_seconds": sum(j.estimated_seconds for j in counted),
            }

            all_tasks = [t for j in jobs for t in j.tasks]
            done = sum(1 for t in all_tasks
                       if t.status in (Status.DONE, Status.SKIPPED))
            failed = sum(1 for t in all_tasks if t.status == Status.FAILED)
            active = [t for t in all_tasks if t.status == Status.ENCODING]

            current = active[0] if active else None

            elapsed = self.elapsed_seconds()
            # 进度条按**本批次**算，不按"全部任务"：
            # all_tasks 里混着复用的成品和历史完成记录，一点开始就显示
            # 91% 会让人以为跑了一大半（2026-12-11 用户提的）。
            # 没跑过（batch_total=0）就 0%，跑完按实际处理数收尾。
            # 没跑过（batch_total=0）的时候，分母不能是"全部任务数"——
            # 那会把判定为跳过的一起算进去（27 而不是 4），而且用户
            # 取消勾选某条路径时这个数也不会变（2026-12-13 用户报的
            # 第二个问题）。改成**按当前勾选状态实时数一遍要压的**。
            if self.batch_total:
                shown_total = self.batch_total
                shown_done = self.done_count
                progress = min(1.0, self.done_count / self.batch_total)
            else:
                # 没跑过时按勾选状态实时数一遍要压的。
                #
                # ⚠️ 两种数据来源都要数，缺一不可：
                #   ① engine.jobs 里的 task（本次会话扫过的）
                #   ② queue.json 里的 QueueTask（**重启后**路径只在队列里，
                #      engine.jobs 是空的 —— 只数 ① 会得 0，界面显示
                #      "0 / 0" 而上面统计条明明写着"可压缩 4"）
                # 2026-12-13 用户第二次报的就是这个：勾选了却显示 0/0。
                #
                # ② 的算法必须和 bridge.task_view() 一致：优先用 job 的
                # encode_count，没有 job 就 file_count - skip_count
                # （skip_count 已含"复用成品"，减法才对得上）。
                counted_paths = {j.path for j in counted}
                shown_total = sum(
                    1 for j in counted for t in j.tasks
                    if t.status == Status.PENDING
                    and t.plan and t.plan.will_encode)
                try:
                    for qt in self.job_store.tasks:
                        if not getattr(qt, "checked", True):
                            continue
                        # 本次会话已经扫过这条路径：上面已经数过，别重复
                        if qt.path in counted_paths:
                            continue
                        shown_total += max(0, int(qt.file_count or 0)
                                           - int(qt.skip_count or 0))
                except Exception:
                    pass
                shown_done = 0
                progress = 0.0

            # 剩余时间：按已完成任务的实际速度滚动修正
            eta = self._estimate_remaining(all_tasks, elapsed, done + failed)

            try:
                from . import power
                sleep_blocked = power.is_active()
            except Exception:
                sleep_blocked = False

            return {
                "running": running,
                "paused": paused,
                "sleep_blocked": sleep_blocked,
                "cancelled": self._cancel_evt.is_set(),
                "jobs": [self._job_snapshot(j) for j in jobs],
                "totals": totals,
                "done": done,
                "failed": failed,
                # total = 本批次**要压缩**的文件数（不是全部任务数，
                # 也不含判定为跳过的）。进度条那行是"已压 / 可压缩"。
                "total": shown_total,
                "batch_done": shown_done,
                "progress": progress,
                "elapsed": elapsed,
                "eta": eta,
                # 已省：按**当前列表里的任务**算，不用全局累加器。
                # 累加器在用户把路径删掉之后仍然留着数，界面就会出现
                # "列表空的、却写着已省 2.21GB"这种对不上的显示。
                "saved": sum(t.saved_bytes for t in all_tasks),
                "current_file": current.filename if current else "",
                "current_path": current.src_path if current else "",
                # 状态栏的「正在压缩」要轮播所有在跑的文件，不能只看第一路。
                # 单路时就是一条；并发多路时前端每 3 秒换一条。
                "active_files": [
                    {"name": t.filename, "path": t.src_path}
                    for t in active
                ],
                "current_progress": current.progress if current else 0.0,
                "current_speed": current.speed if current else 0.0,
                "active_count": len(active),
                # 本批次平均压缩速度：只用**真正编过码**的任务，
                # 跳过的文件不产生帧，混进来会把平均值拉低。
                "avg_speed": self._avg_speed(all_tasks),
            }

    @staticmethod
    def _avg_speed(tasks: List[FileTask]) -> float:
        """
        本批次的平均「倍速」= 总片长 ÷ 总耗时。

        取平均而不是取当前那个，是为了不随任务轮换跳变；分母是实际耗时，
        暂停的空转不计入。只统计真正编过码的任务 —— 跳过的文件不花时间，
        混进来会让倍速虚高。样本不足返回 0，界面显示 "-"。
        """
        seconds = 0.0
        duration = 0.0
        for task in tasks:
            if task.status != Status.DONE or task.elapsed <= 0:
                continue
            seconds += task.elapsed
            duration += task.duration
        if seconds <= 0 or duration <= 0:
            return 0.0
        return round(duration / seconds, 2)

    def _estimate_remaining(self, tasks: List[FileTask], elapsed: float,
                            finished: int) -> float:
        """估算剩余秒数：优先用实测速度，否则用采样速度。"""
        remaining = [t for t in tasks if t.status == Status.PENDING]
        if not remaining:
            return 0.0

        # 实测：已完成任务的平均耗时 → 推算
        if finished >= 2 and elapsed > 0:
            per_task = elapsed / finished
            # 未完成的任务里有一部分是"复制"（快），不能一概而论
            encode_remaining = sum(1 for t in remaining if t.will_encode)
            quick_remaining = len(remaining) - encode_remaining
            quick_share = per_task * 0.15
            return encode_remaining * per_task + quick_remaining * quick_share

        # 回退：按采样速度累加
        total = 0.0
        for task in remaining:
            if not (task.will_encode and task.info and task.info.video):
                total += 3.0
                continue
            speed = getattr(task, "sample_speed", 0.0)
            if speed > 0:
                total += sampler.estimate_seconds(
                    task.info.total_frames, speed, task.info.video.fps)
            else:
                total += 60.0
        return total

    def _job_snapshot(self, job: FolderJob) -> Dict:
        return {
            "path": job.path,
            "status": job.status,
            # 这个路径下**正在编码**的文件数（界面据此判断"正在处理"）。
            # 不能用 job.status：它只在 ready/done 之间跳，没有 running。
            "active": sum(1 for t in job.tasks if t.status == Status.ENCODING),
            "error": job.error,
            "files": job.total_files,
            "encode": job.encode_count,
            "skip": job.skip_count,
            "duration": job.total_duration,
            "size": job.total_size,
            "estimated": job.estimated_size,
            "processed": job.processed,
            "scan_stage": job.scan_stage,
            "scan_done": job.scan_done,
            "scan_total": job.scan_total,
            "scan_current": job.scan_current,
            "coarse_count": job.coarse_count,
            "sample_count": job.sample_count,
            "out_dir": job.out_dir,
            "has_subdirs": job.has_subdirs,
            "subdir_names": list(job.subdir_names),
            "has_output": job.has_output,
            "reused": job.reused_count,
            "temp_removed": job.temp_removed,
            "resume_hint": job.resume_hint,
        }

    # ==================================================================

    def _set_step(self, text: str) -> None:
        """
        记下"当前这一步"给心跳（比 stage 细）。

        崩溃取证时 stage 只能说"在扫描"，而 step 能说"采样第 7/15 个"。
        上一次崩溃（c0000409 堆损坏）只能定位到"刚开始扫描"，
        就是因为缺了这一层。多路径并发时以最后一个为准，够用。
        """
        try:
            logger.set_context(step=text)
        except Exception:
            pass

    def _notify(self) -> None:
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass

    def load_saved_folders(self) -> List[str]:
        """恢复上次的路径列表。"""
        return list(self.state.folders)

    def migrate_old_folders(self) -> int:
        """
        把老版本的路径列表搬进草稿区。返回搬了几条。

        老版本的路径列表是"加了就在里面"，没有草稿与队列之分。
        队列化之后全部落到草稿区 —— 用户重新选规则、重新加入，
        不会丢东西。已经在草稿或队列里的跳过，不会重复。
        """
        moved = 0
        for path in self.state.folders:
            if not os.path.isdir(path):
                continue
            # 「已在队列里」要按**任意状态**判断（含已完成）：老路径列表里
            # 的路径如果已经有任务记录，就说明迁移早就没必要了。
            # 以前这里用 has_task_for() —— 它只认「未完成」的任务，
            # 已完成的被漏过去，于是又 add_folder 建出一条只有空壳的 job。
            # 那条空 job 会把报告页的历史行（ghost）顶掉：行变成
            # 「0 文件 0 成功 0 跳过」、没有生成时间，点进去也是空的
            # （2026-12-21 用户报：删了 vsOutput 后报告全空）。
            if (self.job_store.get_draft(path)
                    or self.job_store.task_of_path(path) is not None):
                continue
            if not any(j.path == path for j in self.jobs):
                self.add_folder(path, scan=False)
            if self.job_store.add_draft(path) is not None:
                moved += 1
        if moved:
            self.job_store.save()
            # 搬完之后 state.folders 不再承担"路径列表"的职责，
            # 但留着也无害：老 GUI 还在读它
        return moved

    def reload_after_clear(self) -> None:
        """
        清掉缓存 / 进度之后，把内存里的旧数据一起丢掉。

        盘上的文件虽然删了，线程里还攥着一份 `SampleCache` / `TaskState`，
        下一次 save() 会把它们原样写回盘 —— 那样清理等于没做。这里换成
        空对象，并让所有路径回到"未扫描"，下次开始前会重新探测与采样。
        """
        self.cache = cache_mod.SampleCache(self.cache.path)
        # 假任务必须先摘掉，而且要在取 folders 快照**之前**摘 ——
        # 否则它们会被当成真实路径重新入队扫描，去扫 Z:\__VidSlim_调试样例
        # 这个根本不存在的目录（2026-12-13 发现的隐患）。
        _drop_fake_jobs(self)
        folders = list(self.jobs)
        self.state = cache_mod.TaskState(self.state.path)
        if not folders:
            return
        rule = self.rules.active()
        with self._lock:
            for job in folders:
                job.tasks = []
                job.status = "new"
                job.error = ""
                job.scan_stage = ""
                job.scan_done = 0
                job.scan_total = 0
                job.coarse_count = 0
                job.sample_count = 0
                job.processed = 0
                job.reused_count = 0
                job.temp_removed = 0
        self._reset_for_rescan(rule)
        if self.jobs:
            self.enqueue_scan(list(self.jobs))
        self._notify()


def _drop_fake_jobs(engine) -> int:
    """
    摘掉调试用的假任务，返回摘掉几个。

    为什么 engine 里要知道"假任务"这个概念：`reload_after_clear()` 会
    把 self.jobs 里的每一项重新入队扫描。假任务的路径在
    `Z:\\__VidSlim_调试样例`，那台机器上并不存在 —— 不清掉就会白跑一轮
    扫描并报"路径不存在"（2026-12-13 发现的隐患）。

    **不 import debugtools**：那个模块反过来依赖 engine，会形成环。
    这里只认路径前缀，前缀常量与 debugtools.FAKE_ROOT 保持一致，
    由 _dev/test_fake_data.py 核对两边相同。
    """
    root = "Z:\\__VidSlim_调试样例"
    before = len(engine.jobs)
    engine.jobs[:] = [j for j in engine.jobs
                      if not str(getattr(j, "path", "")).startswith(root)]
    # 队列里的假任务也一并摘掉，不然"已完成"页还留着几条僵尸行
    try:
        store = getattr(engine, "job_store", None)
        if store is not None:
            store.tasks[:] = [
                t for t in store.tasks
                if not str(getattr(t, "path", "")).startswith(root)]
    except Exception:
        pass
    return before - len(engine.jobs)


def _gb(size: int) -> str:
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.2f} GB"
    return f"{size / 1024 ** 2:.0f} MB"

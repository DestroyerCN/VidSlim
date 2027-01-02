# -*- coding: utf-8 -*-
"""
任务队列与草稿区。

两套东西分开存：

  · **草稿**（`drafts`）用户正在挑的路径，可以随便改、随便删，不参与执行。
  · **任务队列**（`tasks`）已经扫描完、确定的处理任务，顺序可调，
    规则不可改（要改就移除重加）。

为什么要分开：执行链路只认队列，界面上的"正在编辑"永远不会影响
已经在跑的东西。以前路径列表既当草稿又当执行源，改一个下拉就可能
触发全量重扫（已修正）。

一个任务 = 一条路径 + 一条规则 + 一个输出目录。因为输出目录跟着路径走，
**同一个路径在队列里最多一条**——加两次就是两个任务抢同一个 vsOutput。
"""

import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from . import config, logger

# 任务状态
PENDING = "pending"       # 已扫完，排队中
RUNNING = "running"       # 正在处理（锁定）
DONE = "done"             # 跑完
STALE = "stale"           # 文件有变化，需重新扫描

# 草稿状态
DRAFT_IDLE = "idle"           # 加进草稿，还没扫
DRAFT_SCANNING = "scanning"   # 正在扫描（行内显示"正在创建…"）
DRAFT_QUEUED = "queued"       # 已加入队列


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Draft:
    """草稿区的一条：用户挑中的路径 + 选的规则。"""

    path: str
    rule_id: str = ""              # 空 = 跟随当前选中的规则
    state: str = DRAFT_IDLE
    added: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class QueueTask:
    """任务队列的一条。创建之后规则就冻结了。"""

    id: str
    path: str
    rule_id: str = ""
    rule_name: str = ""            # 创建时的名字快照，规则被删也显示得出来
    state: str = PENDING
    created: str = ""
    # 是否参与排队。False = "等待排队"：留在列表里但不会被执行，
    # 也不计入磁盘空间预估（用户可能只是先排着、想等清出空间再选）。
    checked: bool = True
    # 扫描结果摘要（界面任务行直接显示，不用展开）
    file_count: int = 0
    skip_count: int = 0
    total_bytes: int = 0
    est_saved_bytes: int = 0
    # 实际结果（跑完之后填）
    done_count: int = 0
    saved_bytes: int = 0
    failed_count: int = 0
    # 复核用：扫描时的文件指纹 {"文件名": [大小, 修改时间]}
    fingerprint: Dict[str, List[Any]] = field(default_factory=dict)
    # 跳过原因（复核失败时为 "changed"）
    reason: str = ""
    # 「重新添加失败视频」是否已执行过（有值就显示"已重新添加"）。
    # 存的是新任务的 id，便于将来做跳转；非空即视为已处理。
    failed_retried_id: str = ""
    # 拖拽文件建的任务（2026-12-18）：只处理这几个文件，空 = 普通任务。
    # 同 path 可能并存「普通任务」和「文件任务」，靠它区分。
    only_files: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "QueueTask":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (data or {}).items() if k in known})


class JobStore:
    """
    草稿 + 任务队列。

    单独存一个 `queue.json`，不混进 `state.json`：state 里是文件的完成
    记录（几十万条），这里是用户的操作对象（几十条），放一起每次保存
    都要重写整个大文件。
    """

    def __init__(self, path: Optional[str] = None):
        self.path = path or os.path.join(config.APP_DIR, "queue.json")
        self.path = os.path.abspath(self.path)
        self._lock = threading.RLock()
        self.drafts: List[Draft] = []
        self.tasks: List[QueueTask] = []
        self.load_notes: List[str] = []
        self._migrate_legacy_location()
        self.load()

    def _migrate_legacy_location(self) -> None:
        r"""
        把打包后错位到 `_internal\` 的队列挪回程序根目录。

        早期用 `__file__/../queue.json` 定位。源码态时 `__file__` 在
        `<root>\vidslim\`，上溯一层正好是程序根（对的）；但打包后
        `__file__` 在 `<root>\_internal\vidslim\`，于是队列存在
        `<root>\_internal\queue.json`。用户看到的后果是**每次升级队列就没了**
        —— 升级会整个替换 _internal（2026-12-11 查出来的）。

        不能只算 `__file__/..`：源码态它和目标路径相同，等于没检查。
        直接看那个已知的错位位置。
        """
        candidates = [
            # 打包后的错位位置：<root>\_internal\queue.json
            os.path.join(config.APP_DIR, "_internal", "queue.json"),
            # 源码态用 __file__ 上溯（正常不会命中，留着兜底）
            os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", "queue.json"),
        ]
        if os.path.isfile(self.path):
            return          # 现在的位置有文件，以它为准
        for legacy in candidates:
            legacy = os.path.abspath(legacy)
            if legacy == self.path or not os.path.isfile(legacy):
                continue
            try:
                os.replace(legacy, self.path)
                self.load_notes.append("队列文件已从旧位置迁移：%s" % legacy)
                return
            except OSError:
                pass

    # ---- 存取 ----

    def load(self) -> None:
        self.load_notes = []
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return
        except Exception as exc:
            # 文件坏了就当空的，不能让程序起不来
            self.load_notes.append("队列文件读取失败，已重置：%s" % exc)
            return

        for d in data.get("drafts") or []:
            known = {f for f in Draft.__dataclass_fields__}
            try:
                self.drafts.append(Draft(**{k: v for k, v in d.items()
                                            if k in known}))
            except Exception:
                continue
        for t in data.get("tasks") or []:
            try:
                task = QueueTask.from_dict(t)
            except Exception:
                continue
            # 上次退出时正在跑的，恢复成"待执行"——它没跑完，
            # 重新开始时应该重新排队（复核会再查一遍文件变化）
            if task.state == RUNNING:
                task.state = PENDING
            self.tasks.append(task)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "drafts": [d.to_dict() for d in self.drafts],
            "tasks": [t.to_dict() for t in self.tasks],
            "updated": _now(),
        }

    def save(self) -> bool:
        """
        落盘。返回是否成功。

        **失败必须记日志**：这里原来只 `except OSError: return False`，
        静默吞掉之后出现过一个很难查的现象 —— 任务在内存里建好了、
        界面也显示了，但 queue.json 一直是旧的，重启就全没了
        （2026-12-11）。现在把异常类型和原因都打出来。
        """
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.to_dict(), fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
            return True
        except Exception as exc:
            # 顺手把队列内容的字段类型也记一笔：序列化失败基本只有一个原因
            # —— 某个字段塞了 json 不认识的对象，光看异常看不出是哪个
            try:
                logger.warn(
                    "queue save failed",
                    err="%s: %s" % (type(exc).__name__, exc),
                    path=self.path,
                    tasks=len(self.tasks),
                    drafts=len(self.drafts))
            except Exception:
                pass
            return False

    # ---- 草稿 ----

    def add_draft(self, path: str, rule_id: str = "") -> Optional[Draft]:
        """加进草稿。已在草稿或已在队列里则返回 None（调用方提示重复）。"""
        path = os.path.abspath(path)
        with self._lock:
            if any(d.path == path for d in self.drafts):
                return None
            if any(t.path == path for t in self.tasks):
                return None
            draft = Draft(path=path, rule_id=rule_id, added=_now())
            self.drafts.append(draft)
            return draft

    def get_draft(self, path: str) -> Optional[Draft]:
        path = os.path.abspath(path)
        with self._lock:
            return next((d for d in self.drafts if d.path == path), None)

    def set_draft_rule(self, path: str, rule_id: str) -> bool:
        draft = self.get_draft(path)
        if draft is None:
            return False
        with self._lock:
            draft.rule_id = rule_id
        return True

    def set_draft_state(self, path: str, state: str) -> None:
        draft = self.get_draft(path)
        if draft is not None:
            with self._lock:
                draft.state = state

    def remove_draft(self, path: str) -> bool:
        path = os.path.abspath(path)
        with self._lock:
            before = len(self.drafts)
            self.drafts = [d for d in self.drafts if d.path != path]
            return len(self.drafts) != before

    # ---- 队列 ----

    def has_task_for(self, path: str) -> bool:
        """该路径是否**还有未完成**的任务（排队中 / 处理中 / 需重新扫描）。

        已完成的不算 —— 用户在同一个路径里新放了视频，应该能再压一次。
        只有"还没处理完"的才阻止重复入队（否则同一条会排两次，重复压）。
        """
        path = os.path.abspath(path)
        with self._lock:
            return any(t.path == path and t.state != DONE
                       for t in self.tasks)

    def add_task(self, path: str, rule_id: str, rule_name: str,
                 only_files: Optional[List[str]] = None) -> Optional[QueueTask]:
        """建一条任务（排在队尾）。

        同一路径**还有未完成任务**时返回 None（防重复排队）；
        已有已完成任务不挡 —— 允许同路径再次入队（用户在原路径新增了视频）。

        only_files 非空 = 拖拽文件建的任务（只处理这几个文件）。
        同 path 的普通任务与文件任务可以并存（范围不同，不冲突）。
        """
        path = os.path.abspath(path)
        scope = sorted(os.path.abspath(p).lower() for p in (only_files or []))
        with self._lock:
            for t in self.tasks:
                if t.path != path or t.state == DONE:
                    continue
                # 同路径 + 同范围 才算重复；普通任务和文件任务范围不同
                other = sorted(os.path.abspath(p).lower()
                               for p in (getattr(t, "only_files", None) or []))
                if other == scope:
                    return None
            task = QueueTask(
                id="job-" + uuid.uuid4().hex[:10],
                path=path, rule_id=rule_id, rule_name=rule_name,
                created=_now(), only_files=list(only_files or []))
            self.tasks.append(task)
            return task

    def get_task(self, task_id: str) -> Optional[QueueTask]:
        with self._lock:
            return next((t for t in self.tasks if t.id == task_id), None)

    def move_task_to_end(self, task_id: str) -> bool:
        """
        把一条任务挪到队尾。

        加入队列时发现"没有可执行内容"（全是已压过 / 全压不动）就调它，
        让这条不占前排位置。只动位置，不改别的状态。
        """
        with self._lock:
            idx = next((i for i, t in enumerate(self.tasks)
                        if t.id == task_id), -1)
            if idx < 0 or idx == len(self.tasks) - 1:
                return False
            self.tasks.append(self.tasks.pop(idx))
            return True

    def place_after_last_workable(self, task_id: str) -> bool:
        """
        把一条**有活可干**的任务插到「最后一个有活任务」的后面。

        为什么不能直接 append：加入是逐条完成的，用户先加无活的 A、B
        （各自沉底），最后加有活的 C —— C 直接 append 就跑到 A、B 后面，
        变成"真正要干活的排在无事可做的后面"，而它才是该先跑的
        。

        做法：找到最后一个"有活"的位置，插在它后面；一个都没有就放到最前。
        "有活" = file_count > skip_count（和界面「可压缩」同一口径）。
        """
        with self._lock:
            idx = next((i for i, t in enumerate(self.tasks)
                        if t.id == task_id), -1)
            if idx < 0:
                return False
            task = self.tasks.pop(idx)

            def workable(t) -> bool:
                return (int(t.file_count or 0) - int(t.skip_count or 0)) > 0

            last = -1
            for i, t in enumerate(self.tasks):
                if workable(t):
                    last = i
            # 没有别的有活任务：放最前（它自己是唯一要跑的）
            at = 0 if last < 0 else last + 1
            self.tasks.insert(at, task)
            return True

    def task_of_path(self, path: str) -> Optional[QueueTask]:
        path = os.path.abspath(path)
        with self._lock:
            return next((t for t in self.tasks if t.path == path), None)

    def remove_task(self, task_id: str) -> bool:
        """
        移除一条任务。**正在跑的那条不许移**——半路抽掉会让引擎找不到
        它的路径，界面和实际执行就脱节了。
        """
        with self._lock:
            task = next((t for t in self.tasks if t.id == task_id), None)
            if task is None or task.state == RUNNING:
                return False
            self.tasks = [t for t in self.tasks if t.id != task_id]
            return True

    def done_tasks(self) -> List[QueueTask]:
        """所有已完成的任务。批量清理用。"""
        with self._lock:
            return [t for t in self.tasks if t.state == DONE]

    def remove_done(self) -> List[QueueTask]:
        """
        删掉所有已完成的任务，返回被删的那些（调用方要拿它们的路径
        去摘引擎里的 job、决定要不要连报告一起清）。

        只动 state == DONE 的：正在跑的、待执行的一条都不碰。
        """
        with self._lock:
            gone = [t for t in self.tasks if t.state == DONE]
            if gone:
                self.tasks = [t for t in self.tasks if t.state != DONE]
            return gone

    def remove_unchecked(self) -> List[QueueTask]:
        """
        删掉所有**未勾选**（checked=False）的待执行任务，返回被删的那些。

        界面上「未勾选」= 不参与排队、不会被执行的那样（等待排队）。
        只动待执行的（PENDING）未勾选条目：正在跑的（RUNNING）哪怕被
        取消勾选也不删（引擎正拿着它），已完成的（DONE）不算"待执行"、
        由「清理已完成」处理。理由同 remove_done：调用方要拿路径去摘 job。
        """
        with self._lock:
            gone = [t for t in self.tasks
                    if t.state == PENDING and not getattr(t, "checked", True)]
            if gone:
                ids = {t.id for t in gone}
                self.tasks = [t for t in self.tasks if t.id not in ids]
            return gone

    def move_task(self, task_id: str, delta: int) -> bool:
        """
        调整顺序。delta = -1 上移，+1 下移。

        已锁定的任务不参与移动：它正在跑，位置没有意义，
        而且挪动它会让"队列顺序 = 执行顺序"这个前提失效。
        """
        with self._lock:
            idx = next((i for i, t in enumerate(self.tasks)
                        if t.id == task_id), -1)
            if idx < 0:
                return False
            task = self.tasks[idx]
            if task.state == RUNNING:
                return False
            target = idx + delta
            if target < 0 or target >= len(self.tasks):
                return False
            # 不许越过正在跑的那条
            if self.tasks[target].state == RUNNING:
                return False
            self.tasks[idx], self.tasks[target] = self.tasks[target], self.tasks[idx]
            return True

    def next_pending_task(self) -> Optional[QueueTask]:
        """队首那条待执行的任务。没勾选的（等待排队）不算。"""
        with self._lock:
            return next((t for t in self.tasks
                         if t.state == PENDING and getattr(t, "checked", True)),
                        None)

    def running_task(self) -> Optional[QueueTask]:
        with self._lock:
            return next((t for t in self.tasks if t.state == RUNNING), None)

    def pending_tasks(self, checked_only: bool = False) -> List[QueueTask]:
        with self._lock:
            return [t for t in self.tasks if t.state == PENDING
                    and (not checked_only or getattr(t, "checked", True))]

    def done_tasks(self) -> List[QueueTask]:
        with self._lock:
            return [t for t in self.tasks if t.state == DONE]

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return {
                "pending": sum(1 for t in self.tasks if t.state == PENDING),
                "running": sum(1 for t in self.tasks if t.state == RUNNING),
                "done": sum(1 for t in self.tasks if t.state == DONE),
                "stale": sum(1 for t in self.tasks if t.state == STALE),
            }

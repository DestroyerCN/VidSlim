# -*- coding: utf-8 -*-
"""
持久化：采样缓存 + 任务状态。

**采样缓存**按「路径指纹」索引。指纹 = 该路径下所有视频文件的
「文件名 + 大小 + 修改时间」算出的哈希，比对只需要读文件属性（毫秒级），
不用重新采样。

覆盖的几种情况：
  移除路径       → 只从队列移除，缓存**保留**，加回来免重采
  添加新路径     → 只采新的，与老数据做加减
  文件数量变了   → 指纹变了，自动重采这一个路径
  手动「刷新」   → 强制重采某个路径（清掉它的缓存）

缓存随时可以删——删掉 cache.json 就会全部重新采样，没有任何副作用。
"""

import hashlib
import json
import os
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import config, logger, probe

CACHE_VERSION = 1
STATE_VERSION = 1


# --------------------------------------------------------------------------
# 路径指纹
# --------------------------------------------------------------------------

def folder_fingerprint(file_paths: List[str]) -> str:
    """
    算出路径指纹。

    只看文件名、大小、修改时间 —— 都是文件属性，不读内容，
    所以几百个文件也是毫秒级。
    """
    parts: List[str] = []
    for path in sorted(file_paths, key=lambda p: os.path.basename(p).lower()):
        name = os.path.basename(path)
        try:
            st = os.stat(path)
            parts.append(f"{name}\t{st.st_size}\t{int(st.st_mtime)}")
        except OSError:
            parts.append(f"{name}\t?\t?")
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return digest[:16]


# --------------------------------------------------------------------------
# 原子写入
# --------------------------------------------------------------------------

def _write_json_atomic(path: str, data: Any) -> None:
    """先写临时文件再替换，避免中途崩溃留下半个坏文件。"""
    folder = os.path.dirname(path) or "."
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".vidslim_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    except OSError:
        pass  # 写不进去也不该让工具崩掉


def _read_json(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None


def _quarantine_broken(path: str) -> str:
    """
    读不了的存档先改名留一份，返回新路径（失败返回空串）。

    **为什么必须有这一步**：`_read_json` 读失败返回 None，`_load()` 就
    当"没有历史"，内存变成空对象；之后任意一次 save() 会把空数据写回去 ——
    **一次读取失败就永久丢掉全部记录**（2026-12-13 真丢过一次：
    101 条完成记录 + 全部批次数据）。

    改名而不是删除：用户至少有东西可以捞。

    后缀是 `.broken-时间戳`（2026-12-13 更正注释：原来这里写的是
    `.bak-`，和代码不一致，会误导排查的人 —— 目录里那些 `.bak-`
    是更早版本手工备份留下的，两回事）。
    """
    if not os.path.isfile(path):
        return ""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = "%s.broken-%s" % (path, stamp)
    try:
        os.replace(path, dest)
    except OSError:
        # 改名失败（文件被别的进程占着、目录只读等）。
        # 返回空串让调用方知道"没留成档"，此时**不能**再当作
        # "没有历史"继续往下走 —— 文件还在原位，下一次 save() 会
        # 直接覆盖它，正是这个函数要避免的事（code review M-5）。
        return ""
    _prune_broken(path)
    return dest


def _prune_broken(path: str, keep: int = 3) -> None:
    """
    只保留最近 keep 份 `.broken-*`，更早的删掉。

    不加这一步的话，频繁崩溃的用户会线性堆积隔离文件 ——
    仓库根目录那个 11-27 的 148KB 文件就是这么留下来的
    （2026-12-13 code review 的 M-4）。删的是我们自己生成的
    隔离副本，不是用户数据；最近 3 份足够事后捞。
    """
    try:
        folder = os.path.dirname(path) or "."
        base = os.path.basename(path)
        prefix = base + ".broken-"
        found = [f for f in os.listdir(folder) if f.startswith(prefix)]
        if len(found) <= keep:
            return
        # 名字里带时间戳，字典序即时间序
        found.sort()
        for old in found[:-keep]:
            try:
                os.remove(os.path.join(folder, old))
                logger.warn("清掉旧的隔离存档 %s" % old)
            except OSError:
                pass
    except OSError:
        pass


# --------------------------------------------------------------------------
# 采样缓存
# --------------------------------------------------------------------------

@dataclass
class CachedEntry:
    """一个文件的缓存记录。"""

    name: str
    size: int
    mtime: float
    media: Dict[str, Any] = field(default_factory=dict)   # 探测结果
    sample: Dict[str, Any] = field(default_factory=dict)  # 采样结果

    def media_info(self, path: str):
        """还原成 MediaInfo（探测结果的缓存复用）。"""
        return probe.media_from_dict(path, self.media)


class SampleCache:
    """采样结果缓存（cache.json）。"""

    def __init__(self, path: Optional[str] = None):
        self.path = path or config.CACHE_FILE
        self._folders: Dict[str, Dict[str, Any]] = {}
        self._dirty = False
        # 多路径并行扫描会同时读写缓存：save() 序列化 _folders 时另一个线程
        # 往里加键，会抛 "dictionary changed size during iteration"。
        # 所以所有访问 _folders 的方法都得过这把锁。
        self._lock = threading.RLock()
        self._load()

    # ---- 读写 ----

    def _load(self) -> None:
        data = _read_json(self.path)
        if not data or data.get("version") != CACHE_VERSION:
            # 读不出来先留档（采样缓存丢了能重采，但没必要白丢）
            if os.path.isfile(self.path):
                kept = _quarantine_broken(self.path)
                if kept:
                    logger.warn("cache.json 读取失败，已保留为 %s" % kept)
            return
        folders = data.get("folders")
        if isinstance(folders, dict):
            self._folders = folders

    def save(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            _write_json_atomic(self.path, {
                "version": CACHE_VERSION,
                "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
                "folders": self._folders,
            })
            self._dirty = False

    # ---- 查询 ----

    def reset(self) -> None:
        """清空全部缓存（内存 + 盘）。界面「清理数据」用。"""
        with self._lock:
            self._folders = {}
            self._dirty = True
            self.save()

    def lookup(self, folder: str, file_paths: List[str],
               sig: str = "") -> Dict[str, CachedEntry]:
        """
        查缓存，返回**可复用**的条目（可能不完整）。

        逐文件核对「大小 + 修改时间」—— 变了的那几个文件自然不在结果里，
        调用方据此只重采缺的那部分。这样新增一个文件不会让整个路径重新采样。

        sig = 当前规则的参数指纹。采样结果是用某套参数测出来的，换了
        编码器/CQ/分辨率之后就不能再用（等于拿旧尺子量新裁缝活）。
        指纹不符时**只丢 sample，保留 media** —— 探测结果与规则无关，
        重扫时这几百个文件也不必重新 ffprobe。
        """
        with self._lock:
            record = self._folders.get(folder)
            if not record:
                return {}
            raw_entries = record.get("entries") or {}

        result: Dict[str, CachedEntry] = {}

        for path in file_paths:
            name = os.path.basename(path)
            entry = raw_entries.get(name)
            if not isinstance(entry, dict):
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            if (entry.get("size") != st.st_size
                    or int(entry.get("mtime", -1)) != int(st.st_mtime)):
                continue
            sample = entry.get("sample") or {}
            if sig and sample and sample.get("sig") not in (None, sig):
                sample = {}          # 旧参数测的，作废
            result[name] = CachedEntry(
                name=name,
                size=st.st_size,
                mtime=st.st_mtime,
                media=entry.get("media") or {},
                sample=sample,
            )
        return result

    def invalidate_samples(self, folder: Optional[str] = None) -> None:
        """
        清掉采样结果，保留探测结果。

        切换规则时用：采样值是旧参数算的，探测值（分辨率/时长/码率）与
        规则无关，留着能省掉几百次 ffprobe。
        """
        with self._lock:
            records = ([self._folders[folder]] if folder in self._folders
                       else list(self._folders.values()))
            for record in records:
                for entry in (record.get("entries") or {}).values():
                    if isinstance(entry, dict) and entry.get("sample"):
                        entry["sample"] = {}
            self._dirty = True

    def fingerprint_matches(self, folder: str, file_paths: List[str]) -> bool:
        """整个路径是否与上次完全一致（启动时做静默校验用）。"""
        record = self._folders.get(folder)
        if not record:
            return False
        return record.get("fingerprint") == folder_fingerprint(file_paths)

    def summary(self, folder: str) -> str:
        record = self._folders.get(folder)
        if not record:
            return "无缓存"
        return f"缓存于 {record.get('updated', '?')}（{len(record.get('entries') or {})} 个文件）"

    # ---- 写入 ----

    def store(
        self,
        folder: str,
        file_paths: List[str],
        entries: Dict[str, CachedEntry],
    ) -> None:
        """写入（合并）缓存。已不在目录里的文件的旧记录会被清掉。"""
        with self._lock:
            record = self._folders.setdefault(folder, {})
            payload: Dict[str, Any] = record.get("entries") or {}

            for name, entry in entries.items():
                payload[name] = {
                    "size": entry.size,
                    "mtime": entry.mtime,
                    "media": entry.media,
                    "sample": entry.sample,
                }

            # 清掉已经从目录里消失的文件，避免缓存无限膨胀
            alive = {os.path.basename(p) for p in file_paths}
            for name in list(payload):
                if name not in alive:
                    del payload[name]

            record["entries"] = payload
            record["fingerprint"] = folder_fingerprint(file_paths)
            record["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
            self._dirty = True

    def mark_incompressible(self, folder: str, name: str) -> None:
        """
        记下"这个文件压不动"，下次直接跳过，连编码都省掉。

        只有真跑过一遍编码才知道压不压得动 —— 采样预估会偏（实测偏过
        55%），而这批文件往往要十几分钟才压完，所以把结论存下来很值。
        代价是以后想再试一次得手动清缓存（删 cache.json 或点「重新采样」）。
        """
        with self._lock:
            record = self._folders.get(folder)
            if not record:
                return
            entry = (record.get("entries") or {}).get(name)
            if not isinstance(entry, dict):
                return
            sample = entry.setdefault("sample", {})
            if sample.get("incompressible"):
                return
            sample["incompressible"] = True
            self._dirty = True

    def invalidate(self, folder: str) -> None:
        """清掉某个路径的缓存（手动「刷新」用）。"""
        with self._lock:
            if folder in self._folders:
                del self._folders[folder]
                self._dirty = True

    def drop_missing_folders(self, alive: List[str]) -> None:
        """删掉已经不存在于路径列表里的缓存？不 —— 缓存要保留，
        以便路径被移除后又加回来时免重采。这里只做记录大小控制。"""
        return


# --------------------------------------------------------------------------
# 任务状态（断点续跑 + 上次的路径列表）
# --------------------------------------------------------------------------

class TaskState:
    """
    运行状态（state.json）。

    记录：
      - 上次的路径列表（下次打开直接恢复）
      - 每个已完成文件的结果（断点续跑不重复劳动；
        也用来判断输出目录里的同名文件是"成品"还是"上次中断的残骸"）
    """

    def __init__(self, path: Optional[str] = None):
        self.path = path or config.STATE_FILE
        self.folders: List[str] = []
        self.completed: Dict[str, Dict[str, Any]] = {}
        self.window_pos: Optional[List[int]] = None
        # 上次退出时是不是暂停状态。暂停是用户明确的选择，不该因为关了
        # 软件就变成"继续跑" —— 重启后按它恢复。
        self.paused: bool = False
        # 批次级报告数据：{batch_id: {path, when, elapsed, files, hw}}。
        # batch_id = "路径|起跑时刻"，同一条路径跑两次是不同的批次，
        # 报告列表各占一行（用户 2026-12-13 定的：用时间区分）。
        # 硬件指标（峰值/谷值/平均）只有这一层能存 —— 它们是整批统计的，
        # 拆给单个文件没有意义。
        self.batches: Dict[str, Dict[str, Any]] = {}
        self._dirty = False
        # 只读保护：原文件读不出/版本不符、且改名隔离也失败时置位。
        # 这种状态下 save() 一律跳过，避免用空内存覆盖掉可能还完整的
        # 原文件（code review M-5）。
        self._readonly = False
        # 同 SampleCache：save() 序列化 completed 时，扫描线程可能正在
        # 读、处理线程正在 mark_done，需要加锁避免迭代中被改。
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        data = _read_json(self.path)
        if not data:
            # 文件存在但读不出来（损坏 / 写到一半被杀 / 编码坏了）：
            # 先改名留档，再当空状态继续。绝不能默默覆盖 ——
            # 见 _quarantine_broken 的说明。
            if os.path.isfile(self.path):
                kept = _quarantine_broken(self.path)
                if kept:
                    logger.warn("state.json 读取失败，已保留为 %s" % kept)
                else:
                    # 改名失败 = 原文件还在原位。此时若继续按"没有历史"
                    # 往下走，下一次 save() 会直接覆盖它 —— 正是要避免的
                    # 事（code review M-5）。宁可这次会话不写盘。
                    self._readonly = True
                    logger.warn("state.json 隔离失败，本次会话改为只读，"
                                "不覆盖原文件：%s" % self.path)
            return
        if data.get("version") != STATE_VERSION:
            # 版本对不上（升级后第一次启动，或文件被旧版本写过）。
            # 以前这里直接 return，内存保持空 —— 接着第一次 save()
            # 就用空状态覆盖了旧的完整记录（完成记录、批次数据全丢）。
            # 和 SampleCache 对齐：先留档再说（code review M-3）。
            kept = _quarantine_broken(self.path)
            if kept:
                logger.warn("state.json 版本不是 %s，已保留为 %s"
                            % (STATE_VERSION, kept))
            else:
                self._readonly = True
                logger.warn("state.json 版本不符且隔离失败，本次会话只读："
                            "%s" % self.path)
            return
        folders = data.get("folders")
        if isinstance(folders, list):
            self.folders = [str(f) for f in folders]
        completed = data.get("completed")
        if isinstance(completed, dict):
            self.completed = completed
        win = data.get("window_pos")
        if (isinstance(win, list) and len(win) == 2
                and all(isinstance(v, int) for v in win)):
            self.window_pos = [int(win[0]), int(win[1])]
        self.paused = bool(data.get("paused"))
        batches = data.get("batches")
        if isinstance(batches, dict):
            self.batches = batches

    def save(self) -> None:
        # 没变化就不写盘：减少无谓 IO，也避免多个实例互相覆盖
        with self._lock:
            if not self._dirty:
                return
            if self._readonly:
                # 原文件没能隔离出去，还在原位。这时候写盘就是用空状态
                # 覆盖它 —— 宁可这次会话的改动不落盘（code review M-5）。
                return
            _write_json_atomic(self.path, {
                "version": STATE_VERSION,
                "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
                "folders": self.folders,
                "completed": self.completed,
                "window_pos": self.window_pos,
                "paused": self.paused,
                "batches": self.batches,
            })
            self._dirty = False

    # ---- 窗口位置 ----

    def set_window_pos(self, x: int, y: int) -> None:
        """记住窗口关闭时的屏幕位置。"""
        if self.window_pos != [x, y]:
            self.window_pos = [x, y]
            self._dirty = True

    def get_window_pos(self) -> Optional[List[int]]:
        return self.window_pos

    def set_paused(self, paused: bool) -> None:
        """记住暂停状态（重启后据此恢复）。"""
        if self.paused != bool(paused):
            self.paused = bool(paused)
            self._dirty = True

    def clear(self) -> None:
        """
        清空全部进度记录（内存 + 盘）。

        ⚠️ 清完之后已压好的成品不再被识别，下次会重压一遍 —— 这是用户
        在界面上勾选「处理进度」并二次确认后才会走到这里。
        窗口位置与暂停状态一并复位，否则留着一个"已暂停"没有意义。
        """
        with self._lock:
            self.folders = []
            self.completed = {}
            self.window_pos = None
            self.paused = False
            self._dirty = True
            self.save()

    # ---- 路径列表 ----

    def set_folders(self, folders: List[str]) -> None:
        if folders != self.folders:
            self.folders = list(folders)
            self._dirty = True

    # ---- 完成记录 ----

    def is_done(self, src_path: str) -> bool:
        """
        该源文件是否已经处理完成（成功或跳过都算完成，**失败不算**）。

        关键一：失败不能算完成。失败时输出目录里放的是**原文件副本**
        （没压缩），当成完成的话这个文件就永远不会被重压 —— 用户拿到的
        一直是没压过的版本，而且界面上还显示"已完成"，看不出问题。

        关键二：还要确认**产物文件仍然存在**。用户常把输出目录里的成品
        搬走、再替换回源目录，这时记录还在但产物没了 —— 必须重做，
        否则输出目录会缺文件。
        """
        record = self.completed.get(src_path)
        if not record:
            return False
        # action 缺失时按"完成"处理（老版本 state.json 没有这个字段）
        if (record.get("action") or "encoded") == "failed":
            return False
        out_path = record.get("out")
        if out_path and not os.path.isfile(out_path):
            return False
        return True

    def get(self, src_path: str) -> Optional[Dict[str, Any]]:
        return self.completed.get(src_path)

    def mark_done(self, src_path: str, action: str, out_path: str = "",
                  src_size: int = 0, out_size: int = 0, note: str = "",
                  rule_sig: str = "", elapsed: float = 0.0) -> None:
        """
        action: encoded / skipped / failed

        rule_sig 是压这个文件时用的规则指纹（见 Rule.signature）。
        **必须记下来**：下次换一套参数（比如降质量）跑同一路径时，
        旧成品是用别的参数压的，不能直接当成"已完成"复用 ——
        否则成品体积会被当成预估，跳过判断就会永远说"够瘦了"。

        elapsed 是这个文件实际耗时（秒）。跳过的文件不花时间，记 0。
        报告表的「耗时」列靠它 —— 以前没存，那一列永远是"—"，
        而耗时恰恰是看报告最想知道的东西之一（用户 2026-12-13 指出）。
        """
        with self._lock:
            self.completed[src_path] = {
                "action": action,
                "out": out_path,
                "src_size": src_size,
                "out_size": out_size,
                "note": note,
                "rule_sig": rule_sig,
                "elapsed": round(float(elapsed or 0.0), 1),
                "when": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            self._dirty = True

    # ---- 批次级报告数据 ----

    # 上限：超过就滚掉最旧的。state.json 现在 33KB/101 条，
    # 不设限的话长期使用会一直涨（用户 2026-12-13 定的 200）。
    MAX_BATCHES = 200

    @staticmethod
    def batch_id(path: str, started_at: str) -> str:
        """
        批次标识 = 路径 + 起跑时刻。

        同一条路径跑两次是两个不同的批次（时间必然不同），报告列表各占一行 ——
        这是用户要的："重复压缩时间肯定不一样，所以可以区分"。
        """
        return "%s|%s" % (os.path.abspath(path), started_at)

    def mark_batch(self, path: str, started_at: str, elapsed: float,
                   files: int, hw: Dict[str, Any],
                   ok: int = 0, skip: int = 0, err: int = 0,
                   rule: Optional[Dict[str, Any]] = None) -> str:
        """
        记一批的汇总（含硬件指标），返回 batch_id。

        hw 形如 {"enc": {"min","max","avg","n"}, "io": ..., "speed": ...}，
        取不到的项可以是 None —— 报告里显示"—"，别编数字。

        rule 是这一批用的规则快照（2026-12-24 起），形如
        {"encoder": "av1", "quality": "high", "cq": 34, "short_side": 1080,
         "fps_cap": 30, "audio_bitrate": "192k", "audio_channels": "stereo",
         "subtitle": "mov_text"}。老批次没有这个字段（None）。
        报告页按它显示「本次使用的规则」—— 规则是任务级的，写一次就够。
        """
        bid = self.batch_id(path, started_at)
        rec = {
            "path": os.path.abspath(path),
            "when": started_at,
            "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed": round(float(elapsed or 0.0), 1),
            "files": int(files or 0),
            "ok": int(ok or 0),
            "skip": int(skip or 0),
            "err": int(err or 0),
            "hw": hw or {},
        }
        if rule:
            rec["rule"] = rule
        with self._lock:
            self.batches[bid] = rec
            self._trim_batches()
            self._dirty = True
        return bid

    def _trim_batches(self) -> None:
        """超过上限时按时间滚掉最旧的。调用方已持有锁。"""
        if len(self.batches) <= self.MAX_BATCHES:
            return
        ordered = sorted(self.batches.items(),
                         key=lambda kv: (kv[1].get("when") or ""))
        for bid, _ in ordered[:len(self.batches) - self.MAX_BATCHES]:
            del self.batches[bid]

    def batch_list(self) -> List[Dict[str, Any]]:
        """所有批次，最近的排前面。给报告列表用。"""
        with self._lock:
            items = [dict(v, id=k) for k, v in self.batches.items()]
        items.sort(key=lambda r: (r.get("when") or ""), reverse=True)
        return items

    def forget_paths(self, paths: List[str]) -> Dict[str, int]:
        """
        批量清掉若干路径的完成记录和批次记录。

        供「清理已完成」用：用户勾了"同时清理处理报告"时调。
        返回删掉的条数，界面要报"清理了多少"。

        比对用 lower()：Windows 路径大小写不敏感，只在 case 上不同也算同一条。
        """
        bases = []
        for p in paths:
            if not p:
                continue
            bases.append(os.path.abspath(p).rstrip("\\/").lower())

        def under_file(path: str) -> bool:
            """文件记录：必须真的在这个目录**里面**（加分隔符，防止
            G:\\x\\one 误匹配 G:\\x\\one2）。"""
            low = os.path.abspath(path).lower()
            return any(low.startswith(b + os.sep) or low.startswith(b + "/")
                       for b in bases)

        def is_self(path: str) -> bool:
            """批次记录：存的就是目录本身，要**相等**而不是在里面。"""
            return os.path.abspath(path).lower() in bases

        removed_files = removed_batches = 0
        with self._lock:
            for src in [k for k in self.completed if under_file(k)]:
                del self.completed[src]
                removed_files += 1
            for bid in [k for k, v in self.batches.items()
                        if is_self(v.get("path") or "")]:
                del self.batches[bid]
                removed_batches += 1
            if removed_files or removed_batches:
                self._dirty = True
        return {"files": removed_files, "batches": removed_batches}

    def forget(self, src_path: str) -> None:
        with self._lock:
            if src_path in self.completed:
                del self.completed[src_path]
                self._dirty = True

    def forget_folder(self, folder: str) -> None:
        """清掉某个路径下所有文件的完成记录（配合「刷新」）。"""
        with self._lock:
            prefix = os.path.abspath(folder).lower()
            doomed = [k for k in self.completed
                      if os.path.abspath(k).lower().startswith(prefix)]
            for key in doomed:
                del self.completed[key]
            if doomed:
                self._dirty = True

    def stats(self, folder: Optional[str] = None) -> Dict[str, int]:
        counts = {"encoded": 0, "skipped": 0, "failed": 0}
        prefix = os.path.abspath(folder).lower() if folder else None
        for src, record in self.completed.items():
            if prefix and not os.path.abspath(src).lower().startswith(prefix):
                continue
            action = record.get("action")
            if action in counts:
                counts[action] += 1
        return counts

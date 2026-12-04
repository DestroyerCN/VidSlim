# -*- coding: utf-8 -*-
"""
可清理数据的分类、计数与清理。

界面只关心三件事：有哪些类型、每类现在有多少条、清掉勾选的那些。
所有路径都从 logger / config 取，这里不写死任何目录名。

⚠️ 清理**不是删除数据目录**：`logs\\` 本身要留着（程序运行时还在往里写），
只删里面归类的文件。日志文件被本进程占着句柄时（session.log / stderr.log）
删不掉 —— 那种情况按"清空内容"处理，条数照样归零，程序照常写。
"""

import os
import shutil
from typing import Dict, List, Tuple

from . import cache as cache_mod
from . import config, logger

# (键, 日志目录下的子目录名或 None, 文件名前缀, 后缀)
_KINDS = ("runtime", "crash", "failure", "cache", "state")


def _log_files() -> List[str]:
    try:
        return [os.path.join(logger.LOG_DIR, n)
                for n in os.listdir(logger.LOG_DIR)]
    except OSError:
        return []


def _count_in_dir(path: str) -> int:
    try:
        return sum(1 for n in os.listdir(path)
                   if os.path.isfile(os.path.join(path, n)))
    except OSError:
        return 0


def _items(kind: str) -> List[str]:
    """某一类现在包含哪些文件（不存在返回空列表）。"""
    logs = _log_files()
    if kind == "runtime":
        return [p for p in logs
                if os.path.basename(p) in (os.path.basename(logger.SESSION_LOG),
                                           os.path.basename(logger.STDERR_LOG))]
    if kind == "crash":
        return [p for p in logs
                if os.path.basename(p).startswith("crash_")
                and p.endswith(".log")]
    if kind == "failure":
        # 新旧两个目录都算（改名前的「失败详情」里可能还有文件）
        got = []
        for folder in (logger.FAILURE_DIR,
                       getattr(logger, "FAILURE_DIR_LEGACY", None)):
            if not folder:
                continue
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            got.extend(os.path.join(folder, n) for n in names
                       if os.path.isfile(os.path.join(folder, n)))
        return got
    if kind == "cache":
        return [config.CACHE_FILE] if os.path.isfile(config.CACHE_FILE) else []
    if kind == "state":
        return [config.STATE_FILE] if os.path.isfile(config.STATE_FILE) else []
    return []


def counts() -> Dict[str, int]:
    """每一类现在的条数（界面上显示在类型名后面）。"""
    return {kind: len(_items(kind)) for kind in _KINDS}


def kinds() -> Tuple[str, ...]:
    return _KINDS


def _remove_file(path: str) -> bool:
    """
    删一个文件。删不掉（被本进程占着）就清空内容 —— 对日志来说效果一样：
    条数归零，程序继续往后写。返回是否"确实清掉了"。
    """
    try:
        os.remove(path)
        return True
    except PermissionError:
        try:
            with open(path, "w", encoding="utf-8"):
                pass
            return True
        except OSError:
            return False
    except OSError:
        return False


def clear(selected) -> Dict[str, int]:
    """
    清掉勾选的类型，返回每类实际清掉的条数。

    缓存与进度必须走各自的存储对象，不能直接删文件：内存里还留着一份，
    它们下次 save() 会把文件又写回来。这里调 `reset()` / `clear()`，
    再把盘上的残留删掉。
    """
    done: Dict[str, int] = {}
    for kind in selected:
        if kind not in _KINDS:
            continue
        n = 0
        if kind == "cache":
            try:
                cache_mod.SampleCache(config.CACHE_FILE).reset()
                n = 1
            except Exception:
                n = 0
            for path in _items("cache"):
                _remove_file(path)
        elif kind == "state":
            try:
                cache_mod.TaskState(config.STATE_FILE).clear()
                n = 1
            except Exception:
                n = 0
            for path in _items("state"):
                _remove_file(path)
        else:
            for path in _items(kind):
                if _remove_file(path):
                    n += 1
        done[kind] = n
    return done


def size_of(kind: str) -> int:
    """某一类占多少字节（界面提示"可释放多少空间"用）。"""
    total = 0
    for path in _items(kind):
        try:
            total += os.path.getsize(path)
        except OSError:
            pass
    return total


def total_size() -> int:
    return sum(size_of(k) for k in _KINDS)

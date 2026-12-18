# -*- coding: utf-8 -*-
"""
选中文件夹后，帮用户把"下面哪些目录有视频"摊开来勾选。

**为什么要有这个**：本工具只处理**一层**（不进子目录），这是刻意设计 ——
输出目录要跟源目录同级，层层嵌套容易搞乱。但用户拿到一个大的片库时，
父目录本身往往没有视频，全在下一层，于是得一个一个加进来，很烦。

这里做的事：给出一个父目录，把所有**含视频的子孙目录**列出来，
带上视频数与总大小，让用户勾选。选完每个被勾的目录各占一条路径 ——
和用户手动一个一个加进去完全等价，不改变"只处理一层"的设定。

**几条规则**：
  · 递归到底。用户的片库可能有三四层（剧集/季/集），只看一层没意义。
  · 跳过产出目录 vsOutput，否则第一次跑完再看就多出一堆。
  · **只列有视频的目录**。纯文件夹、纯图片的不出现。
  · 父目录自己有视频时，它作为第一项出现（标记 current）。
  · 设了目录数上限，超了就停并告知 —— 几万个目录列出来既没用又卡。
"""

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from . import config, logger

# 最多列这么多目录。再多用户也不会去勾，纯属拖慢界面。
MAX_DIRS = 2000

# 递归时最多走这么多层。防御符号链接成环或异常深的目录树。
MAX_DEPTH = 12


def _is_output_dir(name: str) -> bool:
    return name == config.OUTPUT_DIR_NAME


def _collect_dirs(root: str) -> List[str]:
    """
    走一遍整棵树，返回所有目录（含 root 自己）。

    用栈而不是递归：目录很深时递归会爆 Python 的调用栈。
    同时跳过 vsOutput，不跟符号链接（避免环）。
    """
    found: List[str] = []
    stack = [(root, 0)]
    while stack and len(found) < MAX_DIRS:
        cur, depth = stack.pop()
        found.append(cur)
        if depth >= MAX_DEPTH:
            continue
        try:
            with os.scandir(cur) as it:
                subs = []
                for entry in it:
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    if _is_output_dir(entry.name):
                        continue
                    subs.append((entry.path, depth + 1))
                # 倒序压栈，出栈时才是正序，结果按名字排好看着舒服
                subs.sort(key=lambda x: x[0].lower(), reverse=True)
                stack.extend(subs)
        except OSError:
            continue
    return found


def _count_one(folder: str):
    """数一个目录里当前层的视频（不走 ffprobe）。"""
    from . import probe
    try:
        return probe.quick_count(folder)
    except Exception:
        return 0, 0


def list_video_dirs(root: str) -> Dict[str, Any]:
    """
    列出 root 及其子孙里**含有视频**的目录，带视频数与总大小。

    返回：
      {"ok": True, "root": ..., "dirs": [{path, name, rel, count, size, current}]}
      dirs 按路径排序，父目录自己有视频时排在第一位（current=True）。
    """
    root = os.path.abspath((root or "").strip())
    if not os.path.isdir(root):
        return {"ok": False, "message": "路径不存在", "dirs": []}

    all_dirs = _collect_dirs(root)

    # 并发出数：几百个目录串行 scandir 也要一两秒，并行快得多。
    # 这个只统计文件名和大小，不碰 ffprobe，所以并发开大点没事。
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            counts = list(pool.map(_count_one, all_dirs))
    except Exception:
        logger.warn("list_video_dirs 并发失败，退回串行")
        counts = [_count_one(d) for d in all_dirs]

    items: List[Dict[str, Any]] = []
    for path, (cnt, size) in zip(all_dirs, counts):
        if cnt <= 0:
            continue
        items.append({
            "path": path,
            "name": os.path.basename(path) or path,
            "rel": os.path.relpath(path, root),
            "count": cnt,
            "size": size,
            "current": os.path.normcase(path) == os.path.normcase(root),
        })

    # 父目录在最前，其余按相对路径字母序 —— 和资源管理器里的顺序一致
    items.sort(key=lambda x: (not x["current"], x["rel"].lower()))

    total_files = sum(i["count"] for i in items)
    total_size = sum(i["size"] for i in items)

    return {
        "ok": True,
        "root": root,
        "dirs": items,
        "total_files": total_files,
        "total_size": total_size,
        "truncated": len(all_dirs) >= MAX_DIRS,
    }


def has_subdir_videos(root: str) -> bool:
    """
    快速判断某个路径是否"值得弹窗"。

    判据（用户定的）：下面有**子目录里存在视频**（不含 vsOutput）。
    父目录自己有没有视频不影响 —— 它有视频也照样弹，
    因为父目录本身会作为一项出现在列表里。

    只找到第一个含视频的子目录就返回，不扫全树。
    用 os.walk 一次遍历同时判"是不是目录"和"里面有没有视频"，
    不逐个目录调 quick_count —— 那样每个目录要被 scandir 两遍。
    """
    root = os.path.abspath((root or "").strip())
    if not os.path.isdir(root):
        return False

    from .probe import is_video_file

    base_depth = root.rstrip("\\/").count(os.sep)
    try:
        for cur, dirnames, filenames in os.walk(root):
            # 剪掉产出目录，它不需要再往下走
            dirnames[:] = [d for d in dirnames if not _is_output_dir(d)]
            if cur != root and any(is_video_file(f) for f in filenames):
                return True
            if cur.rstrip("\\/").count(os.sep) - base_depth >= MAX_DEPTH:
                dirnames[:] = []
    except OSError:
        return False
    return False


def has_any_video(root: str) -> bool:
    """
    整棵树（含 root 自己）里有没有任何视频文件。

    用于拖入文件夹时判断"这个目录还有没有可压的东西"：
      · 空文件夹，或只有图片/文档之类的 → False
      · 根层有视频，或任一子孙目录有视频   → True

    与 has_subdir_videos 的区别：后者只看**子目录**（用于决定弹不弹窗），
    这里包含根层 —— 目的是"整个路径有没有可压的视频"。
    同样跳过 vsOutput，同样限层数（防御异常深的目录树）。
    """
    root = os.path.abspath((root or "").strip())
    if not os.path.isdir(root):
        return False

    from .probe import is_video_file

    base_depth = root.rstrip("\\/").count(os.sep)
    try:
        for cur, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not _is_output_dir(d)]
            if any(is_video_file(f) for f in filenames):
                return True
            if cur.rstrip("\\/").count(os.sep) - base_depth >= MAX_DEPTH:
                dirnames[:] = []
    except OSError:
        return False
    return False

# -*- coding: utf-8 -*-
"""
调试工具：造一批假任务，用来验前端。

**它不碰磁盘上任何真实数据** —— 假任务只活在引擎内存里（`engine.jobs`），
进程退出就没了，也不会写进 `state.json` / `cache.json`。这样验前端不会
把用户真实的处理记录搞脏。

开关在 `config.DEBUG_TOOLS`。关掉之后这个模块不会被导入，界面上那一整块
（板块、侧栏跳转项、后端方法）也一并消失。

## 为什么是"造任务"而不是"造报告"

报告页的数据链是  `report_rows()` → `engine.jobs[i].tasks`，
详情里的体积、耗时、失败原因都从任务对象上取。所以只要把假任务塞进
`engine.jobs`，列表页和详情页就都能走真实代码路径 —— 这样验出来的
才是真前端，而不是另写一套假渲染。

## 假数据的"符合逻辑"

不是随便填数，几条硬约束（报告页会用到）：
  · `processed` 等于已完成数，否则详情页顶部那条"未完成"警告会误报
  · 失败的文件必须有 stage / detail，否则报告里"失败"那一栏是空的
  · `src_size > out_size`，否则体积节省会算成负数
  · 跳过的文件 `out_size` 为 0，note 说明原因（和真实跳过一致）
"""

import os
import random
import time
from typing import List

from . import engine as engine_mod
from .engine import FileTask, FolderJob, Status

# 假路径用一个不可能存在的盘符，永远不会和真实素材撞上
FAKE_ROOT = "Z:\\__VidSlim_调试样例"

# 每条假路径的文件数。故意给不同的规模，好验列表页的排版会不会挤
_PLAN = [
    ("混合成片（成功+跳过+失败）", 8, {"ok": 5, "skip": 2, "err": 1}),
    ("全部成功", 4, {"ok": 4, "skip": 0, "err": 0}),
    ("多数跳过（体积已达标）", 6, {"ok": 1, "skip": 5, "err": 0}),
    ("有多个失败", 5, {"ok": 2, "skip": 0, "err": 3}),
    ("单文件", 1, {"ok": 1, "skip": 0, "err": 0}),
]

# 失败原因用真实会出现的（见 failure.py 的分类），不要编"未知错误"
_FAIL_SAMPLES = [
    ("encode", "ffmpeg 退出码 1：无法初始化编码器 av1_nvenc",
     "logs\\failures\\样例_编码失败.txt"),
    ("probe", "探测失败：moov atom not found（文件可能损坏）",
     "logs\\failures\\样例_探测失败.txt"),
    ("verify", "成品校验不通过：时长差异超过 2%",
     "logs\\failures\\样例_校验失败.txt"),
]

_SKIP_NOTES = [
    "体积已达标，未生成文件",
    "体积已达标，未生成文件",
    "分辨率低于目标，跳过",
]


def enabled() -> bool:
    from . import config
    return bool(getattr(config, "DEBUG_TOOLS", False))


def _make_task(folder: str, index: int, state: str,
               rng: random.Random) -> FileTask:
    """造一个文件任务。状态决定了 src/out/elapsed 怎么填。"""
    name = "样例影片_%02d.mp4" % (index + 1)
    t = FileTask(src_path=os.path.join(folder, name),
                 folder=folder,
                 out_dir=os.path.join(folder, "vsOutput"))
    # 源文件 0.8 ~ 3.2 GB，报告里的体积列才有东西看
    t.src_size = rng.randint(800, 3200) * 1024 * 1024

    if state == "ok":
        t.status = Status.DONE
        # 压到 22%~45%，这样"节省体积"是正数且量级合理
        t.out_size = int(t.src_size * rng.uniform(0.22, 0.45))
        t.elapsed = rng.uniform(45, 320)      # 秒
        t.progress = 1.0
        t.live_speed = 0.0
        t.out_path = os.path.join(t.out_dir, name)
    elif state == "skip":
        t.status = Status.SKIPPED
        t.out_size = 0                        # 跳过不产出文件
        t.note = rng.choice(_SKIP_NOTES)
    else:
        t.status = Status.FAILED
        t.out_size = 0
        stage, err, detail = _FAIL_SAMPLES[index % len(_FAIL_SAMPLES)]
        t.stage = stage
        t.error = err
        t.detail = detail
        t.exit_code = 1 if stage == "encode" else None
        t.final = True                        # 终态失败，报告里那一栏才完整
    return t


def build_jobs(seed: int = 20261210) -> List[FolderJob]:
    """造一整套假任务。固定 seed，每次点出来的数一样，方便比对截图。"""
    rng = random.Random(seed)
    jobs: List[FolderJob] = []

    for gi, (label, count, mix) in enumerate(_PLAN):
        path = os.path.join(FAKE_ROOT, label)
        job = FolderJob(path=path)

        states: List[str] = (["ok"] * mix["ok"]
                             + ["skip"] * mix["skip"]
                             + ["err"] * mix["err"])
        rng.shuffle(states)
        # 计划里的总数和 mix 对不上时用 pending 补齐，别让长度不一致
        states += ["pending"] * max(0, count - len(states))

        for i, st in enumerate(states):
            if st == "pending":
                t = FileTask(src_path=os.path.join(path, "样例影片_%02d.mp4"
                                                   % (i + 1)),
                             folder=path,
                             out_dir=os.path.join(path, "vsOutput"))
                t.src_size = rng.randint(800, 3200) * 1024 * 1024
                job.tasks.append(t)
            else:
                job.tasks.append(_make_task(path, i, st, rng))

        done = sum(1 for t in job.tasks
                   if t.status in (Status.DONE, Status.SKIPPED))
        job.status = "ready"
        # processed 用"已完成"而不是总数：详情页靠它判断 finished，
        # 填错会让"未完成"的黄色提醒一直挂着
        job.processed = done
        job.scan_done = len(job.tasks)
        job.scan_total = len(job.tasks)
        job.scan_stage = "done"
        # 报告列表要显示"这份报告什么时候生成的"。真实数据取自
        # state.json 的 completed 记录，而假任务不落盘、没有那条记录，
        # 于是列表里这一格是空的（用户 2026-12-12 指出调试数据没时间）。
        # 这里按序号倒排一个近期时间，看起来像刚跑完的几批。
        job.debug_done_at = time.strftime(
            "%Y-%m-%d %H:%M:%S",
            time.localtime(time.time() - (len(_PLAN) - gi) * 1800))
        jobs.append(job)

    return jobs


def install(engine) -> int:
    """
    把假任务装进引擎，返回装了几个。

    先清掉上一次装的（按 FAKE_ROOT 前缀识别），这样连点两次不会翻倍。
    真实任务一条都不动。
    """
    _remove(engine)
    jobs = build_jobs()
    engine.jobs.extend(jobs)
    return len(jobs)


def _remove(engine) -> int:
    """摘掉之前装的假任务。返回摘掉几个。"""
    before = len(engine.jobs)
    engine.jobs[:] = [j for j in engine.jobs
                      if not str(getattr(j, "path", "")).startswith(FAKE_ROOT)]
    return before - len(engine.jobs)


def clear(engine) -> int:
    """清掉所有假任务。返回清掉几个。"""
    return _remove(engine)

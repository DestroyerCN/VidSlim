# -*- coding: utf-8 -*-
"""
调试工具：制造一批假数据，用来验前端四处界面。

覆盖范围（2026-12-13 用户要求从"假报告"扩展而来）：

  ① 添加路径   —— `job_store` 里的队列任务与草稿
  ② 任务待执行 —— 队列里 pending / 排队中的任务
  ③ 任务已完成 —— 队列里 done 的任务 + 报告里的完成记录
  ④ 处理报告   —— `engine.jobs` 里的文件夹任务与文件明细

**为什么两部分都要造**：
  队列列表读 `job_store.tasks`（`bridge.queue` 那条链），
  报告与任务进度读 `engine.jobs`（`bridge.snapshot` 那条链）。
  只造其中一边，另一边的界面就是空的 —— 原来只造报告，
  所以只有报告页有东西看。

## 关于落盘

原实现刻意不落盘（"只活在内存里，关掉软件就没了"）。现在改为
**报告允许落盘，但路径带明显标记**：

  `Z:\\__VidSlim_调试样例\\<场景名>`

用 Z: 这个不存在于正常机器的盘符，加上固定的根目录名，好处是：
  · 真实素材不可能撞上，清理时按前缀精确识别
  · 报告页需要读 `state.json` 的完成记录才能显示时间等字段，
    不落盘就走不到那条真实代码路径，验出来的效果是假的
  · 用户一眼能看出这是假数据

队列任务**不落盘**：`queue.json` 是执行队列，掺假任务进去，
万一误触"开始"会真的去扫那些不存在的路径。

## 假数据的"符合逻辑"

不是随便填数，几条硬约束（四处界面都会用到）：
  · `processed` 等于已完成数，否则详情页顶部"未完成"警告会误报
  · 失败的文件必须有 stage / detail，否则报告里"失败"那栏是空的
  · `src_size > out_size`，否则体积节省算成负数
  · 跳过的文件 `out_size` 为 0，note 说明原因（和真实跳过一致）
  · 队列任务的 `file_count` = 扫描到的文件数，
    `skip_count` ≤ `file_count`，`done_count` ≤ `file_count`
  · `est_saved_bytes < total_bytes`，否则"压缩后"比原来还大

开关在 `config.DEBUG_TOOLS`。关掉之后这个模块不会被导入，界面上那一整块
（板块、侧栏跳转项、后端方法）也一并消失。
"""

import os
import random
import time
from typing import List

from . import engine as engine_mod
from .engine import FileTask, FolderJob, Status

# 假路径用 Z: —— 正常机器上不存在，永远不会和真实素材撞上
FAKE_ROOT = "Z:\\__VidSlim_调试样例"

# 四个场景，覆盖列表页可能遇到的各种排布
# (场景名, 文件数, 成功数, 跳过数, 失败数)
_PLAN = [
    ("混合成片（成功+跳过+失败）", 8, 5, 2, 1),
    ("全部成功", 4, 4, 0, 0),
    ("多数跳过（体积已达标）", 6, 1, 5, 0),
    ("有多个失败", 5, 2, 0, 3),
    ("单文件", 1, 1, 0, 0),
]

# 失败原因用真实会出现的（见 failure.py 的分类），不编"未知错误"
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


def _fake_name(index: int) -> str:
    """
    假文件名。带【假】前缀 —— 这是刻意的：万一有人翻到日志或报告，
    一眼就知道这不是真实处理记录。
    """
    return "【假】样例影片_%02d.mp4" % (index + 1)


def _make_task(folder: str, index: int, state: str,
               rng: random.Random) -> FileTask:
    """造一个文件任务。状态决定 src/out/elapsed 怎么填。"""
    name = _fake_name(index)
    t = FileTask(src_path=os.path.join(folder, name),
                 folder=folder,
                 out_dir=os.path.join(folder, "vsOutput"))
    # 源文件 0.8 ~ 3.2 GB，报告里的体积列才有东西看
    t.src_size = rng.randint(800, 3200) * 1024 * 1024

    if state == "ok":
        t.status = Status.DONE
        # 压到 22%~45%：节省体积为正数且量级合理
        t.out_size = int(t.src_size * rng.uniform(0.22, 0.45))
        t.elapsed = rng.uniform(45, 320)      # 秒
        t.progress = 1.0
        t.live_speed = 0.0
        t.out_path = os.path.join(t.out_dir, name)
        # 编码后体积、码率这些报告详情会用到
        t.out_written = True
    elif state == "skip":
        t.status = Status.SKIPPED
        t.out_size = 0                        # 跳过不产出文件
        t.note = rng.choice(_SKIP_NOTES)
        t.progress = 1.0
    else:
        t.status = Status.FAILED
        t.out_size = 0
        stage, err, detail = _FAIL_SAMPLES[index % len(_FAIL_SAMPLES)]
        t.stage = stage
        t.error = err
        t.detail = detail
        t.exit_code = 1 if stage == "encode" else None
        t.final = True                        # 终态失败，报告那栏才完整
    return t


def build_jobs(seed: int = 20261210) -> List[FolderJob]:
    """造一整套假文件夹任务。固定 seed，每次点出来的数一样，方便比对截图。"""
    rng = random.Random(seed)
    jobs: List[FolderJob] = []

    for gi, (label, count, n_ok, n_skip, n_err) in enumerate(_PLAN):
        path = os.path.join(FAKE_ROOT, label)
        job = FolderJob(path=path)

        states: List[str] = (["ok"] * n_ok + ["skip"] * n_skip
                             + ["err"] * n_err)
        rng.shuffle(states)
        # 计划里的总数和 mix 对不上时用 pending 补齐，别让长度不一致
        states += ["pending"] * max(0, count - len(states))

        for i, st in enumerate(states):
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
        # state.json 的 completed 记录，所以下面落盘时会一并写入。
        job.debug_done_at = time.strftime(
            "%Y-%m-%d %H:%M:%S",
            time.localtime(time.time() - (len(_PLAN) - gi) * 1800))
        jobs.append(job)

    return jobs


def _make_queue_tasks(seed: int = 20261210):
    """
    造队列任务，覆盖「添加路径 / 待执行 / 已完成」三处界面。

    状态分布刻意做成三种都有：
      · done     已完成（给"任务已完成"页看，报告页也会引用）
      · pending  待执行（给"任务待执行"页看）
      · 未勾选   等待排队（验"等待排队"那种置灰样式）
    """
    from .jobstore import QueueTask, PENDING, DONE

    rng = random.Random(seed + 7)
    rows = []

    # 与报告场景一一对应，路径完全相同 —— 这样点"已完成"里的任务
    # 跳去看报告，能看到同一批数据，符合真实使用路径
    for gi, (label, count, n_ok, n_skip, n_err) in enumerate(_PLAN):
        path = os.path.join(FAKE_ROOT, label)
        total_bytes = rng.randint(6, 24) * 1024 * 1024 * 1024
        t = QueueTask(
            id="debug-%02d" % gi,
            path=path,
            rule_id="builtin",
            rule_name="内置规则（假数据）",
            state=DONE if gi < 3 else PENDING,
            created=time.strftime(
                "%Y-%m-%d %H:%M:%S",
                time.localtime(time.time() - (len(_PLAN) - gi) * 2400)),
            checked=(gi != 4),        # 最后一个做成"等待排队"，验置灰样式
            file_count=count,
            skip_count=n_skip,
            total_bytes=total_bytes,
            # 预计节省：压到 22%~45%，与文件任务的体积比例一致
            est_saved_bytes=int(total_bytes * rng.uniform(0.55, 0.78)),
            done_count=(count if gi < 3 else 0),
            saved_bytes=(int(total_bytes * 0.6) if gi < 3 else 0),
            failed_count=(n_err if gi < 3 else 0),
        )
        rows.append(t)

    return rows


def install(engine) -> int:
    """
    把假数据装进引擎与队列，返回造了几个文件夹任务。

    先清掉上一次装的（按 FAKE_ROOT 前缀识别），这样连点两次不会翻倍。
    真实任务一条都不动。

    三条数据链都要装：
      · engine.jobs    → 任务进度、处理报告
      · job_store      → 添加路径、待执行、已完成
      · cache.batches  → 报告列表的批次记录（**会落盘**）

    只装其中一边，另一边界面就是空的。
    """
    _remove(engine)

    jobs = build_jobs()
    engine.jobs.extend(jobs)

    # 队列任务只在内存里追加，**不写 queue.json** ——
    # 那是真实执行队列，掺假任务进去误触"开始"会去扫不存在的路径。
    try:
        if hasattr(engine, "job_store") and engine.job_store is not None:
            engine.job_store.tasks.extend(_make_queue_tasks())
    except Exception:
        pass

    # 报告批次记录**写入缓存**。用户明确要求落盘：
    # "报告是否落盘我觉得可以落，不然可能有些逻辑跑不到"。
    # 确实如此 —— 报告列表的时间、硬件指标、同路径多批次，全靠这条记录。
    _write_batches(engine, jobs)

    return len(jobs)


def _report_store(engine):
    """
    找承载「批次报告记录」的那个对象。

    批次记录在 `TaskState.batches` 里（不是 SampleCache —— 那个存的是
    采样缓存）。engine 上的属性名是 `state`。
    """
    for attr in ("state", "task_state"):
        obj = getattr(engine, attr, None)
        if obj is not None and hasattr(obj, "mark_batch"):
            return obj
    return None


def _write_batches(engine, jobs) -> None:
    """
    把假任务写成 cache 里的批次记录（会落盘到 cache.json）。

    记录里带 `fake: True` 标记，清理时按它精确识别 ——
    不能只按路径前缀，因为 abspath 会把 Z:\\ 处理成当前盘符下的路径。
    """
    cache = _report_store(engine)
    if cache is None:
        return

    rng = random.Random(20261210)
    for job in jobs:
        try:
            ok = sum(1 for t in job.tasks if t.status == Status.DONE)
            skip = sum(1 for t in job.tasks if t.status == Status.SKIPPED)
            err = sum(1 for t in job.tasks if t.status == Status.FAILED)
            elapsed = sum(float(getattr(t, "elapsed", 0) or 0)
                          for t in job.tasks) or 120.0
            # 硬件指标填合理值，报告详情里那几格才不会全是"—"
            hw = {
                "enc": {"min": 22.0, "max": 41.0,
                        "avg": round(rng.uniform(26, 36), 1), "n": 20},
                "io": {"min": 80.0, "max": 260.0,
                       "avg": round(rng.uniform(120, 220), 1), "n": 20},
                "speed": {"min": 2.4, "max": 5.2,
                          "avg": round(rng.uniform(3.0, 4.6), 1), "n": 20},
                # 曲线点列（2026-12-23 起报告页有折线图）。造一条有起伏的
                # 假曲线：进度 0~100 每 5% 一个点，让三条线和悬停都能被看到。
                # 不给这个的话假报告也画不出曲线（老大说想亲自试一下前端）。
                "points": _fake_points(rng),
                # 悬停小窗用的显卡硬件点列（2026-12-24 起）：
                # 解码 / 温度 / 功耗 / 显存，不进曲线。
                "hw_detail": _fake_hw_detail(rng),
            }
            bid = cache.mark_batch(
                job.path, getattr(job, "debug_done_at", "") or
                time.strftime("%Y-%m-%d %H:%M:%S"),
                elapsed=elapsed, files=len(job.tasks), hw=hw,
                ok=ok, skip=skip, err=err, rule=_FAKE_RULE)
            # 打上假标记。mark_batch 的返回值是 batch_id，
            # 拿到后补一个字段进那条记录
            try:
                rec = cache.batches.get(bid)
                if rec is not None:
                    rec["fake"] = True
                    rec["note"] = "调试用假数据"
            except Exception:
                pass
        except Exception:
            pass


def _fake_points(rng) -> dict:
    """
    造一条有起伏的假曲线（供报告页折线图预览用）。

    返回 {"enc": [[进度%, 值], ...], "io": [...], "speed": [...]}。
    三条线各按自身 min–max 归一化到 0–100% 画在同一个视图里 —— 只要
    值有起伏就好看；数值本身不必是真实单位。进度 0~100，每 5% 一个点。
    """
    def curve(lo, hi, n=20):
        pts = []
        for i in range(n):
            p = i / (n - 1) * 100.0 if n > 1 else 50.0
            # 用正弦 + 噪声造一个非单调的形状（有峰有谷）
            v = lo + (hi - lo) * (0.5 + 0.5 * (0.6 * (i / max(1, n - 1))
                                               + 0.4 * (rng.random())))
            pts.append([round(p, 2), round(v, 4)])
        return pts

    return {
        "enc": curve(30.0, 99.0),
        "io": curve(80.0, 260.0),
        "speed": curve(2.4, 5.2),
    }


# 假批次统一用这一份规则快照（对应默认规则的默认值）。
_FAKE_RULE = {
    "encoder": "av1", "quality": "high", "cq": 34,
    "short_side": 1080, "fps_cap": 30.0,
    "audio_bitrate": "192k", "audio_channels": "stereo",
    "subtitle": "mov_text",
}


def _fake_hw_detail(rng) -> dict:
    """假曲线的「显卡硬件」点列（悬停小窗用，不进曲线）。"""
    def curve(lo, hi, n=20):
        pts = []
        for i in range(n):
            p = i / (n - 1) * 100.0 if n > 1 else 50.0
            v = lo + (hi - lo) * (0.5 + 0.5 * (0.6 * (i / max(1, n - 1))
                                               + 0.4 * (rng.random())))
            pts.append([round(p, 2), round(v, 4)])
        return pts

    return {
        "dec": curve(5.0, 40.0),
        "temp": curve(45.0, 70.0),
        "power": curve(100.0, 250.0),
        "vram": curve(1024.0, 4096.0),
    }


def _remove(engine) -> int:
    """摘掉之前装的假数据。返回摘掉几个文件夹任务。"""
    before = len(engine.jobs)
    engine.jobs[:] = [j for j in engine.jobs
                      if not str(getattr(j, "path", "")).startswith(FAKE_ROOT)]

    try:
        store = getattr(engine, "job_store", None)
        if store is not None:
            store.tasks[:] = [
                t for t in store.tasks
                if not str(getattr(t, "path", "")).startswith(FAKE_ROOT)]
    except Exception:
        pass

    # 清掉落盘的批次记录：按 fake 标记识别。
    #
    # 为什么这里不用路径前缀（另外两处用了）：`mark_batch` 内部会对 path
    # 做 `os.path.abspath()`，落盘时的路径已经不是我们传进去的原样。
    # 实测在当前机器上 `Z:\...` 不会被改写（前缀恰好还能命中），
    # 但那依赖盘符状态，不是稳定契约 —— 换台机器、Z: 被映射到网络盘时
    # 就可能变成 `\\?\Z:\...` 或别的形式，那时前缀匹配会漏掉，
    # 留下永远清不掉的假记录。`fake=True` 是写记录时自己打的标，
    # 不依赖任何路径处理，才是可靠的判据。
    cache = _report_store(engine)
    if cache is not None and hasattr(cache, "batches"):
        try:
            for bid in [k for k, v in cache.batches.items()
                        if isinstance(v, dict) and v.get("fake")]:
                cache.batches.pop(bid, None)
            cache._dirty = True
        except Exception:
            pass

    return before - len(engine.jobs)


def clear(engine) -> int:
    """清掉所有假数据。返回清掉几个。"""
    return _remove(engine)

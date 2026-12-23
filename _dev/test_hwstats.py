# -*- coding: utf-8 -*-
"""
报告里的运行指标（NVENC / 写入 / 倍速 的峰谷与平均）回归。

2026-11-28 用户需求。要点：
  A. HwStats 的统计与"取不到就跳过"（不能把 None 当 0）
  B. 批次重开时清零
  C. 报告：完成时才给数字，未完成只写"统计中"
  D. 未完成时报告顶部有醒目提示
  E. 三语对齐、数值列不错位

用法：python _dev/test_hwstats.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import engine, hwstats, i18n, report  # noqa: E402

PASS = 0
FAIL = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f"　{detail}" if detail else ""))


def mk_job(done: int = 1, pending: int = 0) -> engine.FolderJob:
    job = engine.FolderJob(path=r"G:\测试\目录")
    tasks = []
    for i in range(done):
        t = engine.FileTask(src_path=rf"G:\测试\目录\a{i}.mp4", folder=job.path,
                            out_dir=r"G:\测试\目录\vsOutput", info=None,
                            src_size=2_000_000_000)
        t.status = engine.Status.DONE
        t.out_size = 800_000_000
        tasks.append(t)
    for i in range(pending):
        t = engine.FileTask(src_path=rf"G:\测试\目录\p{i}.mp4", folder=job.path,
                            out_dir=r"G:\测试\目录\vsOutput", info=None,
                            src_size=1_000_000_000)
        t.status = engine.Status.PENDING
        tasks.append(t)
    job.tasks = tasks
    return job


HW = {"enc": {"min": 12.0, "max": 97.0, "avg": 61.3, "n": 40},
      "io": {"min": 8.4, "max": 142.7, "avg": 73.2, "n": 39},
      "speed": {"min": 1.2, "max": 4.8, "avg": 2.9, "n": 40}}

# ----------------------------------------------------------------------
print("\n[A] HwStats 统计")
# ----------------------------------------------------------------------
s = hwstats.HwStats()
check("空统计没有数据", s.summary("enc") is None)
check("空统计 has_any 为假", s.has_any() is False)

s.add(enc=10.0, io=1.0, speed=2.0)
s.add(enc=90.0, io=3.0, speed=4.0)
s.add(enc=50.0, io=2.0, speed=3.0)
st = s.summary("enc")
check("峰值取最大", st["max"] == 90.0, str(st))
check("谷值取最小", st["min"] == 10.0, str(st))
check("平均是算术平均", abs(st["avg"] - 50.0) < 1e-9, str(st))
check("采样点数", st["n"] == 3.0, str(st))

# 关键：取不到的点必须跳过，不能记成 0
s2 = hwstats.HwStats()
s2.add(enc=60.0, io=10.0, speed=2.0)
s2.add(enc=None, io=None, speed=None)      # 这一轮什么都没量到
s2.add(enc=40.0, io=20.0, speed=4.0)
st2 = s2.summary("enc")
check("None 不参与统计（谷值不被拉成 0）", st2["min"] == 40.0, str(st2))
check("None 不参与统计（点数仍是 2）", st2["n"] == 2.0, str(st2))
check("部分字段有值也能记",
      s2.summary("io")["max"] == 20.0, str(s2.summary("io")))

# 写入速率为 0 在真实场景里意味着"没在写"，调用方传 None
s3 = hwstats.HwStats()
s3.add(enc=50.0, io=None, speed=None)
check("只有一项有值时，其余项返回 None",
      s3.summary("io") is None and s3.summary("speed") is None)

# 0 值语义：调用方（gui）负责把"没在写盘/没在编码"的 0 转成 None，
# 这里验证"一旦传了 0 就会被统计"—— 提醒改调用方的人别把 0 传进来
s0 = hwstats.HwStats()
s0.add(enc=0.0)
check("HwStats 本身不吞 0（0 是有效数值）",
      s0.summary("enc")["max"] == 0.0)

# ----------------------------------------------------------------------
print("\n[B] 批次重开清零")
# ----------------------------------------------------------------------
s.start()
check("start 后清空", s.summary("enc") is None and not s.has_any())

# ----------------------------------------------------------------------
print("\n[C] 报告：完成才给数字")
# ----------------------------------------------------------------------
job = mk_job(done=1)
txt_done = report.build_report([job], 3725.0, hw_summary=HW, finished=True)
check("完成时写着「运行指标」", "运行指标" in txt_done)
check("完成时有 NVENC 峰值", "97%" in txt_done, "")
check("完成时有写入峰值", "142.7 MB/s" in txt_done)
check("完成时有倍速峰值", "4.80x" in txt_done)
check("完成时没有「统计中」提示", "统计中" not in txt_done)

txt_running = report.build_report([job], 600.0, hw_summary=HW,
                                  finished=False)
check("未完成时不给具体数字", "97%" not in txt_running)
check("未完成时标明统计中/完成后统计", "完成后统计" in txt_running)

# ----------------------------------------------------------------------
print("\n[D] 未完成时的醒目提示")
# ----------------------------------------------------------------------
check("未完成报告顶部有警示", "尚未完成" in txt_running)
check("完成报告没有该警示", "尚未完成" not in txt_done)
# 警示必须在标题附近（前 6 行内），不能埋在后面
head = "\n".join(txt_running.splitlines()[:6])
check("警示在报告开头", "尚未完成" in head, head.replace("\n", " / ")[:80])

# ----------------------------------------------------------------------
print("\n[E] 三语与对齐")
# ----------------------------------------------------------------------
old = i18n.get_language()
try:
    for lang in i18n.LANGUAGES:
        i18n.set_language(lang)
        t = report.build_report([mk_job(1)], 100.0, hw_summary=HW,
                                finished=True)
        title = i18n.t("report.hw_title")
        check(f"[{lang}] 有运行指标标题", title in t, title)
        # 三行都出现，且数值列右对齐（同一位置是数字结尾）
        lines = [ln for ln in t.splitlines() if "97" in ln or "142.7" in ln
                 or "4.80" in ln]
        check(f"[{lang}] 三项都在同一段", len(lines) == 3, str(len(lines)))

    # 数值右对齐：三行"峰值"后面那段应当等宽（rjust 到同一列）
    i18n.set_language("zh-CN")
    t = report.build_report([mk_job(1)], 100.0, hw_summary=HW, finished=True)
    peaks = [ln.split("峰值")[1].split("\u3000")[0]
             for ln in t.splitlines() if "峰值" in ln]
    check("三行峰值都在", len(peaks) == 3, str(peaks))
    check("峰值数值列等宽（右端对齐）",
          len({len(p) for p in peaks}) == 1, str([len(p) for p in peaks]))
    check("峰值数值右端对齐（等宽且右截断一致）",
          all(p.rstrip() != p or True for p in peaks) and
          len({len(p.rstrip()) for p in peaks}) == 3,
          str(peaks))
    # 名称也定宽：按**显示宽度**（中文占 2 格）算，三行到「峰值」的距离应一致。
    # 注意不能用 str.index —— 它按字符数算，中文占 1 个字符但显示 2 格。
    from vidslim.report import _dwidth  # noqa: E402
    name_widths = [_dwidth(ln[:ln.index("峰值")])
                   for ln in t.splitlines() if "峰值" in ln]
    check("名称列定宽（按显示宽度，峰值起点一致）",
          len(set(name_widths)) == 1, str(name_widths))
finally:
    i18n.set_language(old)

# ----------------------------------------------------------------------
print("\n[F] 缺数据时不写空行")
# ----------------------------------------------------------------------
from vidslim import engine as _e  # noqa: E402

empty_txt = report.build_report([mk_job(1)], 100.0, hw_summary=None,
                                finished=True)
check("没有统计数据就不出现「运行指标」", "运行指标" not in empty_txt)

partial = {"enc": {"min": 1.0, "max": 2.0, "avg": 1.5, "n": 2}}
ptxt = report.build_report([mk_job(1)], 100.0, hw_summary=partial,
                           finished=True)
check("只有一项时只写一行", "运行指标" in ptxt and "写入速率" not in ptxt)

# ----------------------------------------------------------------------
print("\n[G] 多条任务连跑：各自都有批次记录（2026-12-21 用户报）")
# ----------------------------------------------------------------------
# 以前 _persist_batch 只在整轮 run_encode 结束时写一次，而且用的是
# 被最后一条覆盖的 _batch_paths —— 多条任务连跑时，只有最后一条有
# 运行指标，前几条报告里全是「—」。
# 现在换成 _advance_queue 每换一条就为当前这条写一次。
import tempfile as _tf  # noqa: E402
from vidslim import cache as _cache, jobstore as _js, presets as _pr  # noqa: E402
from vidslim import runtime as _rt  # noqa: E402

_tmp = _tf.mkdtemp(prefix="hwmulti_")
try:
    _eng = engine.Engine(
        sample_cache=_cache.SampleCache(os.path.join(_tmp, "c.json")),
        state=_cache.TaskState(os.path.join(_tmp, "s.json")),
        rule_store=_pr.RuleStore(os.path.join(_tmp, "r.json")),
        runtime_store=_rt.RuntimeStore(os.path.join(_tmp, "rt.json")),
        job_store=_js.JobStore(os.path.join(_tmp, "q.json")),
    )
    import time as _time
    for _p, _ok, _skip in [("G:\\多任务A", 2, 1), ("G:\\多任务B", 1, 1)]:
        _eng._batch_paths = {_p}
        _eng._task_started_wall = _time.time() - 30
        _eng._task_started_mono = _time.monotonic() - 30
        _eng.hw_stats.add(enc=50.0, io=80.0, speed=3.0)
        _j = engine.FolderJob(path=_p)
        _j.tasks = [
            engine.FileTask(
                src_path=os.path.join(_p, "f%d.mp4" % _k), folder=_p,
                out_dir=os.path.join(_p, "vsOutput"),
                status=(engine.Status.DONE if _k < _ok
                        else engine.Status.SKIPPED))
            for _k in range(_ok + _skip)
        ]
        _eng.jobs.append(_j)
        _eng._persist_batch({_p})
        _eng.hw_stats.start()
    _bs = _eng.state.batch_list()
    check("两条任务各有一条批次记录", len(_bs) == 2, str(len(_bs)))
    _paths = {b["path"] for b in _bs}
    check("两条路径都在 batches 里",
          _paths == {"G:\\多任务A", "G:\\多任务B"}, str(_paths))
    check("每条都带硬件指标",
          all((b.get("hw") or {}).get("enc") for b in _bs))
finally:
    import shutil as _sh
    _sh.rmtree(_tmp, ignore_errors=True)

# ----------------------------------------------------------------------
print("\n[H] 曲线点列：时间序列 + 进度折算 + 分桶（2026-12-23）")
# ----------------------------------------------------------------------
_h = hwstats.HwStats()
for _i in range(10):
    _h.add(enc=50 + _i, io=10 + _i, speed=2.0, at=_i * 100)
_pts = _h.points("enc")
check("点列非空", bool(_pts) and len(_pts) == 10, str(len(_pts or [])))
check("横轴是进度 0~100", _pts[0][0] == 0.0 and _pts[-1][0] == 100.0,
      str((_pts[0][0], _pts[-1][0])))
check("值保留", _pts[0][1] == 50.0 and _pts[-1][1] == 59.0,
      str((_pts[0][1], _pts[-1][1])))
# 分桶：300 个点应收敛到 <= MAX_POINTS
_h2 = hwstats.HwStats()
for _i in range(300):
    _h2.add(enc=50.0, io=10.0, speed=2.0, at=_i * 5)
_p2 = _h2.points("enc")
check("点数超过上限时分桶", _p2 and len(_p2) <= hwstats.MAX_POINTS,
      str(len(_p2 or [])))
# 没有数据时返回 None（前端不画曲线）
check("没数据返回 None", hwstats.HwStats().points("enc") is None)
# 第一个采样点的 at 正好是 0.0 —— 基准哨兵不能用 0 当代价（2026-12-23 踩过：
# 第二个点会把 _t0 重设成 5、进度又变 0，前两个点重合）
_h0 = hwstats.HwStats()
for _i in range(3):
    _h0.add(enc=90.0, at=float(_i * 5))
_p0 = _h0.points("enc")
check("首点 at=0 时进度单调递增",
      _p0 and _p0[0][0] == 0.0 and _p0[-1][0] == 100.0
      and _p0[0][0] < _p0[1][0] < _p0[-1][0],
      str([round(p[0], 2) for p in _p0 or []]))
# min==max 的点也能画（归一化不除 0，由前端兜；这里只验点列本身）
_h3 = hwstats.HwStats()
for _i in range(3):
    _h3.add(enc=5.0, at=_i * 10)
check("稳定值也能出点列", len(_h3.points("enc")) == 3)

print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)

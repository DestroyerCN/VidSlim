# -*- coding: utf-8 -*-
"""
验证本轮 5 项改动：
  1. 输出目录名 = vsOutput
  2. 探测并发化的提速（对比 1 路 vs 8 路）
  3. 计时器（暂停扣减 / 结束后冻结）
  4. 扫描阶段会写 scan_stage / scan_done / scan_total（供界面动画用）
  5. 采样并发 = 4

用一个装满短样本的临时目录，不动用户的 cache.json。
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vidslim import cache as cache_mod, config, engine  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_dev", "fixtures")
COPIES = 6


def make_test_dir() -> str:
    """造一个文件很多的目录：7 个短样本 × 6 份 = 42 个文件。"""
    tmp = tempfile.mkdtemp(prefix="vidslim_scan_test_")
    names = [n for n in os.listdir(FIXTURES)
             if n.lower().endswith((".mp4", ".mkv", ".ts", ".avi"))]
    for i in range(COPIES):
        for name in names:
            src = os.path.join(FIXTURES, name)
            stem, ext = os.path.splitext(name)
            shutil.copy2(src, os.path.join(tmp, f"{stem}_{i:02d}{ext}"))
    return tmp


def new_engine(tmpdir):
    """独立 cache / state，避免污染用户数据。"""
    cache_path = os.path.join(tmpdir, "c.json")
    state_path = os.path.join(tmpdir, "s.json")
    eng = engine.Engine(sample_cache=cache_mod.SampleCache(cache_path),
                        state=cache_mod.TaskState(state_path))
    return eng


def test_output_dir(tmp):
    print("=" * 62)
    print("1) 输出目录名")
    print("=" * 62)
    eng = new_engine(tmp)
    job = eng.add_folder(tmp)
    print(f"  job.out_dir = {job.out_dir}")
    assert os.path.basename(job.out_dir) == "vsOutput", "目录名不对"
    print("  ✓ vsOutput")
    return job


def test_scan_speed():
    print()
    print("=" * 62)
    print("2) 探测并发提速（42 个短样本）")
    print("=" * 62)

    timings = {}
    for workers, label in ((1, "1 路（改动前的串行）"), (8, "8 路（现在）")):
        config.PROBE_CONCURRENCY = workers
        tmp = make_test_dir()
        eng = new_engine(tempfile.mkdtemp())
        job = eng.add_folder(tmp)
        t0 = time.monotonic()
        eng.scan_job(job)
        dt = time.monotonic() - t0
        timings[workers] = dt
        print(f"  {label:<26} {dt:6.2f} s（{len(job.tasks)} 个文件）")
        shutil.rmtree(tmp, ignore_errors=True)

    if timings[1] > 0:
        print(f"  → 提速 {timings[1] / timings[8]:.1f}×")
    config.PROBE_CONCURRENCY = 8
    return timings


def test_timer(tmp):
    print()
    print("=" * 62)
    print("3) 计时器")
    print("=" * 62)
    eng = new_engine(tempfile.mkdtemp())

    # 未开始
    print(f"  未开始          elapsed = {eng.elapsed_seconds():.2f} s")
    assert eng.elapsed_seconds() == 0.0

    # 手工模拟一次运行（不真的跑编码，只验计时逻辑）
    eng.started_at = time.monotonic()
    time.sleep(0.5)
    e1 = eng.elapsed_seconds()
    print(f"  跑 0.5s 后      elapsed = {e1:.2f} s")

    eng.pause()
    time.sleep(0.5)
    e2 = eng.elapsed_seconds()
    print(f"  暂停 0.5s 后    elapsed = {e2:.2f} s（应≈{e1:.2f}，暂停不算）")
    assert abs(e2 - e1) < 0.15, "暂停期间不该增长"

    eng.resume()
    time.sleep(0.4)
    e3 = eng.elapsed_seconds()
    print(f"  继续 0.4s 后    elapsed = {e3:.2f} s（应≈{e1 + 0.4:.2f}）")
    assert e3 > e2 + 0.25, "继续后应该继续增长"

    eng.finished_at = time.monotonic()
    e4 = eng.elapsed_seconds()
    time.sleep(0.3)
    e5 = eng.elapsed_seconds()
    print(f"  结束后          elapsed = {e5:.2f} s（冻结，应={e4:.2f}）")
    assert abs(e5 - e4) < 0.02, "结束后应该冻结"
    print("  ✓ 暂停不计入、结束后冻结")


def test_scan_progress(tmp):
    print()
    print("=" * 62)
    print("4) 扫描阶段是否上报进度（界面动画的数据来源）")
    print("=" * 62)
    eng = new_engine(tempfile.mkdtemp())
    job = eng.add_folder(tmp)

    seen_stages = []
    seen_progress = []

    orig_notify = eng.on_change
    def spy():
        snap = eng.snapshot()
        for j in snap["jobs"]:
            if j["status"] == "scanning":
                stage = j["scan_stage"]
                if stage and stage not in seen_stages:
                    seen_stages.append(stage)
                seen_progress.append((j["scan_done"], j["scan_total"]))
        if orig_notify:
            orig_notify()
    eng.on_change = spy

    eng.scan_job(job)
    print(f"  阶段序列: {seen_stages}")
    print(f"  进度样本: {seen_progress[:3]} … {seen_progress[-3:] if seen_progress else []}")
    assert "探测" in seen_stages, "没上报探测阶段"
    assert any(t > 0 for _, t in seen_progress), "没上报总数"
    print(f"  ✓ 上报了 {len(set(seen_progress))} 个不同的进度值")


def test_sample_concurrency():
    print()
    print("=" * 62)
    print("5) 采样并发路数")
    print("=" * 62)
    print(f"  config.SAMPLE_CONCURRENCY = {config.SAMPLE_CONCURRENCY}")
    print(f"  config.PROBE_CONCURRENCY  = {config.PROBE_CONCURRENCY}")
    print(f"  config.CONCURRENCY（编码）= {config.CONCURRENCY}")
    assert config.SAMPLE_CONCURRENCY == 4
    assert config.CONCURRENCY == 4


if __name__ == "__main__":
    tmp = make_test_dir()
    print(f"测试目录：{tmp}（{len(os.listdir(tmp))} 个文件）\n")
    try:
        test_output_dir(tmp)
        test_scan_speed()
        test_timer(tmp)
        test_scan_progress(tmp)
        test_sample_concurrency()
        print("\n全部通过 ✓")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

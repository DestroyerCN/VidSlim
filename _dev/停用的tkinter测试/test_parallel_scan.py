# -*- coding: utf-8 -*-
"""
验证本轮三项改动：
  1. 多路径并行扫描：连续加两个路径，第二个不会被丢掉
  2. 分级采样：粗算直接拍板的不再跑 ffmpeg
  3. 状态栏文案：采样中…n/N 路径\文件名 / 压缩中…n/N 路径\文件名
"""
import os
import shutil
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vidslim import cache, config, engine, presets  # noqa: E402
from vidslim.gui import VidSlimApp  # noqa: E402

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_pscan")
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def make_dir(tag, count):
    path = os.path.join(BASE, tag)
    os.makedirs(path, exist_ok=True)
    srcs = [f for f in sorted(os.listdir(FIXTURES))
            if f.startswith("f_")][:count]
    for name in srcs:
        shutil.copy(os.path.join(FIXTURES, name), os.path.join(path, name))
    return path


def main():
    if os.path.isdir(BASE):
        shutil.rmtree(BASE, ignore_errors=True)
    os.makedirs(BASE, exist_ok=True)

    dir_a = make_dir("A", 3)
    dir_b = make_dir("B", 3)

    # 临时缓存/状态：以前直接用默认路径，会把用户的 cache.json
    # （真实素材的采样结果）和 state.json（路径列表）覆盖掉。
    app = VidSlimApp(
        sample_cache=cache.SampleCache(os.path.join(BASE, "cache.json")),
        state=cache.TaskState(os.path.join(BASE, "state.json")),
        rule_store=presets.RuleStore(os.path.join(BASE, "rules.json")),
        enable_tray=False, restore=False)
    root = app.root
    root.withdraw()

    # 「测算」阶段是纯 CPU 计算（毫秒级），定时轮询几乎必然错过它，
    # 所以挂回调把每次阶段变化都记下来。
    stages = set()

    def _watch():
        for job in app.engine.jobs:
            if job.scan_stage:
                stages.add(job.scan_stage)

    app.engine.on_change = _watch

    # 模拟「加第一个 → 立刻加第二个」，这正是以前会弹提示并丢掉的场景
    job_a = app.engine.add_folder(dir_a)
    app._start_scan([job_a])
    root.update()
    time.sleep(0.05)
    job_b = app.engine.add_folder(dir_b)
    app._start_scan([job_b])          # 关键：第二次调用不能把 B 丢掉

    deadline = time.time() + 180
    status_samples = []
    while time.time() < deadline:
        root.update()
        time.sleep(0.1)
        text = app.lbl_status.cget("text")
        if text and text not in status_samples:
            status_samples.append(text)
        if job_a.status == "ready" and job_b.status == "ready":
            break

    print("=" * 70)
    print("1) 多路径并行扫描")
    print("=" * 70)
    for job in (job_a, job_b):
        print(f"  {os.path.basename(job.path)}: status={job.status} "
              f"files={job.total_files} 粗算拍板={job.coarse_count} "
              f"精采={job.sample_count}")
    ok1 = job_a.status == "ready" and job_b.status == "ready"
    print(f"  → 两个路径都扫完：{'✓' if ok1 else '✗ 有路径被丢掉'}")

    print()
    print("=" * 70)
    print("2) 分级采样")
    print("=" * 70)
    print(f"  出现的阶段：{sorted(stages)}")
    total_coarse = job_a.coarse_count + job_b.coarse_count
    total_sample = job_a.sample_count + job_b.sample_count
    total = total_coarse + total_sample
    if total:
        print(f"  粗算拍板 {total_coarse} / 精采 {total_sample} "
              f"→ 省掉 {total_coarse/total:.0%} 的采样")
    ok2 = "测算" in stages
    print(f"  → 粗算阶段生效：{'✓' if ok2 else '✗'}")

    print()
    print("=" * 70)
    print("3) 状态栏文案")
    print("=" * 70)
    for text in status_samples[:12]:
        print(f"  {text}")
    ok3 = any("中…" in t for t in status_samples)
    print(f"  → 含「…中」格式：{'✓' if ok3 else '✗'}")

    root.destroy()
    shutil.rmtree(BASE, ignore_errors=True)

    print()
    print("=" * 70)
    print("全部通过 ✓" if (ok1 and ok2 and ok3) else "有项目未通过 ✗")
    return 0 if (ok1 and ok2 and ok3) else 1


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""
真实编码下的"复用已有成品"验证 —— 直接量化省了多少时间。

流程（模拟用户的真实场景）：
  1. 拿几个真视频压一遍（生成 vsOutput）
  2. **删掉 state.json**（用户清过 / 换机器 / 手滑删了）
  3. 重新加同一个路径，看它能不能认出已有成品、跳过采样

对比的是第二次扫描的耗时和采样数：复用生效的话，采样数应该是 0。

用法：python _dev/verify_reuse_e2e.py
"""

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vidslim import cache as cache_mod        # noqa: E402
from vidslim import config, engine            # noqa: E402
from vidslim.engine import Status             # noqa: E402

FIXTURES = r"./_dev\fixtures"
WANT = 4


def pick_videos(n):
    out = []
    for name in sorted(os.listdir(FIXTURES)):
        full = os.path.join(FIXTURES, name)
        if os.path.isfile(full) and name.lower().endswith(
                (".mp4", ".mkv", ".ts", ".avi", ".wmv")):
            out.append(full)
            if len(out) >= n:
                break
    return out


def make_engine(tmp, tag):
    return engine.Engine(
        sample_cache=cache_mod.SampleCache(os.path.join(tmp, f"c_{tag}.json")),
        state=cache_mod.TaskState(os.path.join(tmp, f"s_{tag}.json")),
    )


def run_batch(eng, job, label):
    """扫描 + 处理，返回 (扫描耗时, 处理耗时, 采样数, 复用数)。"""
    t0 = time.time()
    eng.scan_job(job)
    scan_cost = time.time() - t0

    pending = [t for t in job.tasks if t.status == Status.PENDING]
    encode_cost = 0.0
    if pending:
        eng.start()
        t1 = time.time()
        while eng.is_running:
            eng.wait(timeout=1.0)
        encode_cost = time.time() - t1
        eng.wait(timeout=60)

    print(f"  {label}：扫描 {scan_cost:.1f}s　处理 {encode_cost:.1f}s　"
          f"采样 {job.sample_count} 个　复用 {job.reused_count} 个")
    return scan_cost, encode_cost


def main():
    videos = pick_videos(WANT)
    if not videos:
        print("fixtures 里没有视频")
        return 1

    tmp = tempfile.mkdtemp(prefix="vslim_reuse_e2e_")
    try:
        src = os.path.join(tmp, "剧集")
        os.makedirs(src)
        for i, v in enumerate(videos, 1):
            shutil.copy2(v, os.path.join(src, f"第{i:02d}集{os.path.splitext(v)[1]}"))

        print("=" * 70)
        print("第 1 轮：从零开始处理")
        print("=" * 70)

        eng1 = make_engine(tmp, "1")
        job1 = eng1.add_folder(src)
        scan1, enc1 = run_batch(eng1, job1, "首次")

        done1 = sum(1 for t in job1.tasks
                    if t.status in (Status.DONE, Status.SKIPPED))
        print(f"  结果：{done1}/{len(job1.tasks)} 个完成，"
              f"输出目录 {config.OUTPUT_DIR_NAME} 已生成")

        out_dir = os.path.join(src, config.OUTPUT_DIR_NAME)
        print(f"  输出目录里的文件：{sorted(os.listdir(out_dir))}")

        print()
        print("=" * 70)
        print("第 2 轮：state.json 被删（只剩输出目录），重新加同一个路径")
        print("=" * 70)

        eng2 = make_engine(tmp, "2")   # 全新的 state = 模拟被删
        job2 = eng2.add_folder(src)
        scan2, enc2 = run_batch(eng2, job2, "二次")

        print()
        print("=" * 70)
        print("对比")
        print("=" * 70)
        print(f"  首次扫描 {scan1:.1f}s（采样 {job1.sample_count} 个）")
        print(f"  二次扫描 {scan2:.1f}s（采样 {job2.sample_count} 个）")
        if scan1 > 0:
            print(f"  二次扫描省了 {(1 - scan2 / scan1) * 100:.0f}%　"
                  f"复用 {job2.reused_count} 个成品")
        print(f"  二次还要处理 {sum(1 for t in job2.tasks if t.status == Status.PENDING)} 个"
              f"（应为 0 —— 全都复用，不用再压）")

        ok = True
        ok &= job2.reused_count == len(job2.tasks)
        ok &= job2.sample_count == 0
        ok &= all(t.status in (Status.DONE, Status.SKIPPED) for t in job2.tasks)
        print()
        print("结论：" + ("✓ 复用生效，已压过的文件完全没再采样/重压"
                          if ok else "✗ 复用没生效"))
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

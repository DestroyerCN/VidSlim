# -*- coding: utf-8 -*-
"""验证调度引擎：扫描 → 采样 → 并发处理 → 校验 → 输出目录 → 断点续跑。"""

import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, config, engine, probe  # noqa: E402

DEV = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(DEV, "fixtures")
TMP_CACHE = os.path.join(DEV, "_eng_cache.json")
TMP_STATE = os.path.join(DEV, "_eng_state.json")

# 失败计数。以前这个测试用 print 打 ✓/✗ 但从不设退出码，
# 而 _dev/t.py 判成败就是看 returncode —— 于是输出 ✗ 也记成"过"
# （2026-12-13 code review 的 A-6）。下面每处判断都记账，main() 结尾退货。
FAILS = []


def verdict(ok, good, bad):
    """打印 ✓/✗ 并记账。ok 为假时不再只打印、而是真的让测试失败。"""
    print(f"  {good if ok else bad}")
    if not ok:
        FAILS.append(bad)
    return ok


def gb(n):
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.2f}G"
    if n >= 1024 ** 2:
        return f"{n / 1024 ** 2:.1f}M"
    return f"{n / 1024:.0f}K"


def clean():
    for path in (TMP_CACHE, TMP_STATE):
        if os.path.exists(path):
            os.remove(path)
    out = os.path.join(FIX, config.OUTPUT_DIR_NAME)
    if os.path.isdir(out):
        shutil.rmtree(out)


def make_engine():
    return engine.Engine(
        sample_cache=cache.SampleCache(TMP_CACHE),
        state=cache.TaskState(TMP_STATE),
    )


def show_snapshot(snap):
    t = snap["totals"]
    print(f"  文件 {t['files']}  待压缩 {t['encode']}  跳过 {t['skip']}")
    print(f"  源总计 {gb(t['size'])} → 预计 {gb(t['estimated'])}")
    print(f"  预计耗时 {t['estimated_seconds'] / 60:.1f} 分钟"
          f"（并发 {config.CONCURRENCY} 路）")


def main():
    clean()

    # ============ 第一次运行 ============
    print("=" * 76)
    print("第一次运行：扫描 + 采样 + 处理")
    print("=" * 76)

    eng = make_engine()
    job = eng.add_folder(FIX)
    if job is None:
        print("添加路径失败")
        return

    t0 = time.monotonic()
    ok = eng.scan_job(job)
    print(f"\n扫描{'成功' if ok else '失败'}，耗时 {time.monotonic() - t0:.1f}s")
    show_snapshot(eng.snapshot())

    print(f"\n  {'文件':<24}{'决策':<10}{'预计压后':>10}{'状态'}")
    print("  " + "-" * 62)
    for task in job.tasks:
        plan = task.plan
        decision = "压缩" if plan.will_encode else "跳过"
        est = gb(plan.skip.estimated_size) if plan.will_encode else "—"
        print(f"  {task.filename:<24}{decision:<10}{est:>10}   {task.status}")

    print("\n开始处理...")
    t0 = time.monotonic()
    eng.start()
    finished = eng.wait(timeout=600)
    print(f"处理{'完成' if finished else '超时'}，总耗时 {time.monotonic() - t0:.1f}s\n")

    print(f"  {'文件':<24}{'状态':<10}{'源':>8}{'输出':>8}{'省':>8}  备注")
    print("  " + "-" * 78)
    for task in job.tasks:
        saved = f"{(task.src_size - task.out_size) / task.src_size * 100:.0f}%" \
            if task.out_size and task.src_size else "—"
        note = (task.note or task.error)[:30]
        print(f"  {task.filename:<24}{task.status:<10}{gb(task.src_size):>8}"
              f"{gb(task.out_size) if task.out_size else '—':>8}{saved:>8}  {note}")

    snap = eng.snapshot()
    print(f"\n  完成 {snap['done']}  失败 {snap['failed']}  共 {snap['total']}")
    print(f"  累计节省 {gb(snap['saved'])}")

    # ============ 输出目录检查 ============
    print("\n" + "=" * 76)
    print("输出目录检查")
    print("=" * 76)
    out_dir = job.out_dir
    if not os.path.isdir(out_dir):
        verdict(False, "", f"输出目录未创建：{out_dir}")
    else:
        names = sorted(os.listdir(out_dir))
        # 只有"真的要压"的文件才该有产物。被判定跳过的（源文件已经够小，
        # 压完反而更大）本来就不写文件，不能算缺失。
        # 这些 fixture 是测试图案生成的极低码率视频，压完变大是常态。
        src_names = {os.path.splitext(os.path.basename(t.src_path))[0] + ".mp4"
                     for t in job.tasks if t.status != "skipped"}
        out_names = {n for n in names if os.path.isfile(os.path.join(out_dir, n))}
        skipped = [os.path.basename(t.src_path) for t in job.tasks
                   if t.status == "skipped"]
        print(f"  需要产物 {len(src_names)} 个，输出文件 {len(out_names)} 个")
        if skipped:
            print(f"  跳过 {len(skipped)} 个（源已够小，不写文件）："
                  + "、".join(skipped))
        missing = src_names - out_names
        verdict(not missing, "✓ 一一对应，不缺文件", f"缺少：{missing}")
        for n in sorted(out_names):
            path = os.path.join(out_dir, n)
            info = probe.probe(path)
            if info.ok:
                v = info.video
                print(f"    {n:<24} {v.codec:<6}{v.width}x{v.height:<8}"
                      f"{len(info.audios)}音轨 {len(info.subtitles)}字幕 "
                      f"{'有封面' if info.has_cover else ''}")

    # ============ 第二次运行：断点续跑 ============
    print("\n" + "=" * 76)
    print("第二次运行：应全部识别为已完成，不重复劳动")
    print("=" * 76)
    eng2 = make_engine()
    job2 = eng2.add_folder(FIX)
    eng2.scan_job(job2)
    done_already = sum(1 for t in job2.tasks
                       if t.status in (engine.Status.DONE, engine.Status.SKIPPED))
    pending = sum(1 for t in job2.tasks if t.status == engine.Status.PENDING)
    print(f"  识别为已完成 {done_already} / {len(job2.tasks)}，待处理 {pending}")
    verdict(pending == 0, "✓ 不会重复劳动", f"仍有 {pending} 个待处理")

    started = eng2.start()
    verdict(not started, "  再次点击开始 → ✓ 无可处理任务，直接返回",
            "  再次点击开始 → 竟然启动了")

    # ============ 移除路径后加回：缓存应命中 ============
    print("\n" + "=" * 76)
    print("缓存复用：移除路径再加回，应免重采")
    print("=" * 76)
    eng3 = make_engine()
    job3 = eng3.add_folder(FIX)
    t0 = time.monotonic()
    eng3.scan_job(job3)
    elapsed = time.monotonic() - t0
    print(f"  重新扫描耗时 {elapsed:.2f}s")
    print(f"  {'✓ 命中缓存（远快于首次采样）' if elapsed < 2 else '⚠ 偏慢，可能未命中缓存'}")

    # 收尾也清一次：只在开头 clean 的话，跑完会在 _dev\fixtures 下
    # 留一个十几 MB 的 vsOutput（真实编码产物），越跑越多。
    clean()
    print("\n临时产物已清理（fixtures\\vsOutput 与 cache/state 都删了）")

    # 有失败就真的失败。没有这一句，_dev/t.py 看到的永远是 returncode 0，
    # 输出里打多少 ✗ 都会被记成通过（code review A-6）。
    if FAILS:
        print("\n" + "=" * 60)
        print("失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        print("=" * 60)
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""
命令行入口（不含界面）。

用途：
  - 无界面环境下跑全量处理
  - 开发期验证核心链路
  - 出问题时排查（--dry-run 只扫描不编码）

用法：
  python -m vidslim.cli D:\\视频目录 [更多目录...] [选项]

选项：
  --dry-run        只扫描与预估，不编码
  --yes            不询问，直接开始
  --concurrency N  并发路数（默认 4）
  --refresh        忽略缓存，强制重新采样
  --check          只做环境自检
"""

import argparse
import os
import sys
import threading
import time
from typing import List

from . import cache as cache_mod
from . import config, engine, ffmpeg, logger, report


def _print_check(verbose: bool = True) -> bool:
    print("环境自检...")
    result = ffmpeg.self_check()
    for name, info in result["details"].items():
        mark = "✓" if info["ok"] else "✗"
        if verbose or not info["ok"]:
            print(f"  {mark} {name}" + (f"　{info['note']}" if info["note"] else ""))
    print()
    if not result["ok"]:
        print("环境检查未通过，缺的东西补齐后再来。")
    return result["ok"]


class ProgressPrinter:
    """在终端里滚动刷新的进度行。"""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._last = 0.0
        self._lock = threading.Lock()

    def update(self, snapshot: dict, force: bool = False) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        with self._lock:
            if not force and now - self._last < 1.0:
                return
            self._last = now

        done = snapshot["done"]
        failed = snapshot["failed"]
        total = snapshot["total"]
        progress = snapshot["progress"]

        # 喂给日志：命令行批处理跑几百个文件时，闪退后唯一的线索就是日志
        try:
            logger.set_context(
                stage="压缩" if snapshot["running"] else "空闲",
                file=snapshot.get("current_file", ""),
                done=done + failed, total=total,
                active=snapshot["active_count"])
        except Exception:
            pass

        width = 28
        filled = int(progress * width)
        bar = "#" * filled + "-" * (width - filled)

        line = f"  [{bar}] {progress * 100:5.1f}%  {done + failed}/{total}"
        if snapshot["saved"]:
            line += f"  已省 {report.human_size(snapshot['saved'])}"
        if snapshot["eta"] > 0 and snapshot["running"]:
            line += f"  剩余约 {report.human_duration(snapshot['eta'], short=True)}"
        if snapshot["active_count"]:
            line += f"  并发 {snapshot['active_count']} 路"
        if snapshot["current_file"]:
            name = snapshot["current_file"]
            name = name[:26] + "..." if len(name) > 29 else name
            line += f"  ← {name}"

        sys.stdout.write("\r" + line.ljust(150)[:150])
        sys.stdout.flush()

    def finish(self) -> None:
        if self.enabled:
            sys.stdout.write("\n")
            sys.stdout.flush()


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vidslim",
        description="VidSlim —— 批量视频压缩（命令行模式）",
    )
    parser.add_argument("folders", nargs="*", help="要处理的文件夹（只处理该层）")
    parser.add_argument("--dry-run", action="store_true", help="只扫描与预估，不编码")
    parser.add_argument("--yes", "-y", action="store_true", help="不询问，直接开始")
    parser.add_argument("--concurrency", type=int, default=config.CONCURRENCY,
                        help=f"并发路数（默认 {config.CONCURRENCY}）")
    parser.add_argument("--refresh", action="store_true", help="忽略缓存，强制重新采样")
    parser.add_argument("--check", action="store_true", help="只做环境自检")
    args = parser.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    print(f"\n{config.APP_TITLE}  (ffmpeg: {config.FFMPEG})\n")

    if not _print_check():
        return 1
    if args.check:
        print("自检完成。")
        return 0

    if not args.folders:
        parser.print_help()
        return 2

    if args.concurrency > 0:
        config.CONCURRENCY = args.concurrency
        print(f"并发路数设为 {args.concurrency}\n")

    eng = engine.Engine()
    eng.cleanup_temp_files()

    for folder in args.folders:
        folder = os.path.abspath(folder)
        if not os.path.isdir(folder):
            print(f"跳过（不是文件夹）：{folder}")
            continue
        if args.refresh:
            eng.cache.invalidate(folder)
        job = eng.add_folder(folder)
        if job:
            print(f"已添加：{folder}")

    if not eng.jobs:
        print("没有可处理的路径。")
        return 2

    print("\n" + "=" * 72)
    print("扫描与采样")
    print("=" * 72)

    for job in eng.jobs:
        t0 = time.monotonic()
        last_stage = [""]

        def on_stage(job=job, last_stage=last_stage):
            snapshot = eng.snapshot()
            for item in snapshot["jobs"]:
                if item["path"] != job.path:
                    continue
                if item["scan_stage"]:
                    line = (f"  {item['scan_stage']} "
                            f"{item['scan_done']}/{item['scan_total']}")
                    if line != last_stage[0]:
                        sys.stdout.write("\r" + line.ljust(60))
                        sys.stdout.flush()
                        last_stage[0] = line

        eng.on_change = on_stage
        ok = eng.scan_job(job)
        sys.stdout.write("\r" + " " * 60 + "\r")
        if not ok:
            print(f"  ✗ {job.path} 扫描失败：{job.error}")
            continue
        print(f"  {job.path}")
        print(f"    {job.total_files} 个文件　待压缩 {job.encode_count}　"
              f"跳过 {job.skip_count}　耗时 {time.monotonic() - t0:.1f}s")

    eng.on_change = None

    snapshot = eng.snapshot()
    totals = snapshot["totals"]
    print("\n" + "=" * 72)
    print("预估")
    print("=" * 72)
    print(f"  文件 {totals['files']} 个　待压缩 {totals['encode']}　跳过 {totals['skip']}")
    print(f"  总时长 {report.human_duration(totals['duration'])}")
    print(f"  体积 {report.human_size(totals['size'])} → "
          f"预计 {report.human_size(totals['estimated'])}")
    if totals["size"] > 0 and totals["estimated"] > 0:
        pct = (totals["size"] - totals["estimated"]) / totals["size"] * 100
        print(f"  预计节省 {pct:.0f}%")
    if totals["estimated_seconds"] > 0:
        print(f"  预计耗时 {report.human_duration(totals['estimated_seconds'])}"
              f"（{config.CONCURRENCY} 路并发）")

    warnings = eng.check_disk_space()
    if warnings:
        print("\n  磁盘空间提醒：")
        for warning in warnings:
            print(f"    ⚠ {warning}")

    if args.dry_run:
        print("\n--dry-run：仅扫描，不执行编码。")
        return 0

    pending = snapshot["total"] - snapshot["done"] - snapshot["failed"]
    if pending <= 0:
        print("\n没有需要处理的文件。")
        return 0

    if not args.yes:
        print(f"\n即将处理 {pending} 个文件。回车开始，输入 n 取消：", end="")
        try:
            answer = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = "n"
        if answer in ("n", "no", "q"):
            print("已取消。")
            return 0

    print("\n" + "=" * 72)
    print("开始处理（Ctrl+C 中断，已完成的会保留）")
    print("=" * 72)

    printer = ProgressPrinter()
    eng.on_change = lambda: printer.update(eng.snapshot())
    eng.on_file_done = lambda task: print(
        f"\r  {report._status_mark(task)} {task.filename[:44]:<46}"
        f"{report.human_size(task.out_size):>10}  {(task.note or task.error)[:26]}"
    )

    t0 = time.monotonic()
    eng.start()
    try:
        while not eng.wait(timeout=1.0):
            printer.update(eng.snapshot())
    except KeyboardInterrupt:
        print("\n\n收到中断信号，正在停止...")
        eng.cancel()
        eng.wait(timeout=120)
    elapsed = time.monotonic() - t0
    printer.finish()

    # ---- 报告 ----
    print("\n" + "=" * 72)
    print("处理结果")
    print("=" * 72)

    snapshot = eng.snapshot()
    print(f"  完成 {snapshot['done']}　失败 {snapshot['failed']}　"
          f"共 {snapshot['total']}")
    print(f"  累计节省 {report.human_size(snapshot['saved'])}")
    print(f"  耗时 {report.human_duration(elapsed)}")

    # 报告只打到终端 —— 图形界面版是在软件内查看（右键 → 查看处理报告），
    # 不再往输出目录写 txt
    print()
    print(report.build_report(eng.jobs, elapsed))
    print()
    return 0 if snapshot["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""
用真实数据验证"失败记录跨重启保留"。

背景：你机器上的 state.json 里有 7 条失败记录（原因全是"压完没变小"）。
以前的代码一重开软件就把它们当没处理过，报告里失败数变 0 —— 这就是
你看到的"报告会变"。这个脚本用**真实路径真的跑一遍扫描**，看现在还会不会变。

安全：state.json / cache.json 都复制到 _dev/_e2e/ 再用，不碰你的真实文件；
只扫描不编码（失败项和已完成的都不会被采样）。

用法：python _dev/verify_failure_e2e.py
"""

import collections
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache as cache_mod      # noqa: E402
from vidslim import report                  # noqa: E402
from vidslim.engine import Engine, Status   # noqa: E402

ROOT = r"."
SANDBOX = os.path.join(ROOT, "_dev", "_e2e")


def main():
    os.makedirs(SANDBOX, exist_ok=True)
    for name in ("state.json", "cache.json"):
        src = os.path.join(ROOT, name)
        if not os.path.isfile(src):
            print(f"缺少 {src}")
            return 1
        shutil.copy(src, os.path.join(SANDBOX, name))

    state = cache_mod.TaskState(os.path.join(SANDBOX, "state.json"))
    real_fail = {k: v for k, v in state.completed.items()
                 if (v.get("action") or "") == "failed"}
    print(f"state.json 里的失败记录：{len(real_fail)} 条")
    if not real_fail:
        print("没有失败记录，跳过")
        return 0

    # 挑一个含失败记录的文件夹来扫
    folder = os.path.dirname(next(iter(real_fail)))
    print(f"扫描路径（真实）：{folder}")
    if not os.path.isdir(folder):
        print("路径现在打不开（盘没插？），跳过")
        return 0

    eng = Engine(sample_cache=cache_mod.SampleCache(os.path.join(SANDBOX, "cache.json")),
                 state=cache_mod.TaskState(os.path.join(SANDBOX, "state.json")))
    job = eng.add_folder(folder)
    if job is None:
        print("路径加不进去")
        return 1

    t0 = __import__("time").time()
    eng.scan_job(job)
    cost = __import__("time").time() - t0

    by_status = collections.Counter(t.status for t in job.tasks)
    print(f"\n扫描完成，用时 {cost:.1f} 秒")
    print(f"文件数 {len(job.tasks)}，状态分布：" +
          "　".join(f"{k}={v}" for k, v in sorted(by_status.items())))

    # 老记录里"只有体积这一条问题"的，现在按"压不动"算跳过（不再标红）
    incompressible = [t for t in job.tasks
                      if t.status == Status.SKIPPED and t.src_path in real_fail]
    failed = [t for t in job.tasks if t.status == Status.FAILED]
    print(f"\n老失败记录迁移成压不动（跳过）：{len(incompressible)} 个")
    for t in incompressible:
        print(f"  - {t.filename}")
        print(f"      {t.note}")
    print(f"\n仍然是失败的：{len(failed)} 个")
    for t in failed:
        print(f"  ✗ {t.filename}")
        print(f"      原因 {t.error}")
        print(f"      阶段 {t.stage or '（老记录，认不出）'}"
              f"　终态 {t.final}　上次留下 {t.from_last_run}")

    text = report.build_report([job], cost, title=f"处理报告　{folder}")
    total_line = next((ln for ln in text.splitlines() if ln.startswith("合计")), "")
    print(f"\n报告合计行：{total_line}")

    expect_old = sum(1 for k in real_fail
                     if os.path.dirname(k) == folder
                     and os.path.basename(k) in
                     {t.filename for t in job.tasks})
    handled = len(incompressible) + len(failed)
    ok = handled == expect_old
    print(f"\n{'[OK]' if ok else '[FAIL]'} 老失败记录全都有交代（要么迁移成跳过、"
          f"要么仍是失败）：{handled} / {expect_old}")
    print(f"{'[OK]' if not failed else '[注意]'} 报告里的红字失败数：{len(failed)}"
          f"（迁移前是 {expect_old}）")

    retried = [t for t in job.tasks
               if t.status in (Status.PENDING, Status.ENCODING)
               and t.src_path in real_fail]
    print(f"{'[OK]' if not retried else '[提示]'} "
          f"失败项没有被自动重新处理（自动排队的 {len(retried)} 个）")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

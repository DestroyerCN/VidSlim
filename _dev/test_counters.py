# -*- coding: utf-8 -*-
"""
FolderJob 的统计口径（encode_count / skip_count）。

2026-12-11 用户报"任务无法开始"：界面显示还有 1 个待压缩，点开始什么都不发生。
根因是这两个属性只看 `plan.will_encode`（扫描时的计划），不看 `status`
（实际状态）。复用输出目录里的成品时，status 被改成 DONE/SKIPPED，
但 plan 没同步 —— 于是界面一直说"还有 1 个待压"，而 start() 只找
status==PENDING，找到 0 个，静默返回 False。

这类"界面撒谎"比直接报错更难查：用户看到的数字是假的，
程序本身没有异常可抓。
"""

import os
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [OK]   " + name)
    else:
        FAIL += 1
        print("  [FAIL] " + name + ("  " + str(detail) if detail else ""))


def _task(will_encode, status):
    from vidslim.engine import FileTask
    t = FileTask(src_path=r"G:\t\x.mp4", folder=r"G:\t", out_dir=r"G:\t\out")
    t.plan = SimpleNamespace(will_encode=will_encode)
    t.status = status
    return t


def main():
    from vidslim.engine import FolderJob, Status

    print("[1] 扫描阶段：只算还没跑的")
    job = FolderJob(path=r"G:\t")
    job.status = "ready"
    job.tasks = [
        _task(True, Status.PENDING),    # 计划压，没跑
        _task(True, Status.DONE),       # 计划压，已复用成品完成
        _task(False, Status.SKIPPED),   # 计划跳过，已跳过
        _task(False, Status.PENDING),   # 计划跳过，没跑
    ]
    check("encode_count 只算待跑的压", job.encode_count == 1, job.encode_count)
    # 跳过的算"已经跳过的" + "计划跳过还没跑的"
    check("skip_count 含已完成跳过和待跳过",
          job.skip_count == 2, job.skip_count)

    print("\n[2] 全部处理完：两个数都该归零（待跑部分）")
    job.tasks = [
        _task(True, Status.DONE),
        _task(False, Status.SKIPPED),
    ]
    check("encode_count = 0（界面不再说还有待压）",
          job.encode_count == 0, job.encode_count)
    check("skip_count = 1", job.skip_count == 1, job.skip_count)

    print("\n[3] job 跑完（status=done）时按实际结果算")
    job.status = "done"
    check("encode_count 数成功的", job.encode_count == 1, job.encode_count)
    check("skip_count 数跳过的", job.skip_count == 1, job.skip_count)

    print("\n[4] 没有 plan 的任务不能炸")
    job2 = FolderJob(path=r"G:\t")
    job2.status = "ready"
    from vidslim.engine import FileTask
    bare = FileTask(src_path=r"G:\t\y.mp4", folder=r"G:\t",
                    out_dir=r"G:\t\out")
    job2.tasks = [bare]
    check("plan=None 时不抛异常", job2.encode_count == 0)
    check("plan=None 时跳过数也是 0", job2.skip_count == 0)

    print("\n" + "=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

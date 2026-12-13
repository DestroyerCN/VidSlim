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
    # 「已跳过」= 明确跳过 + 以前压过成品还在（复用成 DONE）+ 计划跳过没跑的
    # 三者对用户是同一件事：这次不用动它
    check("skip_count 含跳过/复用/待跳过",
          job.skip_count == 3, job.skip_count)

    print("\n[2] 全部处理完：两个数都该归零（待跑部分）")
    job.tasks = [
        _task(True, Status.DONE),
        _task(False, Status.SKIPPED),
    ]
    check("encode_count = 0（界面不再说还有待压）",
          job.encode_count == 0, job.encode_count)
    # DONE(复用成品) + SKIPPED，都算"这次不用动"
    check("skip_count = 2（复用和跳过都算）",
          job.skip_count == 2, job.skip_count)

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

    print("\n[5] 「可压缩」不能用 files - skip 去减")
    # 2026-12-11 用户截图：界面显示「可压缩 1」，实际 0 个待处理。
    # 因为页面拿 files(54) - skip(53) = 1，而那个 1 是**复用的成品** ——
    # 它既不在 skip 里、也不是待压。必须用后端按状态算出的 encode。
    job3 = FolderJob(path=r"G:\t")
    job3.status = "ready"
    job3.tasks = [
        _task(True, Status.DONE),       # 复用成品（plan 说要压，但已完成）
        _task(False, Status.SKIPPED),
        _task(False, Status.SKIPPED),
        _task(False, Status.SKIPPED),
        _task(False, Status.SKIPPED),
    ]
    files, skip = 5, job3.skip_count
    check("skip_count = 5（4 个跳过 + 1 个复用成品）", skip == 5, skip)
    check("encode_count = 0（没有活可干）",
          job3.encode_count == 0, job3.encode_count)
    # 关键：三个数必须能凑齐，否则用户会问"那个文件去哪了"
    check("文件总数 = 可压缩 + 已跳过（不用减法也能对上）",
          files == job3.encode_count + skip, (files, job3.encode_count, skip))

    # 前端必须直接用 q.encode，不能再做减法
    glue = open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
                encoding="utf-8").read()
    check("前端不再用 files - skip",
          "(q.files || 0) - (q.skip || 0)" not in glue)
    check("前端用后端给的 encode", "(q.encode || 0)" in glue)

    # 后端 queue().totals 必须真的给 encode 字段
    bridge_py = open(os.path.join(ROOT, "vidslim", "bridge.py"),
                     encoding="utf-8").read()
    check("queue totals 带 encode 字段",
          '"encode": sum(_encode_of(t) for t in waiting)' in bridge_py)

    print("\n[6] QueueTask 没有 encode_count，别直接取")
    # 2026-12-11 踩过：queue() 里写 sum(t.encode_count for t in waiting)，
    # 而 t 是 QueueTask（只有扫描时存下的 file_count/skip_count 摘要），
    # 于是整份 snapshot() 抛 AttributeError —— 表现是界面卡在"正在创建…"，
    # 因为每次推快照都失败，前端永远收不到新状态。
    from vidslim import jobstore
    fields = set(jobstore.QueueTask.__dataclass_fields__)
    check("QueueTask 确实没有 encode_count", "encode_count" not in fields)
    check("QueueTask 有 file_count / skip_count",
          {"file_count", "skip_count"} <= fields)
    check("后端不再对 QueueTask 直接取 encode_count",
          "sum(t.encode_count for t in waiting)" not in bridge_py)
    check("后端通过 job 索引取 encode_count",
          "job_by_path" in bridge_py and "_encode_of" in bridge_py)

    print("\n[7] 报告页：引擎里没 job 时要从 state 兜底")
    # 2026-12-11 用户报「查看报告」点了没反应。原因：任务已完成 + 重启过，
    # queue.json 恢复了任务但 engine.jobs 是内存对象、重启后是空的，
    # report_rows 找不到 job 就返回 ok:false，前端静默什么都不显示。
    # 2026-12-13 起多传一个 task_id（批次 id），同路径多批次才能分开看
    check("report_rows 找不到 job 时走兜底",
          "_report_from_state(path, task_id)" in bridge_py)
    check("有兜底方法", "def _report_from_state" in bridge_py)
    # 路径分隔符不能用 os.sep：存盘的是 Windows 路径，而 os.sep 取决于
    # 运行环境（非 Windows 上是 '/'），前缀会永不匹配
    seg = bridge_py[bridge_py.find("def _report_from_state"):]
    seg = seg[:seg.find("\n    def ", 1)]
    check("兜底里用 '\\\\' 而不是 os.sep", 'sep = "\\\\"' in seg)

    print("\n[8] 已完成页签的表头要说「实际节省」")
    qj = open(os.path.join(ROOT, "vidslim", "web", "queue.js"),
              encoding="utf-8").read()
    check("有 col_saved_actual 词条引用", "col_saved_actual" in qj)
    check("renderTasks 里同步表头（重载后不会退回静态文案）",
          "qg-col-saved" in qj)
    check("表头按页签切换", "(state.tab === 'done')" in qj)
    html = open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                encoding="utf-8").read()
    check("表头元素有 id 供 JS 改", 'id="qg-col-saved"' in html)

    print("\n" + "=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

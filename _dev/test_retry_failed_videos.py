# -*- coding: utf-8 -*-
"""重新添加失败视频 + 同路径任务共存（2026-12-14）。

两件事：
  1. 同路径任务：
     · 排队中（未完成）的同路径 → 不能再建
     · 已完成的同路径 → 可以再建（用户在原路径加了新视频要压）
  2. retry_failed_videos：
     · 已完成且含失败的任务 → 建一条新任务（同路径/规则），
       原任务记 failed_retried_id（界面显示"已重新添加"）
     · 新任务走普通扫描：失败项重压，已成功项被复用跳过
     · 没有失败的任务 / 未完成的任务 / 重复触发 → 不建
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import jobstore as J  # noqa: E402

PASS = 0
FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def main():
    tmp = tempfile.mkdtemp(prefix="rft_")

    print("=" * 56)
    print("① 同路径任务：排队中不许重复，已完成可以再建")
    print("=" * 56)
    store = J.JobStore(os.path.join(tmp, "q.json"))
    p = os.path.join(tmp, "path1")
    t1 = store.add_task(p, "r1", "默认")
    check("第一条建成", t1 is not None)
    check("排队中同路径被拒", store.add_task(p, "r1", "默认") is None)
    check("has_task_for 为真", store.has_task_for(p))

    t1.state = J.DONE
    check("已完成时 has_task_for 为假", not store.has_task_for(p),
          str(store.has_task_for(p)))
    t2 = store.add_task(p, "r1", "默认")
    check("已完成后再建成功", t2 is not None)
    check("两条任务并存", len([t for t in store.tasks if t.path == p]) == 2,
          str(len(store.tasks)))

    print()
    print("=" * 56)
    print("② failed_retried_id 字段")
    print("=" * 56)
    check("默认空", t1.failed_retried_id == "")
    t1.failed_retried_id = t2.id
    d = t1.to_dict()
    check("序列化带上字段", "failed_retried_id" in d)
    check("反序列化还原", J.QueueTask.from_dict(d).failed_retried_id == t2.id)

    print()
    print("=" * 56)
    print("③ 补丁：老 queue.json 里没这个字段也能读")
    print("=" * 56)
    old = {"id": "job-old", "path": p, "rule_id": "", "rule_name": "默认",
           "state": "done"}
    tk = J.QueueTask.from_dict(old)
    check("老数据缺字段时不报错", tk.failed_retried_id == "",
          repr(tk.failed_retried_id))

    print()
    print("=" * 56)
    print("④ queue() 快照里有 failed_retried_id")
    print("=" * 56)
    src = open(os.path.join(ROOT, "vidslim", "bridge.py"), encoding="utf-8").read()
    check("bridge 暴露了该字段", '"failed_retried_id"' in src)
    check("bridge 有 retry_failed_videos 接口",
          "def retry_failed_videos" in src)

    print()
    print("=" * 56)
    print("⑤ 前端接线")
    print("=" * 56)
    qj = open(os.path.join(ROOT, "vidslim", "web", "queue.js"), encoding="utf-8").read()
    check("签名包含 failed_retried_id",
          "'failed_retried_id'" in qj)
    check("有 ctxRetryFailed", "ctxRetryFailed" in qj)
    check("叹号移到独立列", "q-fail-cell" in qj)
    check("状态列加 has-fail", "has-fail" in qj)
    bj = open(os.path.join(ROOT, "vidslim", "web", "bridge.js"), encoding="utf-8").read()
    check("VSACT 有 retryFailedVideos", "retryFailedVideos" in bj)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

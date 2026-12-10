# -*- coding: utf-8 -*-
"""
调试工具（vidslim/debugtools.py）的回归测试。

重点不是"能不能生成"，而是**假数据符不符合逻辑** —— 报告页会直接读这些值，
填错会显示成"节省体积是负数""未完成警告一直挂着"这种一眼假的东西。
"""

import os
import sys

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


def main():
    from vidslim import config, debugtools
    from vidslim.engine import Status

    print("[1] 开关与基本信息")
    check("config 有 DEBUG_TOOLS", hasattr(config, "DEBUG_TOOLS"))
    check("enabled() 跟着 config 走",
          debugtools.enabled() == bool(config.DEBUG_TOOLS))
    check("假路径用不存在的盘符", debugtools.FAKE_ROOT.startswith("Z:"))

    print("\n[2] 生成的结构")
    jobs = debugtools.build_jobs()
    check("生成了多条路径", len(jobs) >= 3, len(jobs))
    check("每条都有文件", all(len(j.tasks) > 0 for j in jobs))
    check("路径都在 FAKE_ROOT 下",
          all(j.path.startswith(debugtools.FAKE_ROOT) for j in jobs))

    print("\n[3] 假数据必须符合逻辑")
    for j in jobs:
        ok = sum(1 for t in j.tasks if t.status == Status.DONE)
        sk = sum(1 for t in j.tasks if t.status == Status.SKIPPED)
        er = sum(1 for t in j.tasks if t.status == Status.FAILED)
        name = j.path.split(os.sep)[-1]

        # processed 只算成功+跳过。填成总数会让详情页的"未完成"警告永远挂着
        check("%s: processed = 成功+跳过" % name,
              j.processed == ok + sk, "%d vs %d" % (j.processed, ok + sk))
        # 扫描计数给全，否则报告页会显示"扫描中"
        check("%s: 扫描计数完整" % name,
              j.scan_done == len(j.tasks) and j.scan_total == len(j.tasks))

        for t in j.tasks:
            if t.status == Status.DONE:
                check("%s/%s: 体积变小" % (name, t.filename),
                      t.src_size > t.out_size > 0,
                      "%s -> %s" % (t.src_size, t.out_size))
                check("%s/%s: 有耗时" % (name, t.filename), t.elapsed > 0)
            elif t.status == Status.SKIPPED:
                check("%s/%s: 跳过不产出文件" % (name, t.filename),
                      t.out_size == 0)
                check("%s/%s: 跳过有说明" % (name, t.filename), bool(t.note))
            elif t.status == Status.FAILED:
                # 报告里"失败"那一栏靠 stage/detail 才有内容
                check("%s/%s: 失败有阶段" % (name, t.filename), bool(t.stage))
                check("%s/%s: 失败有详情路径" % (name, t.filename),
                      bool(t.detail))
                check("%s/%s: 失败不产出文件" % (name, t.filename),
                      t.out_size == 0)

    print("\n[4] 安装 / 重复安装 / 清除")
    class _E:
        def __init__(self):
            self.jobs = []

    e = _E()
    n = debugtools.install(e)
    check("装上 n 条", n == len(jobs) and len(e.jobs) == n, len(e.jobs))
    debugtools.install(e)
    check("连装两次不翻倍", len(e.jobs) == n, len(e.jobs))
    got = debugtools.clear(e)
    check("清除后归零", len(e.jobs) == 0 and got == n, got)

    print("\n[5] 不得动真实任务")
    e2 = _E()

    class _Real:
        path = os.path.join("G:", "真实素材", "目录")

    real = _Real()
    e2.jobs.append(real)
    debugtools.install(e2)
    check("真任务还在", real in e2.jobs)
    debugtools.clear(e2)
    check("清除后真任务仍保留", real in e2.jobs, len(e2.jobs))

    print("\n[6] 关掉开关后不该被调用")
    # enabled() 是唯一入口判断，后端三个方法都会先查它
    bridge_src = open(os.path.join(ROOT, "vidslim", "bridge.py"),
                      encoding="utf-8").read()
    check("后端方法都检查 enabled()",
          bridge_src.count("debugtools.enabled()") >= 3,
          bridge_src.count("debugtools.enabled()"))

    print("\n" + "=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""纯引擎级复现：两个路径并发入队扫描，看是否有一个卡住。"""
import os
import shutil
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vidslim import engine  # noqa: E402

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_epar")
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def main():
    if os.path.isdir(BASE):
        shutil.rmtree(BASE, ignore_errors=True)
    os.makedirs(BASE, exist_ok=True)

    srcs = [f for f in sorted(os.listdir(FIX)) if f.startswith("f_")][:3]
    dirs = []
    for tag in ("A", "B"):
        p = os.path.join(BASE, tag)
        os.makedirs(p, exist_ok=True)
        for n in srcs:
            shutil.copy(os.path.join(FIX, n), os.path.join(p, n))
        dirs.append(p)

    # 临时缓存/状态：避免把用户的 cache.json / state.json 当成测试垃圾场
    _tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_epar")
    os.makedirs(_tmp, exist_ok=True)
    eng = engine.Engine(
        sample_cache=__import__("vidslim.cache", fromlist=["x"]).SampleCache(
            os.path.join(_tmp, "cache.json")),
        state=__import__("vidslim.cache", fromlist=["x"]).TaskState(
            os.path.join(_tmp, "state.json")),
        rule_store=__import__("vidslim.presets", fromlist=["x"]).RuleStore(
            os.path.join(_tmp, "rules.json")))
    jobs = [eng.add_folder(p) for p in dirs]
    t0 = time.time()
    eng.enqueue_scan([jobs[0]])
    time.sleep(0.05)
    eng.enqueue_scan([jobs[1]])

    deadline = time.time() + 120
    while time.time() < deadline:
        time.sleep(0.2)
        if all(j.status in ("ready", "error", "new") for j in jobs):
            break

    print(f"耗时 {time.time()-t0:.1f}s")
    for j in jobs:
        print(f"  {os.path.basename(j.path)}: status={j.status:<9} "
              f"files={j.total_files} coarse={j.coarse_count} "
              f"sample={j.sample_count} stage={j.scan_stage!r} "
              f"error={j.error}")
    ok = all(j.status == "ready" for j in jobs)
    print("结果：", "✓ 都扫完" if ok else "✗ 有路径未完成")
    shutil.rmtree(BASE, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

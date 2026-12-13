"""耗时与运行指标持久化（2026-12-13 用户要求）。

"耗时和运行指标都需要持久化，这是报告的一部分，大家看报告主要就是想知道
压缩时是什么样子，只放在内存里意义不大。"

改动三处：
1. state.json 的 completed 每条加 elapsed（逐文件耗时）
2. state.json 新增 batches 段（批次级：耗时 + 硬件峰值/谷值/平均）
3. 报告读取端优先用批次记录，老数据退回 completed 聚合

用户拍板的三个口径：
· 同路径重跑都保留（batch_id = 路径|起跑时刻，用时间区分）
· 指标只算有效编码时段（elapsed_seconds 已排除暂停）
· 上限 200 条，超出滚掉最旧的
"""
import io
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def main():
    from vidslim import cache

    print("[1] 数据结构")
    tmp = tempfile.mkdtemp(prefix="vidslim_persist_")
    try:
        sp = os.path.join(tmp, "state.json")
        st = cache.TaskState(path=sp)
        check("有 batches 字段", hasattr(st, "batches"))
        check("初始为空", st.batches == {})
        check("上限是 200", cache.TaskState.MAX_BATCHES == 200)

        print("\n[2] 逐文件耗时")
        st.mark_done(os.path.join(tmp, "a.mp4"), "encoded",
                     src_size=100, out_size=40, elapsed=45.5)
        st.mark_done(os.path.join(tmp, "b.mp4"), "skipped",
                     src_size=100, elapsed=0)
        recs = st.completed
        check("encoded 记了耗时",
              recs[os.path.join(tmp, "a.mp4")]["elapsed"] == 45.5)
        check("skipped 耗时是 0",
              recs[os.path.join(tmp, "b.mp4")]["elapsed"] == 0)

        print("\n[3] 批次记录")
        hw = {"enc": {"min": 12, "max": 61, "avg": 47, "n": 100},
              "io": {"min": 8.4, "max": 142.7, "avg": 73.2, "n": 100},
              "speed": None}
        bid = st.mark_batch(path=os.path.join(tmp, "videos"),
                            started_at="2026-12-13 05:00:00",
                            elapsed=1284.5, files=101, hw=hw,
                            ok=64, skip=37, err=0)
        check("batch_id 含路径和时刻", "|" in bid and "2026-12-13" in bid)
        check("写进 batches", bid in st.batches)
        b = st.batches[bid]
        check("存了 elapsed", b["elapsed"] == 1284.5)
        check("存了 hw", b["hw"]["enc"]["max"] == 61)
        check("存了计数", (b["ok"], b["skip"], b["err"]) == (64, 37, 0))

        print("\n[4] 同路径重跑 = 两条记录（用户要的）")
        bid2 = st.mark_batch(path=os.path.join(tmp, "videos"),
                             started_at="2026-12-13 09:00:00",
                             elapsed=600.0, files=101, hw=hw, ok=70, skip=31)
        check("两条不同 batch_id", bid != bid2)
        check("batches 有 2 条", len(st.batches) == 2, len(st.batches))

        print("\n[5] 重启后还在（核心诉求）")
        st.save()
        st2 = cache.TaskState(path=sp)
        check("batches 恢复", len(st2.batches) == 2, len(st2.batches))
        check("耗时恢复",
              st2.batches[bid]["elapsed"] == 1284.5)
        check("指标恢复",
              st2.batches[bid]["hw"]["enc"]["avg"] == 47)
        check("逐文件耗时恢复",
              st2.completed[os.path.join(tmp, "a.mp4")]["elapsed"] == 45.5)
        lst = st2.batch_list()
        check("列表按时间倒序", lst[0]["when"] == "2026-12-13 09:00:00",
              lst[0]["when"] if lst else "")

        print("\n[6] 上限滚动")
        st3 = cache.TaskState(path=os.path.join(tmp, "s3.json"))
        for i in range(210):
            st3.mark_batch(path=os.path.join(tmp, "p%d" % (i % 5)),
                           started_at="2026-12-%02d %02d:00:00"
                                        % (1 + i // 24, i % 24),
                           elapsed=10.0, files=1,
                           hw={"enc": None, "io": None, "speed": None})
        check("不超过 200", len(st3.batches) <= 200, len(st3.batches))
        check("滚掉的是最旧的",
              min(v["when"] for v in st3.batches.values())
              > "2026-12-01 00:00:00")

        print("\n[7] 代码接线")
        eng = io.open(os.path.join(ROOT, "vidslim", "engine.py"),
                      encoding="utf-8").read()
        brp = io.open(os.path.join(ROOT, "vidslim", "bridge.py"),
                      encoding="utf-8").read()
        check("engine 持有 hw_stats", "self.hw_stats = hwstats.HwStats()" in eng)
        check("批次开始清零", "self.hw_stats.start()" in eng)
        check("批次收尾落盘", "_persist_batch(finished_paths)" in eng)
        check("mark_done 传耗时", "elapsed=(task.elapsed" in eng)
        check("bridge 转发 hw_stats", "def hw_stats(self)" in brp)
        check("ghost 优先用 batches", "self.engine.state.batch_list()" in brp)
        check("报告按批次取指标", "_hw_for_path(path, task_id)" in brp)

        print("\n[8] 前端传批次 id")
        app = io.open(os.path.join(ROOT, "vidslim", "web", "app.js"),
                      encoding="utf-8").read()
        check("openReport 传 taskId", "p.ghost ? p.id : ''" in app)
        check("耗时列读后端值", "${f.elapsed || '—'}" in app)

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

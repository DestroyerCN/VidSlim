"""读坏存档不能静默覆盖（2026-12-13 真丢过数据）。

事故：`_read_json` 读失败返回 None → `_load()` 当"没有历史" → 内存变空 →
下一次 save() 用空对象覆盖原文件。一次读取失败 = 永久丢全部记录。

修法：`_quarantine_broken()` 先把读不了的文件改名留档，再当空状态继续。
"""
import io
import json
import os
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

    tmp = tempfile.mkdtemp(prefix="vidslim_quar_")
    try:
        print("[1] 损坏的 state.json 会被留档，不会被覆盖")
        p = os.path.join(tmp, "state.json")
        # 写一个半截的 JSON（模拟写到一半被 taskkill）
        io.open(p, "w", encoding="utf-8").write('{"version": 1, "complete')

        st = cache.TaskState(path=p)
        check("内存是空的", st.completed == {})
        # 关键：原文件不能还在那儿等被覆盖
        check("原文件已被改名", not os.path.exists(p))
        kept = [n for n in os.listdir(tmp) if n.startswith("state.json.broken-")]
        check("留档文件存在", len(kept) == 1, os.listdir(tmp))
        if kept:
            body = io.open(os.path.join(tmp, kept[0]), encoding="utf-8").read()
            check("留档内容完整保留", body == '{"version": 1, "complete')

        print("\n[2] 之后正常写入不受影响")
        st.mark_done(os.path.join(tmp, "x.mp4"), "encoded", elapsed=5)
        st.save()
        check("新文件写出来了", os.path.exists(p))
        st2 = cache.TaskState(path=p)
        check("新文件可读", len(st2.completed) == 1)

        print("\n[3] 空文件也走留档")
        p2 = os.path.join(tmp, "empty.json")
        io.open(p2, "w", encoding="utf-8").write("")
        cache.TaskState(path=p2)
        kept2 = [n for n in os.listdir(tmp) if n.startswith("empty.json.broken-")]
        check("空文件被留档", len(kept2) == 1)

        print("\n[4] 本来就不存在时不产生留档")
        before = len(os.listdir(tmp))
        cache.TaskState(path=os.path.join(tmp, "brand_new.json"))
        after = [n for n in os.listdir(tmp) if n.startswith("brand_new.json.broken")]
        check("没有多余留档", len(after) == 0)

        print("\n[5] 正常文件不受影响")
        p3 = os.path.join(tmp, "good.json")
        io.open(p3, "w", encoding="utf-8").write(json.dumps({
            "version": cache.STATE_VERSION,
            "completed": {r"G:\a\x.mp4": {"action": "encoded", "elapsed": 3}},
        }))
        st3 = cache.TaskState(path=p3)
        check("正常读出", len(st3.completed) == 1)
        check("原文件还在", os.path.exists(p3))
        check("没产生留档",
              not [n for n in os.listdir(tmp) if n.startswith("good.json.broken")])

        print("\n[6] 采样缓存同样有保护")
        cp = os.path.join(tmp, "cache.json")
        io.open(cp, "w", encoding="utf-8").write("not json at all")
        cache.SampleCache(path=cp)
        kept3 = [n for n in os.listdir(tmp) if n.startswith("cache.json.broken-")]
        check("cache.json 也留档", len(kept3) == 1)

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

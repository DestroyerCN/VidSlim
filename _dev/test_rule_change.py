"""改参数后必须重压 —— 不能沿用上次"已完成"的结论。

2026-12-11 用户报：CQ 从 34 调到 51，重新加进队列，三条全判跳过。
根因是 engine._build_tasks 里只管 is_done()（记录在不在/产物在不在），
完全不看 rule_sig。而 _collect_reusable_outputs 那边的复用判断是看的
—— 两套口径，后者否掉的又被前者判成完成。
"""
import io
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vidslim import presets  # noqa: E402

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
    enc = "hevc"
    r34 = presets.Rule(id="a", name="CQ34", encoder=enc,
                       quality="custom", custom_cq_hevc=34)
    r51 = presets.Rule(id="b", name="CQ51", encoder=enc,
                       quality="custom", custom_cq_hevc=51)

    print("[1] 指纹必须随 CQ 变")
    check("CQ34 的 cq() = 34", r34.cq(enc) == 34, r34.cq(enc))
    check("CQ51 的 cq() = 51", r51.cq(enc) == 51, r51.cq(enc))
    check("两者指纹不同", r34.signature(enc) != r51.signature(enc))

    print("\n[2] is_done 本身不该管参数（职责单一）")
    from vidslim import cache
    tmp = tempfile.mkdtemp(prefix="cq_")
    out = os.path.join(tmp, "a.mp4")
    open(out, "wb").write(b"x" * 100)
    sp = os.path.join(tmp, "state.json")
    import json
    json.dump({"version": 1, "folders": [], "completed": {
        r"G:\fake\a.mp4": {"action": "encoded", "out": out,
                           "src_size": 1000, "out_size": 400,
                           "rule_sig": r34.signature(enc),
                           "when": "2026-12-11 20:00:00"}}},
        io.open(sp, "w", encoding="utf-8"), ensure_ascii=False)
    st = cache.TaskState(sp)
    src = r"G:\fake\a.mp4"
    # is_done 只回答"产物还在不在"，参数该由调用方比 —— 保持这个分工
    check("is_done 对处理过的文件返回 True", st.is_done(src) is True)

    print("\n[3] 调用方必须拿指纹再比一次")
    eng = io.open(os.path.join(ROOT, "vidslim", "engine.py"),
                  encoding="utf-8").read()
    # 找 "is_done(task.src_path)" 那段的上下文
    i = eng.find("if self.state.is_done(task.src_path):")
    check("找到 is_done 的判定分支", i > 0)
    seg = eng[i:i + 1400]
    check("分支里算了 cur_sig", "cur_sig" in seg)
    check("分支里取了 old_sig", "old_sig" in seg)
    check("参数不同时不判完成", "old_sig != cur_sig" in seg)
    # 关键的回归点：不能再用 continue 直接跳过（那样什么都不会重压）
    check("参数变化时落回正常流程（不是 continue）",
          "continue            # 落到后面" not in seg)

    print("\n[4] 两处复用判断口径一致")
    check("_collect_reusable_outputs 也比指纹",
          "old_sig != cur_sig" in eng)
    # 两处都用了同一种表达
    check("两处都用 rule.signature(self.encoder)",
          eng.count("job.rule.signature(self.encoder)") >= 2,
          eng.count("job.rule.signature(self.encoder)"))

    print("\n[5] 老记录（没有 rule_sig）不能触发重压")
    # 加字段之前的老记录 rule_sig 是空串。如果把它当成"参数变了"，
    # 老用户的历史成果会全部作废、整个库重压一遍 —— 那比不重压更糟。
    # 只有**两边都有指纹且不一致**才算参数变了。
    eng2 = eng[i:i + 1600]
    check("空指纹不算参数变化",
          "bool(cur_sig and old_sig and old_sig != cur_sig)" in eng2,
          "应为三方与：cur_sig and old_sig and old_sig != cur_sig")

    print()
    print("=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

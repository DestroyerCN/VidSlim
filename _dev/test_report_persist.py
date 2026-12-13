"""报告不持久化：重启后报告页空白（2026-12-13 用户报）。

现象：凌晨压完 101 个文件全部成功，白天打开报告页什么都没有。

根因：报告列表只列 `engine.jobs`（内存对象，重启即空），
而报告数据在 state.json 的 completed 里（持久）。
详情页其实早就兼容了——`report_rows` 找不到 job 会退回 `_report_from_state`，
但**列表页没有入口可点**，所以看起来就是"报告没了"。

修法：snapshot() 里补一层 `_ghost_jobs` —— 有完成记录、引擎里没有的路径，
按目录聚合成只读行（ghost=True），只用于打开报告，不参与勾选/开始。
"""
import io
import os
import re
import sys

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
    from vidslim import bridge as B

    brp = io.open(os.path.join(ROOT, "vidslim", "bridge.py"),
                  encoding="utf-8").read()
    app = io.open(os.path.join(ROOT, "vidslim", "web", "app.js"),
                  encoding="utf-8").read()
    brj = io.open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
                  encoding="utf-8").read()

    print("[1] 修复点存在")
    check("有 _ghost_jobs", "def _ghost_jobs" in brp)
    check("snapshot 里调用", "self._ghost_jobs(jobs, raw)" in brp)
    # 详情页入口早就兼容了，别改坏。
    # 2026-12-13 起多传一个 task_id（批次 id），同路径多批次才能分开看。
    check("report_rows 仍有 state 兜底",
          "_report_from_state(path, task_id)" in brp)

    print("\n[2] 行为：只读行按目录聚合")
    import json

    state_path = os.path.join(ROOT, "logs", "state.json")
    if not os.path.exists(state_path):
        print("  （跳过：这台机器没有 state.json）")
    else:
        data = json.load(io.open(state_path, encoding="utf-8"))
        completed = data.get("completed") or {}

        class FakeState:
            pass

        st = FakeState()
        st.completed = completed

        class FakeEngine:
            pass

        eng = FakeEngine()
        eng.state = st

        class Fake:
            pass

        fake = Fake()
        fake.engine = eng
        fn = B.Bridge._ghost_jobs.__get__(fake, Fake)

        out = fn([], {})
        real_dirs = {os.path.dirname(s) for s in completed}
        check("列出了历史路径", len(out) == len(real_dirs),
              "%d vs %d" % (len(out), len(real_dirs)))
        if out:
            j = out[0]
            check("标记 ghost", j.get("ghost") is True)
            check("id 用路径（点进去能取报告）", j.get("id") == j.get("path"))
            check("不带文件明细（省带宽）", j.get("files") == [])
            check("有统计计数", "ok_count" in j and "skip_count2" in j
                  and "err_count" in j)
            check("有时间", bool(j.get("last_done_at")))
            check("三项计数之和 = 总数",
                  (j["ok_count"] + j["skip_count2"] + j["err_count"])
                  == j["total"],
                  "%d+%d+%d vs %d" % (j["ok_count"], j["skip_count2"],
                                      j["err_count"], j["total"]))
            # 只读：不能被当成可执行任务
            check("checked=False", j.get("checked") is False)
            check("active=0", j.get("active") == 0)

            # 去重：引擎里已有同路径时不再列
            one = fn([{"path": out[0]["path"]}], {})
            check("已有同路径不重复列", len(one) == len(out) - 1,
                  "%d vs %d" % (len(one), len(out) - 1))

    print("\n[3] 前端透传与渲染")
    check("DATA 透传 ghost", "ghost: !!j.ghost" in brj)
    check("DATA 透传计数", "ok_count: j.ok_count" in brj)
    # 列表页计数要分两条路：真 job 数 files，ghost 用后端给好的数
    check("列表页按 ghost 分流计数", "if(p.ghost)" in app)
    check("文件数按 ghost 分流",
          "p.ghost ? (p.total || 0) : p.files.length" in app)

    print("\n[4] 空状态判断不能把 ghost 挡在外面")
    # 踩过的坑：hasAnyDone 只看 p.files，而 ghost 的 files 是空数组，
    # 于是界面直接走"当前没有报告"，根本渲染不到下面 —— 后端明明造了行。
    m = re.search(r"const hasAnyDone = [^;]+;", app, re.S)
    has_any = m.group(0) if m else ""
    check("hasAnyDone 存在", bool(has_any))
    check("ghost 行也算'有东西可看'", "p.ghost" in has_any)
    check("ghost 用 total 判断", "p.total" in has_any)
    # 详情页计数也别对 ghost 显示 0
    check("详情页计数按 ghost 分流",
          "if(p.ghost)" in app[app.find("function _openReportInner"):
                              app.find("function _openReportInner") + 2000])
    check("详情页总数按 ghost 分流", "const totalFiles = p.ghost" in app)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

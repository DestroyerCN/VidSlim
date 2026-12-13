"""清理已完成任务（2026-12-13 用户要求）。

"已完成且已经确认了，对用户来说意义就不大了，他清理可能会想都清掉，
这里需要一个明确的二次确认……给一个勾选，同时清理相关处理报告，默认不勾选。"

要点：
· 只删 state == DONE 的，正在跑 / 待执行 / 失败的一条都不碰
· 勾选才连报告一起清；默认不勾
· 勾了要先弹二次确认（不可逆）
· 不能误删同路径下的待执行任务
"""
import io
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
    from vidslim import cache, jobstore

    print("[1] jobstore：只删已完成")
    tmp = tempfile.mkdtemp(prefix="vidslim_cleardone_")
    try:
        store = jobstore.JobStore(path=os.path.join(tmp, "q.json"))
        t1 = jobstore.QueueTask(id="a", path=r"G:\x\one", state=jobstore.DONE)
        t2 = jobstore.QueueTask(id="b", path=r"G:\x\two", state=jobstore.DONE)
        t3 = jobstore.QueueTask(id="c", path=r"G:\x\three",
                                state=jobstore.PENDING)
        t4 = jobstore.QueueTask(id="d", path=r"G:\x\four",
                                state=jobstore.RUNNING)
        store.tasks = [t1, t2, t3, t4]

        check("done_tasks 只数已完成", len(store.done_tasks()) == 2)
        gone = store.remove_done()
        check("删掉 2 条", len(gone) == 2, len(gone))
        left = {t.id for t in store.tasks}
        check("待执行还在", "c" in left)
        check("跑中的还在", "d" in left)
        check("已完成都没了", not ({"a", "b"} & left))

        print("\n[2] cache：只清指定路径的记录")
        st = cache.TaskState(path=os.path.join(tmp, "state.json"))
        st.mark_done(r"G:\x\one\a.mp4", "encoded", elapsed=10)
        st.mark_done(r"G:\x\one\b.mp4", "encoded", elapsed=10)
        st.mark_done(r"G:\x\two\c.mp4", "encoded", elapsed=10)
        st.mark_batch(r"G:\x\one", "2026-12-13 01:00:00", 100, 2,
                      {"enc": None})
        st.mark_batch(r"G:\x\two", "2026-12-13 02:00:00", 100, 1,
                      {"enc": None})

        # 只清 one，two 必须留着
        n = st.forget_paths([r"G:\x\one"])
        check("清掉 2 个文件记录", n["files"] == 2, n)
        check("清掉 1 个批次", n["batches"] == 1, n)
        check("别的路径记录还在",
              r"G:\x\two\c.mp4" in st.completed)
        check("别的路径批次还在", len(st.batches) == 1, len(st.batches))

        print("\n[3] 前端：按钮 + 二次确认 + 默认不勾")
        body = io.open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                       encoding="utf-8").read()
        qjs = io.open(os.path.join(ROOT, "vidslim", "web", "queue.js"),
                      encoding="utf-8").read()
        brj = io.open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
                      encoding="utf-8").read()
        css = io.open(os.path.join(ROOT, "vidslim", "web", "style.css"),
                      encoding="utf-8").read()

        check("有清理按钮", 'id="qtab-clear-done"' in body)
        check("有确认框", 'id="clear-done-modal"' in body)
        check("有勾选框", 'id="clear-done-reports"' in body)
        # 默认不勾是硬要求：勾了就真删报告
        check("勾选框没有 checked",
              'id="clear-done-reports" checked' not in body)
        check("打开时强制置 false", "cb.checked = false" in qjs)
        # 文案要写清"无法找回"
        check("文案提无法找回", "无法找回" in body or "clear_done.body" in body)

        check("按钮只在已完成页签显示", "state.tab === 'done'" in qjs)
        check("没有已完成任务就不显示", "state.stats.done > 0" in qjs)
        check("调 clearCompleted", "VSACT.clearCompleted(withReports)" in qjs)
        check("VSACT 有 clearCompleted", "clearCompleted: function" in brj)

        print("\n[4] 后端接线")
        brp = io.open(os.path.join(ROOT, "vidslim", "bridge.py"),
                      encoding="utf-8").read()
        eng = io.open(os.path.join(ROOT, "vidslim", "engine.py"),
                      encoding="utf-8").read()
        scripts = io.open(os.path.join(ROOT, "vidslim", "jobstore.py"),
                          encoding="utf-8").read()
        check("有 clear_completed 接口", "def clear_completed(self" in brp)
        check("用 remove_done", "store.remove_done()" in brp)
        check("with_reports 才清报告", "if with_reports and paths" in brp)
        # 关键：不能用 remove_folder，它会按路径清掉所有同名 job
        seg = brp[brp.find("def clear_completed"):
                  brp.find("def clear_data")]
        check("不用 remove_folder（会误删待执行）",
              "remove_folder" not in seg.replace("remove_folder ——", "")
              .replace("用 remove_folder", ""))
        check("用 drop_job 精确摘一条", "self.engine.drop_job(t.path)" in seg)
        check("engine 有 drop_job", "def drop_job(self" in eng)
        check("jobstore 有 remove_done", "def remove_done(self" in scripts)

        print("\n[5] 文案四语言齐全")
        from vidslim import i18n
        for k in ("web.queue.clear_done", "clear_done.title",
                  "clear_done.body", "clear_done.with_reports",
                  "clear_done.confirm", "clear_done.done",
                  "clear_done.done_with_reports", "clear_done.failed"):
            for lang in i18n.LANGUAGES:
                v = i18n.t(k, lang=lang)
                if not v or v == k:
                    check("%s %s" % (lang, k), False, v)
                    break
            else:
                check("%s 四语言齐全" % k, True)

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

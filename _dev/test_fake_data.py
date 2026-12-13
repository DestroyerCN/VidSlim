"""制造假数据：覆盖四个页面 + 报告落盘（2026-12-13 用户要求）。

用户原话："把假报告的显示逻辑优化一下，提升成'制造假数据'……也就是
添加路径、任务待执行、任务已完成、处理报告都进行造假，数据严格符合当前逻辑，
主要就是看前端效果，至于报告是否落盘我觉得可以落，不然可能有些逻辑跑不到，
把名字标记好是假就行。"

四处界面对应三条数据链，缺一条就有页面是空的：
  添加路径 / 待执行 / 已完成  →  job_store.tasks（队列）
  处理报告                    →  engine.state.batches（批次记录，落盘）
  任务进度                    →  engine.jobs（文件夹任务）
"""
import os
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


class FakeEngine:
    """最小可用的引擎替身：三条链各给一个容器。

    ⚠️ `TaskState()` 默认会读盘上真实的 state.json，
    所以这里用 `__new__` 造一个**空白**对象 —— 否则测试结果会被
    用户机器上已有的记录影响（2026-12-13 踩过：用户实测留下的 5 条
    假批次让"应该 6 条"的断言变成了 11 条）。
    """

    def __init__(self):
        import threading
        from vidslim.jobstore import JobStore
        from vidslim.cache import TaskState
        self.jobs = []
        self.job_store = JobStore.__new__(JobStore)
        self.job_store.tasks = []
        self.job_store.drafts = []
        st = TaskState.__new__(TaskState)
        st.completed = {}
        st.batches = {}
        st.folders = []
        st.window_pos = None
        st.paused = False
        st._dirty = False
        st._lock = threading.RLock()
        self.state = st


def main():
    from vidslim import debugtools
    from vidslim.engine import Status

    eng = FakeEngine()
    n = debugtools.install(eng)

    print("[1] 三条数据链都装了")
    check("装了文件夹任务", len(eng.jobs) > 0, len(eng.jobs))
    check("装了队列任务", len(eng.job_store.tasks) > 0,
          len(eng.job_store.tasks))
    check("写了批次记录（报告落盘）", len(eng.state.batches) > 0,
          len(eng.state.batches))
    check("返回值和文件夹任务数一致", n == len(eng.jobs), (n, len(eng.jobs)))

    print("\n[2] 三个页面的状态都覆盖到了")
    states = {t.state for t in eng.job_store.tasks}
    check("有待执行（任务待执行页）", "pending" in states, states)
    check("有已完成（任务已完成页）", "done" in states, states)
    checked = {t.checked for t in eng.job_store.tasks}
    check("有未勾选的（等待排队样式）", False in checked, checked)

    print("\n[3] 名字带【假】标记（用户要求）")
    names = []
    for j in eng.jobs:
        names.extend(os.path.basename(t.src_path) for t in j.tasks)
    check("文件名带【假】", all("【假】" in x for x in names), names[:2])
    check("路径在 FAKE_ROOT 下",
          all(j.path.startswith(debugtools.FAKE_ROOT) for j in eng.jobs))
    check("队列路径也在 FAKE_ROOT 下",
          all(t.path.startswith(debugtools.FAKE_ROOT)
              for t in eng.job_store.tasks))

    print("\n[4] 批次记录可识别为假")
    fakes = [v for v in eng.state.batches.values() if v.get("fake")]
    check("全部带 fake 标记", len(fakes) == len(eng.state.batches),
          (len(fakes), len(eng.state.batches)))
    check("带说明文字", all(v.get("note") for v in fakes))
    rec = fakes[0]
    for key in ("path", "when", "elapsed", "files", "ok", "skip", "err", "hw"):
        check("记录有 %s" % key, key in rec, list(rec))
    check("ok+skip+err 不超过 files",
          all(v["ok"] + v["skip"] + v["err"] <= v["files"] for v in fakes),
          [(v["ok"], v["skip"], v["err"], v["files"]) for v in fakes])
    check("硬件指标有值", bool(fakes[0].get("hw").get("enc")))

    print("\n[5] 队列数据符合逻辑")
    for t in eng.job_store.tasks:
        tag = os.path.basename(str(t.path).replace("\\", "/"))
        check("%s: skip<=files" % tag, t.skip_count <= t.file_count,
              (t.skip_count, t.file_count))
        check("%s: done<=files" % tag, t.done_count <= t.file_count,
              (t.done_count, t.file_count))
        check("%s: 预计节省<总量" % tag, t.est_saved_bytes < t.total_bytes,
              (t.est_saved_bytes, t.total_bytes))
        # 已完成的任务 done_count 应该等于文件数（全跑完了）
        if t.state == "done":
            check("%s: 已完成则 done=files" % tag,
                  t.done_count == t.file_count,
                  (t.done_count, t.file_count))
        if t.state == "pending":
            check("%s: 待执行则 done=0" % tag, t.done_count == 0,
                  t.done_count)

    print("\n[6] 文件夹任务符合逻辑（原有约束仍成立）")
    for j in eng.jobs:
        done = sum(1 for x in j.tasks
                   if x.status in (Status.DONE, Status.SKIPPED))
        check("%s: processed=已完成数" % os.path.basename(j.path),
              j.processed == done, (j.processed, done))
        for x in j.tasks:
            if x.status == Status.DONE:
                check("体积变小", x.out_size < x.src_size,
                      (x.out_size, x.src_size))
            if x.status == Status.FAILED:
                check("失败有 stage/error", bool(x.stage and x.error))

    print("\n[7] 重复安装不翻倍，清理干净")
    debugtools.install(eng)
    check("文件夹任务没翻倍", len(eng.jobs) == n, len(eng.jobs))
    check("队列没翻倍",
          len(eng.job_store.tasks) == len(debugtools._make_queue_tasks()),
          len(eng.job_store.tasks))
    check("批次没翻倍", len(eng.state.batches) <= 5, len(eng.state.batches))

    debugtools.clear(eng)
    check("清理后文件夹为空", len(eng.jobs) == 0, len(eng.jobs))
    check("清理后队列为空", len(eng.job_store.tasks) == 0)
    check("清理后批次为空", len(eng.state.batches) == 0,
          len(eng.state.batches))

    print("\n[8] 不动真实数据")
    eng2 = FakeEngine()
    # 塞一条"真实"任务
    from vidslim.engine import FolderJob, FileTask
    real_job = FolderJob(path=r"D:\真实素材\某主题")
    real_job.tasks.append(FileTask(
        src_path=r"D:\真实素材\某主题\a.mp4",
        folder=r"D:\真实素材\某主题",
        out_dir=r"D:\真实素材\某主题\vsOutput"))
    eng2.jobs.append(real_job)
    # 再塞一条真实**落盘记录**（没有 fake 标记）—— 这是最容易误删的地方
    eng2.state.mark_batch(r"D:\真实素材\某主题", "2026-12-13 10:00:00",
                          elapsed=300.0, files=10, hw={},
                          ok=8, skip=2, err=0)
    real_before = len(eng2.state.batches)

    debugtools.install(eng2)
    check("造假后真实任务还在", real_job in eng2.jobs)
    check("造假后真实批次还在（含假的共 %d 条）"
          % (real_before + 5), len(eng2.state.batches) == real_before + 5,
          len(eng2.state.batches))

    debugtools.clear(eng2)
    check("清理后真实任务仍在", real_job in eng2.jobs,
          len(eng2.jobs))
    check("清理后只剩假任务以外的那 1 条", len(eng2.jobs) == 1,
          len(eng2.jobs))
    check("清理后真实批次仍在", len(eng2.state.batches) == real_before,
          len(eng2.state.batches))
    left = [v.get("path") for v in eng2.state.batches.values()]
    check("留下的是真实路径", all("真实素材" in str(p) for p in left), left)

    print("\n[8b] 清理判据：落盘记录用 fake 标记")
    # 落盘时 mark_batch 会做 abspath，路径已非原样；
    # fake 标记是自己打的，不依赖路径处理，才是可靠判据
    dt_src = open(os.path.join(ROOT, "vidslim", "debugtools.py"),
                  encoding="utf-8").read()
    seg_r = dt_src[dt_src.find("def _remove"):]
    seg_r = seg_r[:seg_r.find("def clear")]
    check("批次按 fake 清理", 'v.get("fake")' in seg_r, seg_r[:200])
    check("jobs 按路径前缀清理", "startswith(FAKE_ROOT)" in seg_r)

    print("\n[9] 队列不落盘（避免误触执行）")
    dt = open(os.path.join(ROOT, "vidslim", "debugtools.py"),
              encoding="utf-8").read()
    seg = dt[dt.find("def install"):dt.find("def _write_batches")]
    check("install 没有调 store.save()", "store.save()" not in seg)
    check("注释说明了为什么不落盘", "queue.json" in seg)

    print("\n[10] 清理入口：两条路都能清（用户 2026-12-13 要求）")
    # 路线一：点「清除假数据」→ debugtools.clear
    # 路线二：清「处理进度」→ clear_data(['state'])，假数据一并清掉
    from vidslim import engine as EM

    # 前缀常量两边必须一致，否则 engine 认不出 debugtools 造的假任务
    eng_py = open(os.path.join(ROOT, "vidslim", "engine.py"),
                  encoding="utf-8").read()
    check("engine 认识假路径前缀",
          debugtools.FAKE_ROOT in eng_py,
          "engine.py 里应出现 %r" % debugtools.FAKE_ROOT)

    # 路线二的核心：_drop_fake_jobs 不能碰真实任务
    e3 = FakeEngine()
    from vidslim.engine import FolderJob as FJ
    keep = FJ(path=r"D:\真实素材\甲")
    e3.jobs.append(keep)
    debugtools.install(e3)
    dropped = EM._drop_fake_jobs(e3)
    check("_drop_fake_jobs 摘到假任务", dropped > 0, dropped)
    check("_drop_fake_jobs 保留真实任务", keep in e3.jobs, len(e3.jobs))
    check("_drop_fake_jobs 后只剩真实的", len(e3.jobs) == 1, len(e3.jobs))
    check("_drop_fake_jobs 也清队列", len(e3.job_store.tasks) == 0,
          len(e3.job_store.tasks))

    print("\n[10b] 清进度时不会把假任务当成真实路径重扫")
    # reload_after_clear 会遍历 self.jobs 入队扫描。假任务的路径不存在，
    # 不清掉就会白跑一轮扫描并报"路径不存在"。
    eng_src = eng_py[eng_py.find("def reload_after_clear"):
                     eng_py.find("def _drop_fake_jobs")]
    i_drop = eng_src.find("_drop_fake_jobs")
    i_snap = eng_src.find("folders = list(self.jobs)")
    check("先摘假任务再取快照", 0 < i_drop < i_snap,
          "drop=%d snapshot=%d" % (i_drop, i_snap))

    print("\n[10c] clear_data 会连带清理")
    br_py = open(os.path.join(ROOT, "vidslim", "bridge.py"),
                 encoding="utf-8").read()
    seg_cd = br_py[br_py.find("def clear_data"):
                   br_py.find("def win_minimize")]
    check("清 state 时摘假数据",
          '"state" in (kinds or [])' in seg_cd, seg_cd[:200])
    check("调了 _drop_fake_jobs", "_drop_fake_jobs" in seg_cd)
    check("回报清了几个假数据", '"fake": fake' in seg_cd)

    print("\n[11] 调试工具藏在包里（用户 2026-12-13 改定的方案）")
    # 方案变更：不再"打包移除"，改为"代码在包里但默认隐藏，
    # 靠手势解锁"。所以 config 恒为 True，显隐由前端控制。
    cfg_py = open(os.path.join(ROOT, "vidslim", "config.py"),
                  encoding="utf-8").read()
    check("config 恒为 True", "\nDEBUG_TOOLS = True" in cfg_py)
    check("注释说明靠手势隐藏", "手势" in cfg_py)
    # 不能再按 frozen 关掉，否则前端拿不到许可位，手势解不开。
    # 只查 DEBUG_TOOLS 那一行附近，别误伤文件里别的 frozen 用途（第 22 行）
    # 只看那一行的**代码本身**，不查注释（注释里说明"为什么不按 frozen"是正常的）
    line_dbg = [ln for ln in cfg_py.splitlines()
                if ln.startswith("DEBUG_TOOLS")][0]
    check("DEBUG_TOOLS 赋值不依赖 frozen",
          "frozen" not in line_dbg and "==" not in line_dbg, line_dbg)

    # 实跑确认打包态也是 True
    import subprocess
    code_frozen = ("import sys; sys.frozen = True; sys.path.insert(0, '.');"
                   "from vidslim import config; print(config.DEBUG_TOOLS)")
    r = subprocess.run([sys.executable, "-c", code_frozen],
                       capture_output=True, text=True, timeout=60, cwd=ROOT)
    check("打包态仍为 True（靠手势隐藏）",
          (r.stdout or "").strip() == "True", (r.stdout or "").strip())

    print("\n[11b] 关闭后三层都挡住")
    app_py = open(os.path.join(ROOT, "vidslim", "web", "app.js"),
                  encoding="utf-8").read()
    seg_app = app_py[app_py.find("function applyDebugToolsUI"):
                     app_py.find("function refreshDebugStatus")]
    check("前端隐藏侧栏项", "nav-debug" in seg_app)
    check("前端隐藏板块", "sec-debug" in seg_app)
    check("同时关掉采集通道", "VSDebugTap.apply" in seg_app)
    br_py2 = open(os.path.join(ROOT, "vidslim", "bridge.py"),
                  encoding="utf-8").read()
    # 后端每个 debug_ 方法都要先查 enabled()
    for fn in ("debug_make_report", "debug_clear_report"):
        seg_f = br_py2[br_py2.find("def " + fn):]
        seg_f = seg_f[:seg_f.find("def ", 10)]
        check("%s 有 enabled 守卫" % fn, "debugtools.enabled()" in seg_f)

    print("\n[11c] 界面不再向用户解释清理路径")
    # 调试工具不进发布包，它的说明不该出现在用户可见文案里
    body3 = open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                 encoding="utf-8").read()
    i3 = body3.find("制造假数据")
    seg_h = body3[i3:i3 + 900]
    check("没有「一并清掉」这类给用户的说法",
          "一并清掉" not in seg_h, seg_h[:200])
    body2 = open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                 encoding="utf-8").read()
    i2 = body2.find("制造假数据")
    seg3 = body2[i2:i2 + 1500]
    check("提到清除假数据按钮", "清除假数据" in seg3)
    # 两个按钮必须挨着（用户建议：清理按钮放在创建按钮旁边）
    print("\n[10d] 两个按钮相邻（用户建议的位置）")
    i_clear = body2.find("btn-debug-clear")
    i_make = body2.find("btn-debug-make")
    check("两个按钮相邻", 0 < i_clear < i_make and i_make - i_clear < 400,
          i_make - i_clear)
    body = open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                encoding="utf-8").read()
    i = body.find("制造假数据")
    check("有独立标题", i > 0)
    seg2 = body[i:i + 1500]
    check("标题是小节级（h3）", "<h3" in seg2, seg2[:80])
    check("说明四个页面", all(k in seg2 for k in
                              ("添加路径", "任务待执行", "任务已完成", "处理报告")),
          seg2[:200])
    check("按钮文案是「制造假数据」", "制造假数据</span>" in seg2)
    check("清理按钮同步", "清除假数据" in seg2)
    check("说明会落盘", "写入历史记录" in seg2)
    # 不能超出调试工具板块
    sec_start = body.rfind('<section class="set-sec" id="sec-debug"', 0, i)
    check("仍在调试工具板块内", sec_start > 0 and i - sec_start < 2000,
          i - sec_start if sec_start > 0 else "找不到板块起点")

    app = open(os.path.join(ROOT, "vidslim", "web", "app.js"),
               encoding="utf-8").read()
    check("状态条报三处数量",
          "个路径" in app and "条队列" in app and "份报告" in app)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

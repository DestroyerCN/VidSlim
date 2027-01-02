"""
在真实 WebView2 里跑完整流程：加文件夹 → 扫描 → 编码 → 出报告。

为什么要在真窗口里跑
--------------------
桥接层的单元测试只能证明"函数返回值对"，证明不了：
  · 界面按钮真的调到了后端
  · 快照推送能不能驱动界面重绘
  · 编码进度、报告数据能不能实时显示
这些只有把真窗口开起来、真点按钮才知道。

隔离
----
用独立的 cache.json / state.json / 输出目录（`_dev/_flowtest/`），
绝不动用户真实的 state.json —— 那是踩过的坑（跑测试把路径列表改了）。

用法：
    python _dev/flow_test.py
"""

import io
import os
import shutil
import sys
import threading
import time

sys.path.insert(0, r".")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WORK = os.path.join(HERE, "_flowtest")
IN_DIR = os.path.join(WORK, "in")
OUT_DIR = os.path.join(IN_DIR, "vsOutput")   # 引擎固定输出到输入目录下的 vsOutput

LOG = os.path.join(HERE, "_flow.log")
# 用追加模式：删日志文件会撞上环境的安全策略（safe-delete 拦截）
_log = io.open(LOG, "a", encoding="utf-8")


def p(*a):
    line = " ".join(str(x) for x in a)
    _log.write(f"[{time.strftime('%H:%M:%S')}] {line}\n")
    _log.flush()


def main() -> int:
    from vidslim import (cache as cache_mod, engine as engine_mod,
                         jobstore as jobstore_mod, presets,
                         runtime as runtime_mod, web_app)

    web_app._ensure_sta()

    # ---- 隔离环境 ----
    cache_file = os.path.join(WORK, "cache.json")
    state_file = os.path.join(WORK, "state.json")
    rules_file = os.path.join(WORK, "rules.json")
    runtime_file = os.path.join(WORK, "runtime.json")
    for f in (cache_file, state_file):
        if os.path.exists(f):
            os.remove(f)

    p("=" * 56)
    p("VidSlim 完整流程测试")
    p("=" * 56)
    p("输入目录:", IN_DIR)
    p("输出目录:", OUT_DIR)

    if not os.path.isdir(IN_DIR):
        p("[失败] 输入目录不存在，先准备素材")
        return 1
    files = [f for f in os.listdir(IN_DIR) if f.lower().endswith(".mp4")]
    p("素材:", files)
    if not files:
        p("[失败] 输入目录里没有 mp4")
        return 1

    # ---- 用隔离的存储建引擎 ----
    st = presets.RuleStore(rules_file)
    st.load()
    rt = runtime_mod.RuntimeStore(runtime_file)
    eng = engine_mod.Engine(
        sample_cache=cache_mod.SampleCache(cache_file),
        state=cache_mod.TaskState(state_file),
        rule_store=st,
        runtime_store=rt,
        job_store=jobstore_mod.JobStore(os.path.join(os.path.dirname(cache_file), "q.json")),
    )

    from vidslim import bridge as bridge_mod
    app = web_app.WebApp.__new__(web_app.WebApp)
    app.engine = eng
    app.bridge = bridge_mod.Bridge(eng)
    app.window = None

    win = app.create_window()
    app.window = win

    steps = {"loaded": False, "scanned": False, "encoded": False}

    def on_loaded():
        steps["loaded"] = True
        app.enable_resize()
        app.bridge.push_now()
        app.bridge.start_push()
        p("[1] 窗口已加载")

        # ---- 2. 加文件夹（直接调后端，等价于点「添加文件夹」后选目录）----
        time.sleep(1.0)
        r = app.bridge.add_folder(IN_DIR)
        p("[2] add_folder →", r)

        # ---- 3. 等扫描完成 ----
        p("[3] 等待扫描…")
        deadline = time.time() + 120
        while time.time() < deadline:
            snap = app.bridge.snapshot()
            job = snap["jobs"][0] if snap["jobs"] else None
            if job and not job["scanning"] and job["total"] > 0:
                steps["scanned"] = True
                p(f"    扫描完成：{job['total']} 个文件 "
                  f"可压缩 {job['encode']} 跳过 {job['skip']} "
                  f"时长 {job['duration']} 体积 {job['size']}")
                p(f"    预计压后 {snap['totals']['estimated']}")
                break
            time.sleep(1.0)
        if not steps["scanned"]:
            p("[失败] 扫描超时")
            _finish(win)
            return 1

        # ---- 4. 开始压缩 ----
        p("[4] 开始压缩…")
        app.bridge.set_checked([IN_DIR])
        app.bridge.start()

        deadline = time.time() + 1500        # 25 分钟上限
        last_line = ""
        while time.time() < deadline:
            snap = app.bridge.snapshot()
            pr = snap["progress"]
            job = snap["jobs"][0] if snap["jobs"] else None
            active = job["active"] if job else 0
            line = (f"done={pr['done']}/{pr['total']} pct={pr['percent']}%"
                    f" active={active} running={snap['running']}")
            if line != last_line:
                p("    " + line)
                last_line = line

            if pr["done"] >= pr["total"] and pr["total"] > 0:
                steps["encoded"] = True
                break
            if not snap["running"] and pr["done"] > 0:
                steps["encoded"] = True
                break
            time.sleep(2.0)

        # ---- 5. 报告 ----
        time.sleep(1.5)
        rep = app.bridge.report_rows(IN_DIR)
        p("[5] 报告：")
        p("    汇总:", rep.get("summary"))
        for f in (rep.get("files") or [])[:5]:
            p(f"    {f['name']}  {f['state']}  {f['size']} → "
              f"{f['out_size']}  {f['elapsed']}")
            if f.get("error"):
                p(f"      错误: {f['error'][:120]}")

        # ---- 6. 结果核对 ----
        p("[6] 输出目录内容：")
        if os.path.isdir(OUT_DIR):
            for f in sorted(os.listdir(OUT_DIR))[:10]:
                full = os.path.join(OUT_DIR, f)
                if os.path.isfile(full):
                    p(f"    {f}  {os.path.getsize(full) / 1024 / 1024:.1f} MB")
        else:
            p("    输出目录不存在")

        _finish(win)
        p("-" * 56)
        ok = all(steps.values())
        p("结论:", "全部通过" if ok else "有步骤未完成")
        p(f"  加载={steps['loaded']} 扫描={steps['scanned']} 编码={steps['encoded']}")
        return 0 if ok else 1

    def _finish(w):
        time.sleep(1.0)
        try:
            w.destroy()
        except Exception:
            pass

    win.events.loaded += lambda: threading.Thread(
        target=on_loaded, daemon=True).start()

    import webview
    threading.Thread(target=lambda: (time.sleep(1800), win.destroy()),
                     daemon=True).start()
    webview.start()
    _log.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

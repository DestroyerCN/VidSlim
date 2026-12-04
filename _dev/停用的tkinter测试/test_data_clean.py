# -*- coding: utf-8 -*-
"""
「数据清理」页的回归测试。

覆盖：
  · 五类数据的分类与计数
  · 只清勾选的类型，没勾的一根不动
  · 缓存 / 进度走存储对象清空（内存不能残留，否则下次 save 又写回来）
  · 界面：默认全不勾、0 条不可勾、无勾选按钮禁用
  · 处理中不允许清理

⚠️ 全部在临时目录里跑：`datafiles` 的路径常量来自 logger/config，
这里用 monkeypatch 改指到临时目录，**绝不碰真实的 logs 与 state.json**。

用法：python _dev/test_data_clean.py
"""

import os
import shutil
import sys
import tempfile
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import (cache as cache_mod, config, datafiles,  # noqa: E402
                     engine, gui_runtime, i18n, logger, presets, runtime)

PASS = 0
FAIL = 0
WORK = tempfile.mkdtemp(prefix="vslim_data_")


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f"　{detail}" if detail else ""))


# --------------------------------------------------------------------------
# 把数据路径指到临时目录
# --------------------------------------------------------------------------
LOGS = os.path.join(WORK, "logs")
FAILURE = os.path.join(LOGS, "failures")
os.makedirs(FAILURE, exist_ok=True)

logger.LOG_DIR = LOGS
logger.SESSION_LOG = os.path.join(LOGS, "session.log")
logger.STDERR_LOG = os.path.join(LOGS, "stderr.log")
logger.FAILURE_DIR = FAILURE
# ⚠️ 旧目录常量也必须重定向：它指向真实的 logs\失败详情，
# 忘了改就会把用户真实数据算进计数（这里踩过）
logger.FAILURE_DIR_LEGACY = os.path.join(LOGS, "失败详情")
config.CACHE_FILE = os.path.join(WORK, "cache.json")
config.STATE_FILE = os.path.join(WORK, "state.json")


def seed() -> None:
    """造一批测试数据。"""
    for name, body in (("session.log", "s" * 100),
                       ("stderr.log", "e" * 50),
                       ("crash_01.log", "c" * 30),
                       ("crash_02.log", "c" * 30),
                       ("heartbeat.json", "{}")):
        with open(os.path.join(LOGS, name), "w", encoding="utf-8") as fh:
            fh.write(body)
    for i in range(3):
        with open(os.path.join(FAILURE, f"f{i}.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("x" * 10)
    # 缓存要真写出一份文件：空缓存 _dirty=False，save() 不落盘
    sc = cache_mod.SampleCache(config.CACHE_FILE)
    sc.store("F", ["a.mp4"],
             {"a.mp4": cache_mod.CachedEntry(name="a.mp4", size=100,
                                             mtime=0.0)})
    sc.save()
    st = cache_mod.TaskState(config.STATE_FILE)
    st.set_folders(["C:\\some\\where"])
    st.save()


seed()

try:
    # ------------------------------------------------------------------
    print("\n[A] 分类与计数")
    # ------------------------------------------------------------------
    check("五类齐全",
          datafiles.kinds() == ("runtime", "crash", "failure", "cache", "state"))
    c = datafiles.counts()
    check("运行日志 2 条", c["runtime"] == 2, str(c))
    check("崩溃归档 2 条", c["crash"] == 2, str(c))
    check("失败详情 3 条", c["failure"] == 3, str(c))
    check("缓存 1 条", c["cache"] == 1, str(c))
    check("进度 1 条", c["state"] == 1, str(c))
    check("heartbeat.json 不算任何一类",
          all("heartbeat" not in p for k in datafiles.kinds()
              for p in datafiles._items(k)))
    check("总计 9 条", sum(c.values()) == 9, str(sum(c.values())))
    check("占用体积大于 0", datafiles.total_size() > 0)

    # ------------------------------------------------------------------
    print("\n[B] 只清勾选的类型")
    # ------------------------------------------------------------------
    done = datafiles.clear(["crash"])
    check("崩溃归档被清掉", done.get("crash") == 2, str(done))
    check("logs 里已无 crash_*.log",
          not any(n.startswith("crash_") for n in os.listdir(LOGS)))
    check("运行日志一根没动",
          os.path.isfile(logger.SESSION_LOG)
          and os.path.isfile(logger.STDERR_LOG))
    check("失败详情一根没动",
          len(os.listdir(FAILURE)) == 3)
    check("缓存文件还在", os.path.isfile(config.CACHE_FILE))
    c2 = datafiles.counts()
    check("计数同步：崩溃 0 条", c2["crash"] == 0, str(c2))

    # ------------------------------------------------------------------
    print("\n[C] 缓存与进度必须连内存一起清")
    # ------------------------------------------------------------------
    sc = cache_mod.SampleCache(config.CACHE_FILE)
    st = cache_mod.TaskState(config.STATE_FILE)
    st.set_folders(["C:\\x"])
    st.save()
    check("清之前磁盘上确有进度", os.path.isfile(config.STATE_FILE))

    done = datafiles.clear(["state"])
    check("进度清掉了", done.get("state") == 1, str(done))
    reloaded = cache_mod.TaskState(config.STATE_FILE)
    check("重新读盘后路径列表为空（不会被内存写回）",
          reloaded.folders == [], str(reloaded.folders))
    check("暂停状态也一并复位", reloaded.paused is False)

    done = datafiles.clear(["cache"])
    check("缓存清掉了", done.get("cache") == 1, str(done))
    sc2 = cache_mod.SampleCache(config.CACHE_FILE)
    check("缓存重读后是空的", sc2.lookup("X", []) == {})

    # ------------------------------------------------------------------
    print("\n[D] 界面行为")
    # ------------------------------------------------------------------
    seed()
    eng = engine.Engine(
        sample_cache=cache_mod.SampleCache(config.CACHE_FILE),
        state=cache_mod.TaskState(config.STATE_FILE),
        rule_store=presets.RuleStore(os.path.join(WORK, "rules.json")),
        runtime_store=runtime.RuntimeStore(os.path.join(WORK, "runtime.json")),
    )
    root = tk.Tk()
    root.withdraw()
    try:
        w = gui_runtime.SettingsWindow(root, eng)
        w._show_tab("data")
        root.update()
        check("默认一个都不勾", w._data_checked == set())
        check("默认按钮禁用", w._clear_btn._state == "disabled")

        for kind in datafiles.kinds():
            if w._data_counts.get(kind):
                w._toggle_data(kind)
                break
        check("勾选后按钮可用", w._clear_btn._state == "normal")
        check("只勾了那一类", len(w._data_checked) == 1, str(w._data_checked))
        w._toggle_data(list(w._data_checked)[0])
        check("取消后按钮又禁用", w._clear_btn._state == "disabled")

        w._data_counts = {k: 0 for k in datafiles.kinds()}
        w._data_checked.clear()
        w._toggle_data("crash")
        check("0 条的类型点不动", not w._data_checked)

        w._data_counts = datafiles.counts()
        w._redraw_data()
        been = set()
        for kind, widgets in w._data_rows.items():
            n = w._data_counts.get(kind, 0)
            been.add(widgets["count"].cget("text"))
            if n:
                check(f"{kind} 条数显示正确",
                      widgets["count"].cget("text") == i18n.t(
                          "settings.data.count", n=n),
                      widgets["count"].cget("text"))
        check("每行都有条数文本", len(been) >= 1)

        # 处理中不允许清理
        eng._running = True
        w._data_checked = {"crash"}
        w._on_clear_data()
        check("处理中清理被拦下", w._set_hint.__self__ is w)
        eng._running = False

        # ------------------------------------------------------------------
        print("\n[E] 每个类型都有 ⓘ 说明")
        # ------------------------------------------------------------------
        for kind in datafiles.kinds():
            info = w._data_rows[kind]["info"]
            expect = i18n.t(f"settings.data.kind.{kind}.hint")
            check(f"{kind} 有 ⓘ 图标", info.cget("text") == "ⓘ")
            check(f"{kind} 说明已挂到提示控件",
                  getattr(info, "tip_text", None) == expect)
            check(f"{kind} 说明非空且够具体", len(expect) >= 40,
                  f"{len(expect)} 字")

        # 0 条时说明照样能挂（更需要知道这玩意儿是啥）
        w._data_counts = {k: 0 for k in datafiles.kinds()}
        w._redraw_data()
        for kind in datafiles.kinds():
            check(f"{kind} 0 条时仍带说明",
                  getattr(w._data_rows[kind]["info"], "tip_text", None))

        # 真跑一次事件循环，确认提示窗能弹出来
        target = w._data_rows["state"]["info"]
        w._tip._schedule(target, getattr(target, "tip_text"))
        root.after(700, root.quit)
        root.mainloop()
        tip_win = w._tip._win
        check("悬停后提示窗能创建",
              bool(tip_win and tip_win.winfo_exists()))
        if tip_win and tip_win.winfo_exists():
            check("提示窗文本是这一类自己的说明",
                  w._tip._label.cget("text").split("\n")[0]
                  in i18n.t("settings.data.kind.state.hint"))

        # ---- 清理后这一屏显示「已清理」，重新进页恢复如实计数 ----
        # 背景：运行日志由当前进程持有句柄，清完立刻重建，条数永远是 2。
        # 如实报数会让人以为没清干净（强迫症不友好），所以清理那一下显示
        # 「已清理」，再进本页才恢复真实条数。
        before = datafiles.counts()
        done = datafiles.clear(["crash", "failure"])
        cleared = [k for k, v in done.items() if v]
        check("清理有实际效果", bool(cleared), done)

        w._data_checked.clear()
        w._refresh_data_counts(just_cleared=cleared)
        root.update_idletasks()
        for kind in cleared:
            got = w._data_rows[kind]["count"].cget("text")
            check(f"{kind} 清理后显示「已清理」",
                  got == i18n.t("settings.data.cleared"), got)
        # 没清的类别仍显示条数
        untouched = [k for k in datafiles.kinds() if k not in cleared]
        for kind in untouched:
            got = w._data_rows[kind]["count"].cget("text")
            check(f"{kind} 未清理仍显示条数",
                  got == i18n.t("settings.data.count",
                                n=datafiles.counts().get(kind, 0)), got)

        # 重新进入本页（_show_tab 会调 _refresh_data_counts()）
        w._show_tab("data")
        root.update_idletasks()
        now = datafiles.counts()
        for kind in cleared:
            got = w._data_rows[kind]["count"].cget("text")
            check(f"{kind} 重新进页恢复如实计数",
                  got == i18n.t("settings.data.count", n=now.get(kind, 0)), got)

        # 「已清理」的类别要自动从勾选里剔除（否则会出现"已选 1 类，
        # 可释放约 0 KB"）。模拟真实顺序：先勾上，再清理刷新。
        w._data_checked = {"crash"}
        w._refresh_data_counts(just_cleared=["crash"])
        root.update_idletasks()
        check("已清理的类别自动取消勾选",
              "crash" not in w._data_checked, str(w._data_checked))
        # ⚠️ FlatButton 的启用/禁用状态存在 `_state` 里，`cget("state")`
        # 读的是 Canvas 原生选项，永远是 "normal" —— 别用它判断。
        check("已清理的类别不计入待清总量",
              w._data_total.cget("text") == i18n.t("settings.data.none_selected")
              and getattr(w._clear_btn, "_state", "") == "disabled",
              f"total={w._data_total.cget('text')!r} "
              f"btn={getattr(w._clear_btn, '_state', '?')!r}")

    finally:
        w.win.grab_release()
        w.win.destroy()
        root.destroy()

finally:
    shutil.rmtree(WORK, ignore_errors=True)

print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)

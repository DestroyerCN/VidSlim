# -*- coding: utf-8 -*-
"""
「全部任务完成后自动关机」回归（2026-11-27 用户提的需求）。

⚠️ 绝不真的关机：测试里把 `shutdown_system` 换成记录用的假函数。
⚠️ 全部在临时目录跑，不碰用户的 runtime.json / logs。

要点：
  A. 开关默认关；压缩中也能改（engine.set_auto_shutdown 不受 is_busy 限制）
  B. 只在"真的跑完"那一下触发，暂停/取消不触发
  C. 倒计时可以被取消
  D. 触发瞬间就把开关复位并写盘（用户忘了也不会再关一次）
  E. 下次启动弹一次报告，取完即删

用法：python _dev/test_autoshutdown.py
"""

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import autoshutdown, cache as cm, engine, i18n, logger  # noqa: E402
from vidslim import presets, runtime  # noqa: E402

PASS = 0
FAIL = 0
WORK = tempfile.mkdtemp(prefix="vslim_auto_")

# 拦下真的关机
SHUTDOWN_CALLS = []
autoshutdown.shutdown_system = lambda delay=0: (SHUTDOWN_CALLS.append(delay), True)[1]


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f"　{detail}" if detail else ""))


class FakeApp:
    """只提供 AutoShutdown 用得到的那几样。"""

    class _Lbl:
        def __init__(self):
            self.text = ""

        def configure(self, **kw):
            self.text = kw.get("text", self.text)

    class _Root:
        def __init__(self):
            self._after = []

        def after(self, ms, fn=None):
            self._after.append((ms, fn))
            return f"id{len(self._after)}"

        def after_cancel(self, token):
            pass

        def update_idletasks(self):
            pass

    def __init__(self, eng):
        self.engine = eng
        self.lbl_progress = FakeApp._Lbl()
        self.root = FakeApp._Root()
        self.FG_WARN = "#dcdc00"
        self.shutdown_called = False

    def _set_status(self, text):
        self.status = text

    def _shutdown(self):
        self.shutdown_called = True      # 只记录，不真退


try:
    # 用临时目录装 runtime.json 和日志
    logger.LOG_DIR = os.path.join(WORK, "logs")
    os.makedirs(logger.LOG_DIR, exist_ok=True)

    cfg_path = os.path.join(WORK, "runtime.json")
    rt = runtime.RuntimeStore(cfg_path)

    eng = engine.Engine(
        sample_cache=cm.SampleCache(os.path.join(WORK, "c.json")),
        state=cm.TaskState(os.path.join(WORK, "s.json")),
        rule_store=presets.RuleStore(os.path.join(WORK, "r.json")),
        runtime_store=rt)

    # ------------------------------------------------------------------
    print("\n[A] 开关本身")
    # ------------------------------------------------------------------
    check("默认不勾选", runtime.RuntimeConfig().auto_shutdown is False)
    check("默认值不进 JSON 也读得回",
          runtime.RuntimeConfig.from_dict({}).auto_shutdown is False)

    ok = eng.set_auto_shutdown(True)
    check("能打开并写盘", ok and eng.run.auto_shutdown is True)
    saved = runtime.RuntimeStore(cfg_path).cfg
    check("写盘后重新读回来还是开的", saved.auto_shutdown is True,
          str(saved.auto_shutdown))

    # 忙的时候也要能改：这是用户明确要求的
    eng._running = True
    check("忙时引擎确实认为自己忙", eng.is_busy())
    ok = eng.set_auto_shutdown(True)
    check("忙时也能改自动关机", ok and eng.run.auto_shutdown is True)
    eng._running = False

    # ------------------------------------------------------------------
    print("\n[B] 触发时机")
    # ------------------------------------------------------------------
    app = FakeApp(eng)
    auto = autoshutdown.AutoShutdown(app)

    # 没开开关：跑完也不该倒计时
    eng.set_auto_shutdown(False)
    auto.maybe_schedule({"running": True, "total": 10, "done": 0})
    auto.maybe_schedule({"running": False, "total": 10, "done": 10,
                         "elapsed": 100})
    check("开关关着时不起倒计时", not auto._counting)

    # 开了开关，但只是暂停（running 变 False 但没跑完）
    eng.set_auto_shutdown(True)
    auto2 = autoshutdown.AutoShutdown(app)
    auto2.maybe_schedule({"running": True, "total": 10, "done": 3})
    auto2.maybe_schedule({"running": False, "total": 10, "done": 3,
                          "elapsed": 50})
    check("没跑完（暂停）不起倒计时", not auto2._counting)

    # 取消的批次也不该关
    auto3 = autoshutdown.AutoShutdown(app)
    auto3.maybe_schedule({"running": True, "total": 10, "done": 3})
    auto3.maybe_schedule({"running": False, "total": 10, "done": 3,
                          "cancelled": True, "elapsed": 50})
    check("被取消的批次不起倒计时", not auto3._counting)

    # 真的跑完了
    auto4 = autoshutdown.AutoShutdown(app)
    auto4.maybe_schedule({"running": True, "total": 10, "done": 9})
    auto4.maybe_schedule({"running": False, "total": 10, "done": 9,
                          "failed": 1, "elapsed": 3600})
    check("跑完就起倒计时", auto4._counting)
    check("倒计时是 25 秒", autoshutdown.COUNTDOWN_SECONDS == 25)

    # ------------------------------------------------------------------
    print("\n[C] 触发即复位开关")
    # ------------------------------------------------------------------
    check("触发后开关已复位", eng.run.auto_shutdown is False,
          str(eng.run.auto_shutdown))
    saved2 = runtime.RuntimeStore(cfg_path).cfg
    check("复位也写进了盘", saved2.auto_shutdown is False,
          str(saved2.auto_shutdown))

    # 连续两帧都"跑完"也不会再触发一次
    auto4.maybe_schedule({"running": False, "total": 10, "done": 10})
    check("不会重复起倒计时", auto4._counting)

    # ------------------------------------------------------------------
    print("\n[D] 倒计时文案与取消")
    # ------------------------------------------------------------------
    text = auto4.tick_text()
    check("倒计时文字里有秒数", "25" in text or "24" in text, text)
    check("文字是本地化过的（不是 key）",
          not text.startswith("autoshutdown."), text)

    check("倒计时期间 counting 为真", auto4.counting is True)
    auto4.cancel("user")
    check("取消后不再倒计时", not auto4._counting)
    check("取消后文字为空", auto4.tick_text() == "")
    check("取消后 counting 为假", auto4.counting is False)

    # ------------------------------------------------------------------
    print("\n[D2] 「全部暂停」按钮在倒计时期间变成「取消关机」并真能中止")
    # ------------------------------------------------------------------
    # 批已经跑完，engine.is_running 为 False，原逻辑只会提示"没有任务在跑"，
    # 根本取消不了 —— 所以 _on_pause_resume 要优先判倒计时。
    import inspect
    from vidslim import gui as gui_mod
    src = inspect.getsource(gui_mod.VidSlimApp._on_pause_resume)
    check("暂停按钮先查倒计时再查是否在跑",
          src.index("auto.counting") < src.index("is_running"), src[:80])
    check("承认取消了", "auto.cancel" in src)
    i18n_keys = [i18n.t("toolbar.cancel_shutdown", lang=lg)
                 for lg in i18n.LANGUAGES]
    check("取消关机按钮三语齐全且不为 key",
          all(not k.startswith("toolbar.") for k in i18n_keys), str(i18n_keys))
    check("倒计时文案指向「取消关机」而不是暂停",
          "取消关机" in i18n.t("autoshutdown.counting", n=25),
          i18n.t("autoshutdown.counting", n=25))

    # ------------------------------------------------------------------
    print("\n[E] 到点真的走关机流程（用假关机）")
    # ------------------------------------------------------------------
    SHUTDOWN_CALLS.clear()
    app2 = FakeApp(eng)
    auto5 = autoshutdown.AutoShutdown(app2)
    eng.set_auto_shutdown(True)
    auto5.maybe_schedule({"running": True, "total": 3, "done": 0})
    auto5.maybe_schedule({"running": False, "total": 3, "done": 3,
                          "elapsed": 240.0})
    check("倒计时已开始", auto5._counting)

    # 把截止时间拨到过去，再手动 tick 一次（模拟时间到）
    auto5._deadline = time.monotonic() - 1
    auto5._tick()
    check("调用了统一退出流程", app2.shutdown_called)
    check("调用了系统关机", len(SHUTDOWN_CALLS) == 1, str(SHUTDOWN_CALLS))

    # ------------------------------------------------------------------
    print("\n[F] 下次启动的报告")
    # ------------------------------------------------------------------
    marker = autoshutdown._marker_path()
    check("标记文件已写下", os.path.isfile(marker), marker)

    data = autoshutdown.take_pending_report()
    check("能取到报告", bool(data), str(data))
    check("报告里有压缩时长",
          data and float(data.get("elapsed") or 0) == 240.0, str(data))
    check("报告里有处理文件数", data and int(data.get("count") or 0) == 3)
    check("取过一次标记就被删了", not os.path.isfile(marker))

    check("第二次取不到了（只出现一次）",
          autoshutdown.take_pending_report() is None)

    # 文案能正常渲染
    body = i18n.t("autoshutdown.report_body", time="4:00", n=3)
    check("报告正文渲染出时长与数量", "4:00" in body and "3" in body, body)

    # ------------------------------------------------------------------
    print("\n[G] 勾选框在主界面，且启动时复位")
    # ------------------------------------------------------------------
    import inspect
    from vidslim import gui as gui_mod
    src = inspect.getsource(gui_mod.VidSlimApp)
    check("主窗口有底行勾选框构建", "_build_auto_shutdown_box" in src)
    check("点击即切换（不依赖保存按钮）", "_toggle_auto_shutdown" in src)
    check("启动时复位开关", "set_auto_shutdown(False)" in src)

    # 复位逻辑必须写在 init 里：找那段
    init_src = inspect.getsource(gui_mod.VidSlimApp.__init__)
    check("复位确实在 __init__ 里", "set_auto_shutdown(False)" in init_src,
          "没找到")

    # 设置页不该再有这一项（那儿忙时打不开，等于压缩中改不了）
    from vidslim import gui_runtime
    settings_src = inspect.getsource(gui_runtime)
    check("应用配置页已移除该项",
          "auto_shutdown_tick" not in settings_src
          and "_toggle_auto_shutdown" not in settings_src)

    # 底行文案三语齐全
    for key in ("bottom.auto_shutdown", "bottom.auto_shutdown.hint",
                "bottom.auto_shutdown.on", "bottom.auto_shutdown.off"):
        vals = [i18n.t(key, lang=lg) for lg in i18n.LANGUAGES]
        check(f"文案 {key} 三语齐全",
              all(not v.startswith("bottom.") for v in vals), str(vals))

finally:
    shutil.rmtree(WORK, ignore_errors=True)

print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)

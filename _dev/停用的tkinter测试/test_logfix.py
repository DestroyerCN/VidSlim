# -*- coding: utf-8 -*-
"""
日志与退出的五项修复回归（2026-11-27）。

  1. 空闲 PULSE 节流 —— 不写无用日志，但心跳与卡死检测照跑
  2. 退出时取消定时器 —— 否则每次退出都报 invalid command name
  3. 两类"产物不存在"分开处理 —— 用户删目录 / 被中断，行为不同
  4. 归档剥离继承行 —— crash 档案不再串成链
  5. stderr.log 轮转 —— 超过上限改名留一代

⚠️ 全程临时目录，不碰真实 logs / state.json。

用法：python _dev/test_logfix.py
"""

import inspect
import os
import shutil
import sys
import tempfile
import time
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache as cache_mod, engine, gui, logger  # noqa: E402
from vidslim import i18n, presets, runtime  # noqa: E402
from vidslim.engine import Status  # noqa: E402
from vidslim.probe import MediaInfo, VideoStream  # noqa: E402

PASS = 0
FAIL = 0
WORK = tempfile.mkdtemp(prefix="vslim_logfix_")


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f"　{detail}" if detail else ""))


try:
    # ------------------------------------------------------------------
    print("\n[A] 空闲 PULSE 节流")
    # ------------------------------------------------------------------
    # ⚠️ 用**独立实例**测，不碰全局 logger._log。
    # 以前直接改全局实例的 line/_check_stall，恢复漏一处就会污染后面的组
    # （踩过：A3 组调到 A 组留下的空 lambda，三项假失败）。
    log = logger._Logger()
    written = []
    beats = []
    log.line = lambda lvl, text: written.append(lvl)
    log._beat = lambda: beats.append(1)
    log._check_stall = lambda c: None
    log._enabled = True
    log._stop.clear()

    def run(ctx, n, reset=False):
        written.clear()
        beats.clear()
        if reset:
            # 只在第一轮重置"忙闲记忆"；连续调用要保留状态才看得出节流
            log._last_pulse_idle = None
            log._last_pulse_at = 0.0
        for _ in range(n):
            log._ctx_snapshot = lambda c=ctx: c
            log._res_snapshot = lambda: {}
            log._pulse()
        return sum(1 for x in written if x == "PULSE"), len(beats)

    if True:

    # 空闲 10 轮只写 1 行，但心跳一次不少
        npulse, nbeat = run({"stage": "", "active": 0}, 10, reset=True)
        check("空闲 10 轮只写 1 行（原本 10 行）", npulse == 1, str(npulse))
        check("心跳照跑，一次不少", nbeat == 10, str(nbeat))

        npulse, _ = run({"stage": "压缩中", "active": 2}, 5)
        check("处理中每轮都写", npulse == 5, str(npulse))

        npulse, _ = run({"stage": "", "active": 0}, 3)
        check("忙→闲的切换点写一次", npulse == 1, str(npulse))

        npulse, _ = run({"stage": "", "active": 0}, 5)
        check("继续空闲不再写", npulse == 0, str(npulse))

        check("节流常量是 5 分钟", logger.IDLE_PULSE_INTERVAL == 300.0)
        check("节流不影响心跳间隔", logger.PULSE_INTERVAL == 5.0)

    # ------------------------------------------------------------------
    print("\n[A2] 空闲判定要认界面真正喂过来的 stage（回归：节流曾完全失效）")
    # ------------------------------------------------------------------
    # 背景：`_should_log_pulse` 最初写成 `idle = not stage and not active`,
    # 而界面一直喂 `stage="idle"`（固定标识）或旧版的 i18n 文案
    # 「空闲/閒置/Idle」。stage 永不为空 → idle 永远 False → **节流从未生效**，
    # 日志里每 5 秒一行"阶段=空闲"。A 组用 stage="" 测，所以漏掉了这个。
    def pulse_rows(stage_value: str, n: int = 10) -> int:
        # 独立实例：互不影响，也不用恢复任何东西
        inst = logger._Logger()
        logs = []
        inst.line = lambda lvl, text: logs.append(lvl)
        inst._beat = lambda: None
        inst._check_stall = lambda c: None
        inst._res_snapshot = lambda: {}
        inst._last_pulse_idle = None
        for _ in range(n):
            ctx = {"stage": stage_value, "active": 0}
            inst._ctx_snapshot = lambda c=ctx: c
            inst._pulse()
        return sum(1 for x in logs if x == "PULSE")

    for st, label in (("idle", "固定标识 idle"),
                      ("空闲", "旧文案 空闲（zh-CN）"),
                      ("閒置", "旧文案 閒置（zh-TW）"),
                      ("Idle", "旧文案 Idle（en）")):
        got = pulse_rows(st)
        check(f"{label} 会被认成空闲（10 轮写 1 行）", got == 1, f"写了 {got} 行")

    check("处理中不会被误判成空闲",
          pulse_rows("encoding") == 10, str(pulse_rows("encoding")))
    check("扫描中不会被误判成空闲",
          pulse_rows("scanning") == 10, str(pulse_rows("scanning")))

    # 真实链路：界面喂什么，logger 就收到什么
    feed_src = inspect.getsource(gui.VidSlimApp._feed_logger)
    check("界面喂的阶段不能是界面文案（不能出现 i18n.t 赋给 stage）",
          "stage = i18n.t(" not in feed_src, feed_src[:80])
    check("界面喂的 idle 值被节流认得",
          any('"%s"' % s in feed_src for s in ("idle",))
          and "idle" in [s.lower() for s in logger._log._IDLE_STAGES])
    check("IDLE_STAGES 覆盖三种旧文案",
          {"空闲", "閒置"}.issubset(set(logger._log._IDLE_STAGES)),
          str(logger._log._IDLE_STAGES))
    # 判定不能退回"stage 为空才算空闲"——界面永不喂空串
    should_src = inspect.getsource(logger._log._should_log_pulse)
    check("空闲判定不是靠 stage 为空",
          "not stage and not ctx.get" not in should_src, should_src[:120])

    # ------------------------------------------------------------------
    print("\n[A3] 空闲不能被当成「卡死」（回归：空闲挂机 90 秒报假警告）")
    # ------------------------------------------------------------------
    # 背景：`_check_stall` 原来靠 `if not stage: return` 跳过空闲，但界面
    # 一直喂 stage="idle"，于是空闲挂机 90 秒就报一次 "no progress"。
    # 历史 30 份档案里这种假警告出现过 12 次（10 次 stage=空闲）。
    def stall_check(stage, ago):
        # 独立实例：每组自有所用，不共享状态
        inst = logger._Logger()
        warns = []
        inst.warn = lambda *a, **k: warns.append((a, k))
        inst._last_progress_sig = ""
        inst._last_progress_at = 0.0
        inst._stall_warned = False
        ctx = {"stage": stage, "done": 0, "total": 0, "file": ""}
        inst._check_stall(ctx)          # 第一次：建立签名、记下当前时间
        inst._last_progress_at = time.time() - ago
        inst._check_stall(ctx)          # 第二次：签名没变，看是否超时
        return len(warns)

    check("空闲 200 秒不报卡死", stall_check("idle", 200) == 0)
    check("旧文案「空闲」也不报", stall_check("空闲", 200) == 0)
    check("旧文案「閒置」也不报", stall_check("閒置", 200) == 0)
    check("真空闲（stage 为空）不报", stall_check("", 200) == 0)
    check("编码停滞 200 秒照报", stall_check("encoding", 200) == 1)
    check("扫描停滞 200 秒照报", stall_check("scanning", 200) == 1)
    check("卡死检测与节流共用同一套空闲判据",
          hasattr(logger._Logger, "_is_idle_stage")
          and "_is_idle_stage" in inspect.getsource(logger._Logger._check_stall)
          and "_is_idle_stage" in inspect.getsource(logger._Logger._should_log_pulse))

    # ------------------------------------------------------------------
    print("\n[B] 退出时取消定时器")
    # ------------------------------------------------------------------
    src_shutdown = inspect.getsource(gui.VidSlimApp._shutdown)
    src_cancel = inspect.getsource(gui.VidSlimApp._cancel_timers)
    check("_shutdown 调用了 _cancel_timers", "_cancel_timers()" in src_shutdown)
    check("_cancel_timers 取消了 _tick_after",
          "after_cancel" in src_cancel and "_tick_after" in src_cancel)
    check("_cancel_timers 取消了 _anim_after", "_anim_after" in src_cancel)
    check("取消发生在 destroy 之前",
          src_shutdown.index("_cancel_timers()") < src_shutdown.index("root.destroy()"))
    check("根窗口销毁也有兜底", "_on_root_destroy" in src_shutdown
          or hasattr(gui.VidSlimApp, "_on_root_destroy"))
    check("_tick 保存了句柄", "_tick_after = self.root.after" in
          inspect.getsource(gui.VidSlimApp._tick))
    check("_anim_tick 保存了句柄", "_anim_after = self.root.after" in
          inspect.getsource(gui.VidSlimApp._anim_tick))

    # 实际跑一遍：构造应用 → 几轮刷新 → 退出，不应抛 invalid command name
    app_dir = os.path.join(WORK, "app")
    os.makedirs(app_dir, exist_ok=True)
    root = tk.Tk()
    root.withdraw()
    app = gui.VidSlimApp(
        sample_cache=cache_mod.SampleCache(os.path.join(app_dir, "c.json")),
        state=cache_mod.TaskState(os.path.join(app_dir, "s.json")),
        enable_tray=False, restore=False)
    errs = []
    orig_report = app._report_ui_error
    app._report_ui_error = lambda exc, where=None: (
        errs.append(exc), orig_report(exc, where))
    root.update()
    app._shutdown()
    try:
        root.update()
    except tk.TclError:
        pass
    check("退出过程中没有界面异常", not errs, str(errs[:2]))

    # ------------------------------------------------------------------
    print("\n[C] 两类「产物不存在」分开处理")
    # ------------------------------------------------------------------
    def build(keep_dir: bool):
        d = os.path.join(WORK, f"st_{int(keep_dir)}")
        os.makedirs(d, exist_ok=True)
        folder = os.path.join(d, "p")
        os.makedirs(folder, exist_ok=True)
        src = os.path.join(folder, "a.mp4")
        with open(src, "wb") as fh:
            fh.write(b"x" * 2048)
        out = os.path.join(folder, "vsOutput", "a.mp4")
        if keep_dir:
            os.makedirs(os.path.dirname(out), exist_ok=True)
        sp = os.path.join(d, "state.json")
        st = cache_mod.TaskState(sp)
        st.mark_done(src, action="failed", out_path=out,
                     src_size=2048, out_size=0, note="编码　退出码 1")
        st.save()
        eng = engine.Engine(
            sample_cache=cache_mod.SampleCache(os.path.join(d, "c.json")),
            state=cache_mod.TaskState(sp),
            rule_store=presets.RuleStore(os.path.join(d, "r.json")),
            runtime_store=runtime.RuntimeStore(os.path.join(d, "rt.json")))
        job = engine.FolderJob(path=folder, rule=eng.rules.active())
        eng.jobs = [job]
        info = MediaInfo(path=src, size=2048, duration=10.0,
                         format_name="mp4",
                         video=VideoStream(index=0, codec="h264",
                                           width=1920, height=1080, fps=30.0))
        eng._build_tasks(job, [src], {src: info}, {}, {})
        return job.tasks[0]

    t_del = build(False)
    check("目录被删 → 不报失败", t_del.status != Status.FAILED, t_del.status)
    check("目录被删 → 无中断标记", not getattr(t_del, "was_interrupted", False))
    check("目录被删 → 不打扰用户（无 note）", t_del.note == "", t_del.note)

    t_int = build(True)
    check("目录在、产物没了 → 不报失败", t_int.status != Status.FAILED, t_int.status)
    check("目录在、产物没了 → 标记为中断",
          getattr(t_int, "was_interrupted", False))
    check("中断的会给出提示", bool(t_int.note), t_int.note)

    check("_record_is_stale 只看目录是否消失",
          engine._record_is_stale({"out": "/no/such/dir/x.mp4"}) is True)
    check("_record_was_interrupted 与前者互补",
          engine._record_was_interrupted(
              {"out": os.path.join(WORK, "app", "gone.mp4")}) is True)

    # ------------------------------------------------------------------
    print("\n[D] 归档不再继承上一份档案的内容")
    # ------------------------------------------------------------------
    sample = (
        "[2026-10-25 20:06:41] [EVENT] 上次运行是闪退　file=crash_29.log\n"
        "[2026-10-25 20:06:41] [EVENT] 拖放登记　result=成功\n"
        "[2026-10-25 20:06:41] [WARN ] 上次运行异常终止　file=crash_29.log\n"
        "[2026-10-25 20:06:46] [PULSE] cpu=9.8%\n"
    )
    stripped = log._strip_inherited(sample)
    check("去掉「上次运行是闪退」行", "上次运行是闪退" not in stripped)
    check("去掉「上次运行异常终止」行", "上次运行异常终止" not in stripped)
    check("不再带上一份档案的编号", "crash_29" not in stripped)
    check("真正的日志行都留着",
          "拖放登记" in stripped and "PULSE" in stripped)

    # 归档流程真的调用了剥离
    check("_compose_crash_log 用了 _strip_inherited",
          "_strip_inherited" in inspect.getsource(log._compose_crash_log))

    # ------------------------------------------------------------------
    print("\n[E] stderr.log 轮转")
    # ------------------------------------------------------------------
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "vs_main", os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "VidSlim.py"))
    vs_main = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vs_main)

    sdir = os.path.join(WORK, "stderr")
    os.makedirs(sdir, exist_ok=True)
    sp = os.path.join(sdir, "stderr.log")
    with open(sp, "w", encoding="utf-8") as fh:
        fh.write("x" * 300000)
    vs_main._rotate_if_large(sp, 256 * 1024)
    check("超限 → 生成 .old", os.path.isfile(sp + ".old"))
    check("超限 → 原文件腾空", not os.path.isfile(sp))

    with open(sp, "w", encoding="utf-8") as fh:
        fh.write("y" * 100)
    vs_main._rotate_if_large(sp, 256 * 1024)
    check("未超限 → 不动", os.path.getsize(sp) == 100)

    check("_harden_stdio 里调了轮转",
          "_rotate_if_large" in inspect.getsource(vs_main._harden_stdio))
    check("轮转发生在打开句柄之前",
          inspect.getsource(vs_main._harden_stdio).index("_rotate_if_large")
          < inspect.getsource(vs_main._harden_stdio).index('open(path, "a"'))

    # ------------------------------------------------------------------
    print("\n[F] 文案三表")
    # ------------------------------------------------------------------
    check("新增的中断提示三语齐全", not i18n.missing_keys())
    for code in i18n.LANGUAGES:
        v = i18n.t("task.interrupted_before", lang=code)
        check(f"中断提示有 {code} 版本", "task.interrupted_before" not in v, v)

    # ------------------------------------------------------------------
    print("\n[G] 日志正文一律英文（维护素材，不跟界面语言）")
    # ------------------------------------------------------------------
    import re
    import glob

    # 1) 日志调用里不许再出现 i18n.t —— 那会让语言跟着界面走
    offenders = []
    pkg = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "vidslim")
    for f in glob.glob(os.path.join(pkg, "*.py")):
        if f.endswith("i18n_strings.py"):
            continue
        src = open(f, encoding="utf-8").read()
        for m in re.finditer(
                r"logger\.(line|event|warn|error|trace|exception)\s*\(", src):
            # 只取这条调用的括号内内容（遇到配对的右括号就停），
            # 不能用固定窗口长度 —— 那样会把紧跟其后的界面调用算进来
            depth = 0
            end = m.end() - 1
            for i in range(m.end() - 1, min(len(src), m.end() + 500)):
                if src[i] == "(":
                    depth += 1
                elif src[i] == ")":
                    depth -= 1
                    if depth == 0:
                        end = i
                        break
            if "i18n.t(" in src[m.start():end + 1]:
                line = src.count("\n", 0, m.start()) + 1
                offenders.append(f"{os.path.basename(f)}:{line}")
    check("日志调用不再使用界面文案", not offenders, str(offenders[:5]))

    # 2) logger 写出的内容里不许有中文
    ldir = os.path.join(WORK, "enlog")
    os.makedirs(ldir, exist_ok=True)
    old_ld = logger.LOG_DIR
    logger.LOG_DIR = ldir
    logger.SESSION_LOG = os.path.join(ldir, "session.log")
    try:
        g = logger._log          # 用全局实例：它才有打开的文件句柄
        g._enabled = True
        g._stop.clear()
        g._fh = open(logger.SESSION_LOG, "w", encoding="utf-8")
        g.line("INFO", "=" * 10)
        g.event("scan start", path="X", files=3)
        g._ctx_snapshot = lambda: {"stage": "encoding", "file": "a.mp4",
                                     "done": 1, "total": 3, "active": 2}
        g._res_snapshot = lambda: {}
        g._last_pulse_idle = None
        g._beat = lambda: None
        g._check_stall = lambda c: None
        g._pulse()
        g.warn("stall", stage="encoding")
        g._fh.flush()
        g._fh.close()
        text = open(logger.SESSION_LOG, encoding="utf-8").read()
        cn = [ln for ln in text.splitlines()
              if any("\u4e00" <= c <= "\u9fff" for c in ln)]
        check("写出的日志行没有中文", not cn, str(cn[:3]))
        check("确有内容写出（不是空跑）", len(text.splitlines()) >= 4,
              str(len(text.splitlines())))
    finally:
        logger.LOG_DIR = old_ld
        logger._log._fh = None

    # 3) 阶段标识与语言无关
    feed_src = inspect.getsource(gui.VidSlimApp._feed_logger)
    check("界面喂给日志的 stage 是固定英文标识",
          '"idle"' in feed_src and '"encoding"' in feed_src)
    check("stage 不再取自 i18n 文案", "stage = i18n.t(" not in feed_src)

    # 4) 崩溃结论也是英文
    for beat, label in (({"shutdown": True}, "关机带走"),
                        ({"stage": "idle"}, "空闲被杀"),
                        ({"stage": "encoding"}, "带活崩")):
        v = logger._log._crash_verdict(beat)
        check(f"结论（{label}）是英文",
              not any("\u4e00" <= c <= "\u9fff" for c in v), v[:50])

finally:
    shutil.rmtree(WORK, ignore_errors=True)

print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)

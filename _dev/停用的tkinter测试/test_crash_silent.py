# -*- coding: utf-8 -*-
"""
闪退取证「静默化」回归测试

2026-09-27 用户定：启动时**不再弹**"上次运行是闪退"的窗，日志照旧归档。
理由很实在：正常软件都是崩的那一刻提示，而崩的那一刻进程已经没了做不到；
重启时的提示对使用者没用，还会在每次关机时误报一次
（程序藏在托盘 → 关机 → atexit 不跑 → 被判闪退）。

所以这里要守三条：
  1. 归档照做（crash_NN.log 要生成，内容要完整）
  2. **一个 messagebox 都不许弹**（弹了就是回退）
  3. 档案里要能一眼分辨"真闪退"和"被关机误杀" —— 因为没人主动看它了

测完自己扫尾，临时目录整个删掉。
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CHECKED = 0
FAILED = 0


def check(name: str, ok: bool, extra: str = "") -> None:
    global CHECKED, FAILED
    CHECKED += 1
    if ok:
        print(f"  ✓ {name}")
    else:
        FAILED += 1
        print(f"  ✗ {name}   {extra}")


def main() -> int:
    from vidslim import logger

    tmp = tempfile.mkdtemp(prefix="_vidslim_crash_")
    try:
        # ---- 把日志路径整体指到临时目录，别污染真实的 logs ----
        old = (logger.LOG_DIR, logger.SESSION_LOG, logger.HEARTBEAT_FILE)
        logger.LOG_DIR = tmp
        logger.SESSION_LOG = os.path.join(tmp, "session.log")
        logger.HEARTBEAT_FILE = os.path.join(tmp, "heartbeat.json")
        # 这里没走 logger.init()，得手动置成"运行中"：_beat() 有守卫，
        # _enabled=False 时它什么都不写，心跳文件就没了，后面全测不成。
        logger._log._enabled = True
        logger._log._stop.clear()

        def dirty(stage: str, session_text: str = "") -> str:
            """
            造一次"上次非正常退出"，返回归档出来的档案路径。

            心跳**走真实的 _beat() 写**，不要手搓 json —— 手搓的心跳会漏掉
            后加的字段（比如 shutdown），测试就测了个寂寞。
            """
            with io.open(logger.SESSION_LOG, "w", encoding="utf-8") as fh:
                fh.write(session_text or "INFO 上一次运行到这里的日志\n")
            logger._log._started_at = time.time() - 60
            logger.set_context(stage=stage, file="X:\\a\\b.mp4", done=3, total=9)
            logger._log._beat()
            return logger._log._detect_and_archive() or ""

        print("\n[A] 崩溃时正在干活 → 判定真闪退")
        p1 = dirty("encoding", "INFO encoding b.mp4\n")
        check("归档出了 crash_01.log", os.path.isfile(p1), str(p1))
        t1 = io.open(p1, encoding="utf-8").read()
        # 日志正文一律英文（2026-11-27 起），断言跟着改英文
        check("档案里写着「判定为崩溃」", "treated as a crash" in t1)
        check("档案里带上了当时的阶段", "Stage         : encoding" in t1, t1[:200])
        check("上一轮的完整日志被收进档案", "encoding b.mp4" in t1)
        check("没有把它当成误杀", "Not necessarily a crash" not in t1)

        print("\n[B] 崩溃时是空闲（关机/注销场景）→ 标注为可疑误报")
        p2 = dirty("idle")
        check("归档出了 crash_02.log", os.path.isfile(p2), str(p2))
        t2 = io.open(p2, encoding="utf-8").read()
        check("档案里提示「未必是真崩溃」", "Not necessarily a crash" in t2)
        check("说清了可能是关机/注销", "shutdown/logoff" in t2)
        check("上一轮的日志照样收进来", "上一次运行到这里" in t2)

        print("\n[B1] 只被「询问」关机 ≠ 真关机（用户可能点取消）")
        # Tk 把 WM_QUERYENDSESSION 也转成 WM_SAVE_YOURSELF，取消时照样回调，
        # 所以收到询问**不能**立刻落笔，否则后来真崩会被误标成关机。
        logger._log._shutdown_noticed = False
        logger._log._shutdown_watch = None
        logger.notice_shutdown()
        check("收到询问后没有立刻标记（要等 SM_SHUTTINGDOWN 确认）",
              logger._log._shutdown_noticed is False)
        check("起了一个监听线程在等确认",
              logger._log._shutdown_watch is not None
              and logger._log._shutdown_watch.is_alive())
        # 收尾：别让这个线程活到测试结束（它没有 stop 信号，只能等超时）
        logger._log._shutdown_watch = None

        print("\n[B2] 确认真的在关机 → 明确标注为被关机带走")
        logger._log._shutdown_noticed = True
        p3 = dirty("encoding")
        check("归档出了 crash_03.log", os.path.isfile(p3), str(p3))
        t3 = io.open(p3, encoding="utf-8").read()
        check("档案里点明「关机/注销通知」", "shutdown/logoff" in t3)
        check("结论是「被正常关机带走」", "normal shutdown" in t3)
        # 关机的把握比"空闲"高，所以即使当时在压缩，也要优先判为关机
        check("优先级高于「有活没干完」（不再写判定为崩溃）",
              "treated as a crash" not in t3)
        logger._log._shutdown_noticed = False

        print("\n[C] 正常退出 → 不该归档")
        with io.open(logger.HEARTBEAT_FILE, "w", encoding="utf-8") as fh:
            fh.write('{"clean": true, "pid": 9}\n')
        check("clean 的心跳不触发归档", logger._log._detect_and_archive() is None)
        check("crash 档案没有新增",
              len([f for f in os.listdir(tmp) if f.startswith("crash_")]) == 3,
              str(os.listdir(tmp)))

        print("\n[D] 界面层：不许再弹窗")
        import inspect

        from vidslim import gui
        src = inspect.getsource(gui)
        check("旧的弹窗函数 _notify_last_crash 已删除",
              "_notify_last_crash" not in src)
        check("新的静默函数 _log_last_crash 存在",
              hasattr(gui.VidSlimApp, "_log_last_crash"))
        body = inspect.getsource(gui.VidSlimApp._log_last_crash)
        check("静默函数里不碰 messagebox", "messagebox" not in body, body)
        check("静默函数里不碰状态栏", "_set_status" not in body, body)
        check("静默函数确实写了一条日志", "logger.warn" in body, body)

        print("\n[E] main() 里挂的是静默分支")
        m = inspect.getsource(gui.main)
        check("main 调用 _log_last_crash", "_log_last_crash" in m)
        check("main 不再调用弹窗版本", "_notify_last_crash" not in m)

        print("\n[F] 日志目录入口还在（用户还要靠它排查）")
        check("右键菜单「打开日志目录」保留", "打开日志目录" in src)

        print("\n[H] 退出竞态：心跳线程不许把「正常退出」覆盖回去")
        # 踩过：shutdown() 先写 clean、后停线程，心跳线程 5 秒一轮正好醒来
        # 就把它改回 false → 下次启动白归档一份假闪退档案。
        logger._log._enabled = True
        logger._log._stop.clear()
        logger._log._beat()
        check("运行中写的心跳是 clean=false",
              json.load(io.open(logger.HEARTBEAT_FILE, encoding="utf-8"))["clean"] is False)
        logger._log.shutdown("测试正常退出")
        b1 = json.load(io.open(logger.HEARTBEAT_FILE, encoding="utf-8"))
        check("退出后写了 clean=true", b1["clean"] is True, str(b1))
        logger._log._beat()      # 模拟心跳线程在退出之后才醒来
        b2 = json.load(io.open(logger.HEARTBEAT_FILE, encoding="utf-8"))
        check("迟到的心跳线程没把 clean 覆盖回去", b2["clean"] is True, str(b2))
        check("因此不会误归档", logger._log._detect_and_archive() is None)

        print("\n[G] 界面真的挂上了关机通知")
        check("有 _watch_shutdown", hasattr(gui.VidSlimApp, "_watch_shutdown"))
        check("有 _on_shutdown", hasattr(gui.VidSlimApp, "_on_shutdown"))
        w = inspect.getsource(gui.VidSlimApp._watch_shutdown)
        check("绑的是 WM_SAVE_YOURSELF（Tk 转发 WM_QUERYENDSESSION 的口子）",
              "WM_SAVE_YOURSELF" in w, w)
        check("收到通知后调 logger.notice_shutdown",
              "logger.notice_shutdown" in inspect.getsource(gui.VidSlimApp._on_shutdown))
        check("logger 暴露了 notice_shutdown", hasattr(logger, "notice_shutdown"))
        check("初始化流程里真的挂了", "_watch_shutdown()" in
              inspect.getsource(gui.VidSlimApp.__init__))
    finally:
        logger.LOG_DIR, logger.SESSION_LOG, logger.HEARTBEAT_FILE = old
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n结果：{CHECKED} 项，失败 {FAILED} 项")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())

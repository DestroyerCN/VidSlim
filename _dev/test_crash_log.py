# -*- coding: utf-8 -*-
"""
验证日志与闪退取证。

覆盖四类崩溃退出：
  A  正常退出          → 不应误判
  B  进程无声消失       → 靠心跳检测（最难的一类）
  C  子线程异常         → 无控制台时默认静默丢失，必须靠钩子接住
  E1 访问冲突 0xC0000005 → Windows 会转成 Python 异常，应留下 traceback
  E2 进程被瞬间终止     → 不给任何清理机会，才是真正的"闪退"
  D  环形归档上限 30    → 满了要覆盖最早的

注意：测试目录放在系统临时目录，每个阶段一个子目录，
每次只删几十个文件 —— 环境的批量删除保护会拦掉大目录。
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
BASE = os.path.join(tempfile.gettempdir(), "vidslim_crashtest")

# 子进程模板：从环境变量拿日志目录，避免把路径写死
CHILD = r'''
import os, sys, time, threading
sys.path.insert(0, r"{root}")
from vidslim import logger
logger.LOG_DIR = os.environ["VS_LOGDIR"]
logger.SESSION_LOG = os.path.join(logger.LOG_DIR, "session.log")
logger.HEARTBEAT_FILE = os.path.join(logger.LOG_DIR, "heartbeat.json")

mode = sys.argv[1]
crash = logger.init("child")
if mode == "report":
    print("CRASHFILE=" + (crash or ""))
    sys.exit(0)

if mode == "quickcrash":
    # 启动后不到 1 秒就死。如果心跳要等第一次脉搏（5 秒后）才写，
    # 这次闪退就完全漏掉了 —— 专门盯这个边界。
    os._exit(3)

if mode == "crash":
    logger.set_context(stage="压缩", file="某某剧集第05集.mp4", done=5, total=42, active=4)
    time.sleep(6)          # 至少留一条脉搏，好让心跳带上"当时在干什么"
    os._exit(3)            # 不走 atexit，等价于进程被强杀

if mode == "clean":
    logger.set_context(stage="空闲")
    time.sleep(2)
    logger.shutdown("正常退出")
    sys.exit(0)

if mode == "segv":
    # 访问冲突（0xC0000005）。Windows 上 CPython 会把它转成 Python 异常，
    # 所以这类"崩溃"其实能留下完整 traceback。
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x0002)  # 不弹系统错误对话框
    logger.set_context(stage="压缩", file="会崩的那个片.mp4", done=7, total=42)
    time.sleep(6)
    ctypes.windll.kernel32.RaiseException(0xC0000005, 0, 0, 0)
    time.sleep(5)

if mode == "hardkill":
    # 进程被瞬间终止（等价于 taskkill /F、GPU 驱动重置把进程带走）。
    # 不给 Python 任何清理机会 —— 只能靠心跳 + 下次启动检测。
    #
    # 不用 ctypes 调 TerminateProcess：GetCurrentProcess() 返回的伪句柄
    # 是 -1，ctypes 默认按 32 位传参会在 64 位下截成无效句柄（静默失败）。
    # os.kill(SIGTERM) 在 Windows 上走的正是 TerminateProcess，可靠得多。
    import signal
    logger.set_context(stage="压缩", file="被杀时在处理.mp4", done=9, total=42)
    time.sleep(6)
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(5)

if mode == "threadexc":
    def boom():
        raise RuntimeError("扫描线程炸了（模拟子线程异常）")
    t = threading.Thread(target=boom, name="vidslim-scan-test")
    t.start()
    t.join()
    time.sleep(1)
    logger.shutdown("正常退出")
    sys.exit(0)
'''


def reset(phase: str) -> str:
    """准备一个干净的子目录（每次只涉及几十个文件）。"""
    d = os.path.join(BASE, phase)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    os.environ["VS_LOGDIR"] = d
    return d


def run_child(mode: str, timeout: int = 60) -> str:
    code = CHILD.format(root=ROOT)
    try:
        res = subprocess.run([PY, "-c", code, mode], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "CRASHFILE=（子进程超时）"
    return res.stdout.decode("utf-8", "replace")


def got_crash(out: str) -> str:
    return out.split("CRASHFILE=")[1].strip() if "CRASHFILE=" in out else ""


def crash_files(d: str) -> list:
    return sorted(n for n in os.listdir(d)
                  if n.startswith("crash_") and n.endswith(".log"))


def session_text(d: str) -> str:
    p = os.path.join(d, "session.log")
    return open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else ""


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'通过' if ok else '失败'}] {name}" + (f"　{detail}" if detail else ""))
    return ok


def main() -> int:
    all_ok = True
    shutil.rmtree(BASE, ignore_errors=True)
    os.makedirs(BASE, exist_ok=True)

    print("=" * 70)
    print("A. 正常退出不应被误判为闪退")
    print("=" * 70)
    d = reset("a")
    run_child("clean")
    out = run_child("report")
    all_ok &= check("没有生成闪退档案", got_crash(out) == "", out.strip())
    all_ok &= check("没有 crash_*.log", crash_files(d) == [])

    print()
    print("=" * 70)
    print("B. 进程无声消失（os._exit）应被判定闪退并归档")
    print("=" * 70)
    d = reset("b")
    run_child("crash")
    got = got_crash(run_child("report"))
    all_ok &= check("归档出了闪退档案", bool(got) and os.path.isfile(got), got)
    if got:
        text = open(got, encoding="utf-8", errors="replace").read()
        all_ok &= check("档案里记录了当时的阶段", "压缩" in text)
        all_ok &= check("档案里记录了当时的文件名", "某某剧集第05集.mp4" in text)
        all_ok &= check("档案里带上了上一轮完整日志", "[PULSE]" in text)
        all_ok &= check("档案里有资源脉搏（CPU/GPU）", "cpu=" in text and "GPU=" in text)

    print()
    print("=" * 70)
    print("B2. 启动后不到 1 秒就死（还没写第一次脉搏）")
    print("=" * 70)
    d = reset("b2")
    run_child("quickcrash")
    got = got_crash(run_child("report"))
    all_ok &= check("刚启动就崩溃也能被检测到", bool(got) and os.path.isfile(got), got)

    print()
    print("=" * 70)
    print("C. 子线程异常应被捕获（无控制台时默认静默丢失）")
    print("=" * 70)
    d = reset("c")
    run_child("threadexc")
    text = session_text(d)
    all_ok &= check("日志里有 TRACE 记录", "[TRACE]" in text)
    all_ok &= check("指明了是哪个线程", "vidslim-scan-test" in text)

    print()
    print("=" * 70)
    print("E1. 访问冲突（0xC0000005）：应留下完整 traceback")
    print("=" * 70)
    d = reset("e1")
    run_child("segv")
    text = session_text(d)
    all_ok &= check("日志里有访问冲突的 traceback",
                    "access violation" in text or "Fatal Python error" in text)
    all_ok &= check("崩溃前在处理的文件被记下", "会崩的那个片.mp4" in text)
    all_ok &= check("标记了 FATAL", "[FATAL]" in text)

    print()
    print("=" * 70)
    print("E2. 进程被瞬间终止（无任何清理机会）：靠心跳检测")
    print("=" * 70)
    d = reset("e2")
    run_child("hardkill", timeout=30)
    got = got_crash(run_child("report"))
    all_ok &= check("无声消失也被归档", bool(got) and os.path.isfile(got), got)
    if got:
        ctext = open(got, encoding="utf-8", errors="replace").read()
        all_ok &= check("能看到被杀时在处理的文件", "被杀时在处理.mp4" in ctext)
        all_ok &= check("能看到当时的进度", "9/42" in ctext)
        print("\n--- 档案开头 ---")
        print("\n".join(ctext.splitlines()[:16]))

    print()
    print("=" * 70)
    print("D. 环形归档：造满 30 次后再闪退一次")
    print("=" * 70)
    d = reset("d")
    base_t = time.time() - 3600
    for i in range(1, 31):
        p = os.path.join(d, f"crash_{i:02d}.log")
        open(p, "w", encoding="utf-8").write(f"旧的档案 {i}\n")
        os.utime(p, (base_t + i * 10, base_t + i * 10))
    print(f"  预置 {len(crash_files(d))} 个档案（crash_01 最早）")

    run_child("crash")
    got = got_crash(run_child("report"))
    files = crash_files(d)
    all_ok &= check("总数不超过 30", len(files) == 30, f"实际 {len(files)}")
    all_ok &= check("覆盖的是最早的 crash_01",
                    os.path.basename(got) == "crash_01.log", os.path.basename(got))
    oldest = open(os.path.join(d, "crash_01.log"), encoding="utf-8").read()
    all_ok &= check("crash_01 内容已被替换",
                    "旧的档案 1" not in oldest and "crash archive" in oldest)
    all_ok &= check("crash_02 未被波及",
                    open(os.path.join(d, "crash_02.log"),
                         encoding="utf-8").read().strip() == "旧的档案 2")

    print()
    print("清理：", BASE)
    shutil.rmtree(BASE, ignore_errors=True)
    print()
    print("=" * 70)
    print("全部通过" if all_ok else "有失败项")
    print("=" * 70)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

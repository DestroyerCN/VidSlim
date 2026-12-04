# -*- coding: utf-8 -*-
"""
重启与单实例的回归测试（2026-10-25 加）。

来历：`_restart_app()` 里把退出流程写成了 `self._quit()`（真名是
`_confirm_quit`），异常被 Tk 吞掉 —— 旧窗口不退出、守卫已先释放，
新进程于是当上"第一个"，用户看到**两个窗口**。这组测试锁死三件事：

  A. 重启后旧进程真的会退出（mainloop 结束），且新进程带着"父 PID"环境变量
  B. 新进程会等旧进程消失才抢端口（真双进程）
  C. 旧进程赖着不走时，新进程退让（acquire 返回 False），绝不多开一个

用临时目录，不碰用户的 state/cache/rules/runtime。
"""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = r"."
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, gui, presets, runtime, single  # noqa: E402

TMP = tempfile.mkdtemp(prefix="vidslim_restart_")
FAILS = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  [OK] " if ok else "  [!!] ") + label + (f"　{detail}" if detail else ""))
    if not ok:
        FAILS.append(label)


# --------------------------------------------------------------------------
print("\n[A] 重启：旧进程必须真的退出")
# --------------------------------------------------------------------------

spawned = {}
real_popen = subprocess.Popen


class FakePopen:
    def __init__(self, args, **kw):
        spawned["args"] = args
        spawned["env"] = kw.get("env") or {}
        spawned["cwd"] = kw.get("cwd")


subprocess.Popen = FakePopen

app = gui.VidSlimApp(
    sample_cache=cache.SampleCache(os.path.join(TMP, "c.json")),
    state=cache.TaskState(os.path.join(TMP, "s.json")),
    rule_store=presets.RuleStore(os.path.join(TMP, "r.json")),
    runtime_store=runtime.RuntimeStore(os.path.join(TMP, "rt.json")),
    enable_tray=False, restore=False)

PORT = 51977
guard = single.SingleInstance(port=PORT)
check("测试用守卫抢到端口", guard.acquire())
app._single_guard = guard


quit_seen = threading.Event()


def watchdog() -> None:
    for _ in range(80):
        time.sleep(0.1)
        if quit_seen.is_set():
            return
    print("  [!!] 主循环 8 秒后仍在跑 —— 旧进程没退出（双实例就是这么来的）")
    sys.stdout.flush()
    os._exit(2)


threading.Thread(target=watchdog, daemon=True).start()

app.root.after(300, app._restart_app)
t0 = time.time()
app.run()
elapsed = time.time() - t0
quit_seen.set()

check("主循环已退出（旧进程会正常结束）", elapsed < 8, f"{elapsed:.2f}s")
check("确实起了新进程", bool(spawned), str(spawned.get("args")))
check("新进程拿到父 PID（等旧进程消失才抢端口）",
      spawned.get("env", {}).get(single.RESTART_ENV) == str(os.getpid()),
      spawned.get("env", {}).get(single.RESTART_ENV, "<缺失>"))
check("新进程工作目录是程序目录", spawned.get("cwd") == gui.config.APP_DIR,
      str(spawned.get("cwd")))
check("退出后守卫已置空", app._single_guard is None)
check("退出流程只走一遍", app._quitting is True)

probe = single.SingleInstance(port=PORT)
check("退出后端口可被重新占用", probe.acquire())
probe.close()
subprocess.Popen = real_popen


# --------------------------------------------------------------------------
print("\n[B] 等进程退出：真的会等，也真的等得到")
# --------------------------------------------------------------------------
PY = sys.executable


def spawn_sleeper(seconds: float):
    return subprocess.Popen(
        [PY, "-c", f"import time; time.sleep({seconds})"])


t0 = time.time()
sleeper = spawn_sleeper(1.5)
ok = single._wait_for_process_exit(sleeper.pid, 10)
waited = time.time() - t0
check("进程退出后返回 True", ok)
check("确实等到了它退出（≥1.2 秒）", waited >= 1.2, f"{waited:.2f}s")
sleeper.wait(timeout=5)

sleeper = spawn_sleeper(3.0)
t0 = time.time()
ok = single._wait_for_process_exit(sleeper.pid, 0.5)
check("超时仍未退出时返回 False", ok is False, f"{time.time() - t0:.2f}s")
sleeper.kill()
sleeper.wait(timeout=5)


# --------------------------------------------------------------------------
print("\n[C] 真双进程交接")
# --------------------------------------------------------------------------

HOLDER = r'''
import sys, time
sys.path.insert(0, r".")
from vidslim import single
g = single.SingleInstance(port=int(sys.argv[1]))
assert g.acquire()
print("HOLDING", flush=True)
time.sleep(float(sys.argv[2]))
g.set_handler(lambda: None)   # 场景 B 用得上：让它能应答握手
time.sleep(2.0)
g.close()
'''

CHILD = r'''
import sys, time
sys.path.insert(0, r".")
from vidslim import single
single._RESTART_WAIT = float(sys.argv[2])
t0 = time.time()
g = single.SingleInstance(port=int(sys.argv[1]))
ok = g.acquire()
print("RESULT", ok, round(time.time() - t0, 2), flush=True)
g.close()
'''

holder_py = os.path.join(TMP, "holder.py")
child_py = os.path.join(TMP, "child.py")
open(holder_py, "w", encoding="utf-8").write(HOLDER)
open(child_py, "w", encoding="utf-8").write(CHILD)


def handover(label: str, port: int, hold: float, wait: float,
             expect_ok: bool) -> None:
    print(f"  [{label}]")
    holder = subprocess.Popen([PY, holder_py, str(port), str(hold)],
                              stdout=subprocess.PIPE, text=True, encoding="utf-8")
    line = holder.stdout.readline().strip()
    check("旧进程占住端口", line == "HOLDING", line)

    env = os.environ.copy()
    env[single.RESTART_ENV] = str(holder.pid)
    child = subprocess.run([PY, child_py, str(port), str(wait)], env=env,
                           capture_output=True, text=True, encoding="utf-8",
                           timeout=60)
    text = (child.stdout or "").strip().splitlines()
    text = text[-1] if text else (child.stderr or "")[-200:]
    got_ok = text.startswith("RESULT True")
    check(f"新进程 acquire = {expect_ok}", got_ok == expect_ok, text)
    if expect_ok and got_ok:
        waited = float(text.split()[2])
        check("确实等了旧进程才抢到", waited >= 1.0, f"{waited}s")
    holder.wait(timeout=30)


handover("A 旧进程正常退出 → 新进程接手", 52100, 1.0, 10, True)
handover("B 旧进程赖着不走 → 新进程让位", 52101, 3.0, 1.0, False)


# --------------------------------------------------------------------------
shutil.rmtree(TMP, ignore_errors=True)
print("\n结果：" + ("全部通过" if not FAILS else f"{len(FAILS)} 项失败 {FAILS}"))
sys.exit(0 if not FAILS else 1)

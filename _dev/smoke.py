# -*- coding: utf-8 -*-
"""
冒烟测试：双击那个 exe 之后，用户实际看到什么。

（2026-12-18 正名：原名 verify_startup.py，做的事就是冒烟测试 ——
起 exe、看活不活。与回归测试（_dev/t.py all）的分工：
  · t.py all   → 回归，验证功能逻辑（64 个测试、约 160 秒）
  · smoke.py   → 冒烟，验证"打包出来的 exe 能不能正常起来"）

盯三件事：
  1. 有没有黑窗 —— 枚举屏幕上所有可见的控制台窗口，看有没有属于本进程的
     （我们主动 AllocConsole 开了一个，但必须已经藏起来，一个都不能露）
  2. 启动不崩 —— 连开 N 次，每次都要活过 4 秒
  3. 标准句柄是有效的 —— 看程序自己写进 logs\\stderr.log 的记录

用法：_dev/venv313/Scripts/python.exe _dev/smoke.py [次数]
（旧名 verify_startup.py 仍可用，是转发到这个文件的兼容壳）
"""

import ctypes
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
EXE = os.path.join(ROOT, "VidSlim.exe")
LOG = os.path.join(ROOT, "logs", "stderr.log")

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)

WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                 ctypes.c_void_p)
u32.EnumWindows.argtypes = [WNDENUMPROC, ctypes.c_void_p]
u32.EnumWindows.restype = ctypes.c_bool
u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
u32.IsWindowVisible.restype = ctypes.c_bool
u32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
u32.GetClassNameW.restype = ctypes.c_int
u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p,
                                         ctypes.POINTER(ctypes.c_ulong)]
u32.GetWindowThreadProcessId.restype = ctypes.c_ulong
u32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
u32.GetWindowTextW.restype = ctypes.c_int

FAILED = 0
CHECKED = 0

WM_CLOSE = 0x0010
u32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                             ctypes.c_void_p, ctypes.c_void_p]
u32.PostMessageW.restype = ctypes.c_bool
u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p,
                                         ctypes.POINTER(ctypes.c_ulong)]
u32.GetWindowThreadProcessId.restype = ctypes.c_ulong


def close_gracefully(proc) -> bool:
    """
    让 exe 走正常退出流程（不到非发 WM_CLOSE 不可时不用它）。

    优先发「VIDSLIM/QUIT」口令：进程收到后走托盘菜单「退出」同一条清理
    路径，写 clean 标记，不会被下次启动判成闪退。口令没被确认
    （实例还没监听、或端口被别的程序占了）才退回 PostMessage WM_CLOSE
    那套——但本程序点 × 是"隐藏到托盘"，WM_CLOSE 基本不会让进程退出。
    """
    try:
        from vidslim import single as single_mod
        if single_mod.SingleInstance.send_quit():
            try:
                proc.wait(timeout=15)
                return True
            except subprocess.TimeoutExpired:
                pass
    except Exception:
        pass
    return _wm_close(proc)


def _wm_close(proc) -> bool:
    """旧的 WM_CLOSE 退路：点 × 只会隐藏到托盘，多半超时。"""
    hwnds = []

    def _cb(hwnd, _l):
        p = ctypes.c_ulong(0)
        u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(p))
        if p.value == proc.pid and u32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            hwnds.append(hwnd)
        return True

    cb = WNDENUMPROC(_cb)
    u32.EnumWindows(cb, None)
    del cb
    for hwnd in hwnds:
        u32.PostMessageW(ctypes.c_void_p(hwnd), WM_CLOSE, None, None)
    try:
        proc.wait(timeout=3)
        return True
    except subprocess.TimeoutExpired:
        return False


def reset_heartbeat(note: str) -> None:
    """
    把心跳标成"正常退出"。

    必须在**杀掉进程之后、下一个进程启动之前**立刻做，否则下一轮启动会
    看到脏心跳、归档一个 crash_NN.log。（踩过：一轮 3 次的验证攒下好几个
    假崩溃档案，比真故障还难查。）

    2026-09-27 起**不再弹窗提示**了，所以误报不会再来烦用户；但档案照样
    会占掉 30 个槽位之一，把真的挤掉 —— 所以这个复位还是得做。
    """
    hb = os.path.join(ROOT, "logs", "heartbeat.json")
    if not os.path.exists(hb):
        return
    try:
        with open(hb, "w", encoding="utf-8") as fh:
            fh.write(f'{{"clean": true, "ts": 0, "note": "{note}"}}\n')
    except OSError:
        pass


def visible_console_windows(pid):
    """找出属于 pid 的、还看得见的控制台窗口（黑窗）。"""
    found = []
    pid_box = ctypes.c_ulong(0)

    def _cb(hwnd, _l):
        if not u32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            return True
        buf = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(ctypes.c_void_p(hwnd), buf, 256)
        if buf.value != "ConsoleWindowClass":
            return True
        u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd),
                                     ctypes.byref(pid_box))
        if int(pid_box.value) == pid:
            title = ctypes.create_unicode_buffer(256)
            u32.GetWindowTextW(ctypes.c_void_p(hwnd), title, 256)
            found.append((int(hwnd), title.value))
        return True

    cb = WNDENUMPROC(_cb)
    u32.EnumWindows(cb, None)
    del cb
    return found


def other_instances(exclude_pid=None):
    """列出还活着的 VidSlim.exe（排除我们自己刚起的那个）。"""
    out = []
    try:
        # 不传 text=True：tasklist 在中文系统上吐 GBK，硬按 utf-8 解会炸
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq VidSlim.exe",
                            "/FO", "CSV", "/NH"],
                           capture_output=True, timeout=20)
    except Exception:
        return out
    raw = r.stdout
    try:
        text = raw.decode("gbk")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", "replace")
    for line in text.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower().startswith("vidslim.exe"):
            try:
                pid = int(parts[1])
            except ValueError:
                continue
            if pid != exclude_pid:
                out.append(pid)
    return out


def kill_leftovers():
    """
    开跑前清掉残留实例。

    为什么必须先清：程序有**单实例保护**，已经有实例在跑时新的那个会
    立刻正常退出（退出码 0）。不清的话每一轮都会被记成"启动就崩" ——
    上一版脚本就因为这个误报了 4 次。

    优先发「正常退出」口令（不产生崩溃归档），确认关不掉才硬杀。
    """
    leftovers = other_instances()
    if not leftovers:
        return 0
    try:
        from vidslim import single as single_mod
        if single_mod.SingleInstance.send_quit():
            deadline = time.time() + 15
            while time.time() < deadline and other_instances():
                time.sleep(0.5)
            if not other_instances():
                return len(leftovers)
    except Exception:
        pass
    subprocess.run(["taskkill", "/F", "/IM", "VidSlim.exe"],
                   capture_output=True, timeout=20)
    time.sleep(1.5)
    return len(leftovers)


def main():
    global FAILED
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    if not os.path.exists(EXE):
        print(f"找不到 {EXE}，先打包")
        return 1

    killed = kill_leftovers()
    if killed:
        print(f"（先清掉 {killed} 个残留实例 —— 不清理它们会让新进程"
              f"被单实例保护挡掉，看起来像崩溃）")

    before = os.path.getsize(LOG) if os.path.exists(LOG) else 0
    print(f"启动 {rounds} 轮，每轮看：活没活着 / 有没有黑窗 / 句柄有没有效\n")

    for i in range(1, rounds + 1):
        proc = subprocess.Popen([EXE], cwd=ROOT)
        time.sleep(4.0)                      # 够它起来并进入主循环
        rc = proc.poll()
        alive = rc is None
        cons = visible_console_windows(proc.pid) if alive else []

        if not alive:
            still = other_instances(exclude_pid=proc.pid)
            if still:
                print(f"  第 {i:2d} 轮：⚠ 已被单实例保护挡掉"
                      f"（还有 {len(still)} 个实例在跑：{still[:3]}）")
            else:
                print(f"  第 {i:2d} 轮：✗ 进程没了（退出码 {rc}）—— 启动就崩了")
                FAILED += 1
        elif cons:
            print(f"  第 {i:2d} 轮：✗ 活着，但有 {len(cons)} 个可见黑窗 "
                  f"{cons[:2]}")
            FAILED += 1
        else:
            print(f"  第 {i:2d} 轮：✓ 活着（pid {proc.pid}）、没有黑窗")

        if alive:
            # 先发「正常退出」口令（进程自己走清理路径）；没确认就强杀，
            # 强杀之后立刻把心跳标成正常退出，免得下一轮误判成闪退归档。
            if not close_gracefully(proc):
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                reset_heartbeat("启动验证：本轮结束")
        time.sleep(1.0)

    # 句柄到底有效吗 —— 程序自己把结论写进日志了
    print("\n程序记录的启动情况（logs\\stderr.log 尾部）：")
    if os.path.exists(LOG):
        with open(LOG, "r", encoding="utf-8", errors="replace") as fh:
            fh.seek(before)
            tail = fh.read()
        keep = [ln for ln in tail.splitlines()
                if ("修复前" in ln or "启动 ===" in ln or "本次修复" in ln)]
        for line in keep[-rounds * 3:]:
            print("   " + line.strip())
        if not keep:
            print("   （日志里没有新的启动记录 —— 说明进程没能走到写日志那一步）")
            FAILED += 1

    # 只有最后一轮走了强杀路径才会留下脏心跳，那一步已经复位过了；
    # 正常退出时这里不能再写 —— 会把程序写的正常退出标记覆盖掉。
    print("\n退出方式：优先走正常退出口令（单实例端口），未确认才强杀")

    print(f"\n结果：{'全部通过' if not FAILED else f'{FAILED} 项失败'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())

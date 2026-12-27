# -*- coding: utf-8 -*-
"""
打包版验收：切界面语言 → 点「立即重启」→ **全程只能有一个窗口**。

来历（2026-10-25）：`_restart_app()` 里调了不存在的 `_quit()`，异常被 Tk 吞掉，
旧进程不退出、端口已释放，新进程当上"第一个" → 用户看到两个窗口
（一个简体一个英文）。这个脚本就是按用户当时的操作复现一遍，然后数窗口。

断言：
  A. 重启全程同时可见的主窗口数**从不超过 1**
  B. 最后只剩 1 个进程、1 个窗口，且是新进程
  C. 语言真的落盘了（读 runtime.json）

窗口坐标来自固定版式（560x530 的配置窗口）：语言下拉 (200,118)、
菜单第 2 项「繁體中文」(60,171)、保存 (541,534)。改版式要同步改这里。
"""

import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EXE = r"./VidSlim.exe"
RUNTIME = r"./runtime.json"
SHOT = r"./_dev\_shots\restart_after.png"
user32 = ctypes.windll.user32
FAILS = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  [OK] " if ok else "  [!!] ") + label + (f"　{detail}" if detail else ""))
    if not ok:
        FAILS.append(label)


def pids() -> set:
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                         text=True, encoding="gbk", errors="replace").stdout
    found = set()
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if parts and parts[0].lower() == "vidslim.exe":
            found.add(int(parts[1]))
    return found


def all_windows(pidset: set) -> list:
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _l):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value in pidset and user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            out.append((hwnd, buf.value, p.value))
        return True

    user32.EnumWindows(cb, 0)
    return out


def main_windows(pidset: set) -> list:
    """只算主窗口（标题以 VidSlim 开头）—— 双实例说的就是它。"""
    return [w for w in all_windows(pidset) if w[1].startswith("VidSlim")]


def rect(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def click(x: int, y: int, times: int = 1) -> None:
    user32.SetCursorPos(x, y)
    time.sleep(0.12)
    for _ in range(times):
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.22)


def press_enter() -> None:
    user32.keybd_event(0x0D, 0, 0, 0)
    user32.keybd_event(0x0D, 0, 2, 0)


def kill_all() -> None:
    subprocess.run(["taskkill", "/F", "/IM", "VidSlim.exe"], capture_output=True)
    time.sleep(0.8)


def reset_heartbeat(note: str) -> None:
    """
    强杀之后必须把心跳写成 clean —— 否则下次启动会判定"上次闪退"，
    归档一份假 crash 档案（历史易错点见 CHANGELOG.md 附录 A5.4）。
    """
    hb = r"./logs\heartbeat.json"
    try:
        os.makedirs(os.path.dirname(hb), exist_ok=True)
        with open(hb, "w", encoding="utf-8") as fh:
            fh.write(f'{{"clean": true, "ts": 0, "note": "{note}"}}\n')
    except OSError:
        pass


def restore_language(code: str) -> None:
    try:
        data = json.load(open(RUNTIME, encoding="utf-8"))
        if data.get("language") != code:
            data["language"] = code
            json.dump(data, open(RUNTIME, "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
            print(f"  已把语言还原为 {code}")
    except Exception as exc:
        print("  [警告] 语言没还原成功：", exc)


def main() -> int:
    from PIL import ImageGrab

    kill_all()
    original = json.load(open(RUNTIME, encoding="utf-8")).get("language", "zh-CN")
    target = "zh-TW" if original != "zh-TW" else "zh-CN"
    menu_index = ("zh-CN", "zh-TW").index(target)      # 下拉里的第几项（0 起）
    print(f"语言 {original} → {target}")

    proc = subprocess.Popen([EXE], cwd=r".")
    main_hwnd = 0
    for _ in range(60):
        wins = main_windows({proc.pid})
        if wins:
            main_hwnd = wins[0][0]
            break
        time.sleep(0.4)
    check("主窗口已出现", bool(main_hwnd), f"pid={proc.pid}")
    if not main_hwnd:
        kill_all()
        return 1
    time.sleep(1.6)                 # 等它把"上次位置"套上去再量
    left, top, right, bottom = rect(main_hwnd)
    user32.SetForegroundWindow(main_hwnd)
    time.sleep(0.7)

    # --- 打开应用配置 ---
    dialogs = []
    for attempt in range(3):
        click(left + 55, top + 59, times=2 if attempt else 1)
        for _ in range(10):
            dialogs = [w for w in all_windows({proc.pid}) if w[0] != main_hwnd]
            if dialogs:
                break
            time.sleep(0.25)
        if dialogs:
            break
    check("应用配置窗口已打开", bool(dialogs), dialogs[0][1] if dialogs else "")
    if not dialogs:
        kill_all()
        reset_heartbeat("重启验收：中途退出")
        return 1
    st = dialogs[0][0]
    s_left, s_top, s_right, s_bottom = rect(st)
    user32.SetForegroundWindow(st)
    time.sleep(0.6)

    # --- 改语言 ---
    click(s_left + 200, s_top + 118)
    time.sleep(0.7)
    click(s_left + 60, s_top + 144 + 24 * menu_index)
    time.sleep(0.5)

    # --- 保存 → 重启确认框 → 回车 ---
    click(s_left + 541, s_top + 534)
    time.sleep(0.9)
    confirm = [w for w in all_windows({proc.pid}) if w[0] not in (main_hwnd, st)]
    check("出现重启确认框", bool(confirm), confirm[0][1] if confirm else "")
    if not confirm:
        kill_all()
        reset_heartbeat("重启验收：中途退出")
        restore_language(original)
        return 1
    user32.SetForegroundWindow(confirm[0][0])
    time.sleep(0.6)
    press_enter()

    # --- 观察全程 ---
    t0 = time.time()
    max_windows = 0
    timeline = []
    ps, ws = set(), []
    while time.time() - t0 < 25:
        ps = pids()
        ws = main_windows(ps)
        max_windows = max(max_windows, len(ws))
        timeline.append((round(time.time() - t0, 1), len(ps), len(ws)))
        if len(ps) == 1 and len(ws) == 1 and time.time() - t0 > 1.5:
            time.sleep(2.0)         # 再盯两秒，防止第二个待会儿才冒出来
            ps = pids()
            ws = main_windows(ps)
            if len(ps) == 1 and len(ws) == 1:
                break
        time.sleep(0.25)

    for row in timeline[::5]:
        print("    t=%4ss 进程%d 窗口%d" % row)
    check("重启全程同时最多 1 个窗口", max_windows <= 1, f"峰值 {max_windows}")
    check("最终只剩 1 个进程", len(ps) == 1, f"{sorted(ps)}")
    check("最终只剩 1 个窗口", len(ws) == 1)
    check("换成了新进程", bool(ps) and proc.pid not in ps,
          f"旧 {proc.pid} → 新 {sorted(ps)}")
    after = json.load(open(RUNTIME, encoding="utf-8")).get("language")
    check("语言已落盘", after == target, str(after))

    if ws:
        try:
            ImageGrab.grab(bbox=rect(ws[0][0])).save(SHOT)
            print("  重启后窗口截图 →", SHOT)
        except Exception:
            pass

    kill_all()
    reset_heartbeat("重启验收：跑完收尾")
    restore_language(original)
    print("\n结果：" + ("全部通过" if not FAILS else f"{len(FAILS)} 项失败 {FAILS}"))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())

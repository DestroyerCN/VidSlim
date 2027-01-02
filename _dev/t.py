#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
按改动范围选测，不无脑跑全量。

用法（在 . 下）：
    ./_dev/venv313/Scripts/python.exe _dev/t.py            自动判断改了什么
    ./_dev/venv313/Scripts/python.exe _dev/t.py fe         只测界面
    ./_dev/venv313/Scripts/python.exe _dev/t.py be         只测数据/引擎层
    ./_dev/venv313/Scripts/python.exe _dev/t.py i18n       只测多语言
    ./_dev/venv313/Scripts/python.exe _dev/t.py icon       图标/纯样式，只校验组装
    ./_dev/venv313/Scripts/python.exe _dev/t.py all        全量（发版 / 排查回归）

为什么分组：全量约 160 秒，大头是 test_crash_log(43s)、
test_ui_overflow(35s)、test_i18n_ui(24s) —— 这三个都跟界面/进程启动有关。
改个 SVG 路径要等两分半没有意义。
"""

import io
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEV = os.path.join(ROOT, "_dev")
PY = os.path.join(DEV, "venv313", "Scripts", "python.exe")

# ---- 分组 ---------------------------------------------------------------
# 界面：要把窗口真的开起来量像素，慢
UI = ["test_ui_overflow.py", "test_i18n_ui.py",
      # 清理按钮两段式确认（2026-12-14）
      "test_clean_confirm.py"]
# 多语言：静态扫源码，快；但改了文案必跑
I18N = ["test_i18n_static.py", "test_i18n_ui.py"]
# 数据/配置层：规则、运行时配置、任务队列、迁移
DATA = ["test_presets.py", "test_runtime.py", "test_jobstore.py",
        "test_migrate.py", "test_rule_manual_save.py", "test_safe_output.py",
        "test_cache.py", "test_reuse.py",
        # 重新添加失败视频 + 同路径任务共存（2026-12-14）
        "test_retry_failed_videos.py",
        # 拖拽文件建任务 + 同路径任务共存（2026-12-18）
        "test_drop_files_task.py"]
# 引擎：扫描/采样/编码/并发
ENGINE = ["test_engine.py", "test_engine_parallel.py", "test_encode.py",
          "test_fixtures.py", "test_changes.py", "test_failure.py",
          "test_encoder_support.py", "test_hwstats.py",
          # 状态机回归：hold 分支泄漏、扫描清压缩标志（code review S-2/S-3）
          "test_engine_state.py",
          # 进度条口径：分母只算要压的、勾选变化要跟
          "test_progress_total.py"]
# 队列链路
QUEUE = ["test_queue_flow.py", "test_queue_run.py", "test_job_rule.py",
         "test_scan_cancel.py",
         # 全部加入压缩任务（批量入队）
         "test_enqueue_all_drafts.py",
         # 清空未勾选的待执行任务
         "test_clear_unchecked.py"]
# 环境检查（2026-12-27）：check() 结构 + 移除只删两个 exe + 解压找 exe
ENVCHECK = ["test_envcheck.py"]
# 进程/崩溃：最慢，只在动 logger / 启动流程时跑
CRASH = ["test_crash_log.py"]
# 自动关机：状态机 + 浮窗。**这个测试开头就把 shutdown_system 打了桩**，
# 跑多少次都不会真关机（2026-12-06 的教训，见 test_autoshutdown.py 文件头）
SHUTDOWN = ["test_autoshutdown.py"]
# 冒烟测试：起打包出来的 exe，看活不活、有没有黑窗。
# **不进 all** —— 它要启动 exe（慢、且打包后才有效），与"回归测试"
# 是两回事：t.py all 验功能逻辑，smoke 验"exe 能不能起来"
# （2026-12-18 正名：原名 verify_startup.py，做的事就是冒烟测试）。
SMOKE = ["smoke.py"]

# 漏网之鱼：目录里有、但上面没登记进任何分组的测试。
#
# 为什么需要这个：分组是手工维护的，新写的测试忘了登记就永远不会
# 被 `all` 跑到 —— 2026-12-13 一查，59 个测试文件里只有 25 个在 all 里，
# 34 个（含当天新加的编码器参数检查）都在裸奔。
# 与其指望每次都记得登记，不如让程序自己发现：没登记的一律并进 all，
# 并在开头打一行警告，提醒去补分组。
_KNOWN = set(UI + I18N + DATA + ENGINE + QUEUE + CRASH + SHUTDOWN + ENVCHECK)
try:
    _FOUND = sorted(
        f for f in os.listdir(DEV)
        if f.startswith("test_") and f.endswith(".py"))
    LOST = [f for f in _FOUND if f not in _KNOWN]
except OSError:
    LOST = []

GROUPS = {
    "fe": UI,
    "i18n": I18N,
    "be": DATA,
    "engine": ENGINE,
    "queue": QUEUE,
    "crash": CRASH,
    "shutdown": SHUTDOWN,
    # 冒烟（起 exe）—— 不进 all，要单独跑：t.py smoke
    "smoke": SMOKE,
    "env": ENVCHECK,
    # all 要去重：test_i18n_ui.py 同时在 UI 和 I18N 里，
    # 不去重会跑两遍（多耗约 24 秒，还会让"要跑 N 个"这个数虚高）
    "all": list(dict.fromkeys(
        UI + I18N + DATA + ENGINE + QUEUE + CRASH + SHUTDOWN + ENVCHECK + LOST)),
}

# ---- 按文件路径推断该测哪组 --------------------------------------------
# 键是改了哪个目录/文件，值是必须跑的分组
RULES = [
    ("vidslim/web/",            ["fe"]),
    ("vidslim/i18n_strings.py", ["i18n"]),
    ("vidslim/i18n.py",         ["i18n"]),
    ("vidslim/presets.py",      ["be", "queue"]),
    ("vidslim/runtime.py",      ["be"]),
    ("vidslim/config.py",       ["be", "engine"]),
    ("vidslim/cache.py",        ["be", "engine"]),
    ("vidslim/jobstore.py",     ["be", "queue"]),
    ("vidslim/engine.py",       ["engine", "queue"]),
    ("vidslim/encoder.py",      ["engine"]),
    ("vidslim/bridge.py",       ["be", "queue"]),
    ("vidslim/logger.py",       ["crash"]),
    ("vidslim/web_app.py",      ["fe", "shutdown"]),
    ("vidslim/autoshutdown.py", ["shutdown"]),
    ("vidslim/datafiles.py",    ["be"]),
]


def changed_files(minutes=60):
    """
    判断"最近改了什么"。

    . 不是 git 仓库，所以按**修改时间**推断：
    取最近 N 分钟内动过的源码文件（默认 60 分钟，覆盖一次连续改动）。
    宁可多测也不少测 —— 时间窗内的都算。
    窗口别开太大，否则连续开发几小时后会把全量都选上。
    """
    cutoff = time.time() - minutes * 60
    # index.html 是 web_build 拼出来的产物，每次组装都变，
    # 把它算进"改动"会让判断失去意义 —— 只认源文件
    GENERATED = {"vidslim/web/index.html"}
    hits = []
    for base, dirs, names in os.walk(os.path.join(ROOT, "vidslim")):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules")]
        for fn in names:
            if not fn.endswith((".py", ".js", ".css", ".html")):
                continue
            full = os.path.join(base, fn)
            rel = os.path.relpath(full, ROOT).replace("\\", "/")
            if rel in GENERATED:
                continue
            try:
                if os.path.getmtime(full) < cutoff:
                    continue
            except OSError:
                continue
            hits.append(rel)
    return sorted(hits)


def decide(files):
    """把改动文件映射成分组集合。"""
    picked = []
    for f in files:
        for prefix, groups in RULES:
            if f.startswith(prefix) or f == prefix:
                for g in groups:
                    if g not in picked:
                        picked.append(g)
                break
    return picked


def run_one(name, quiet=True):
    path = os.path.join(DEV, name)
    if not os.path.exists(path):
        return None
    t0 = time.time()
    r = subprocess.run([PY, path], cwd=DEV,
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    dt = time.time() - t0
    ok = r.returncode == 0
    tail = ""
    if not ok:
        lines = [l for l in (r.stdout + r.stderr).strip().splitlines() if l.strip()]
        tail = "\n".join("      " + l for l in lines[-6:])
    return name, ok, dt, tail


def main():
    args = sys.argv[1:]
    if args:
        key = args[0]
        if key not in GROUPS:
            print("不认识的分组：%s\n可用：%s" % (key, " / ".join(GROUPS)))
            return 2
        groups = [key]
        why = "手动指定 " + key
    else:
        files = changed_files()
        if not files:
            print("没有 git 记录，无法自动判断。手动指定分组：")
            print("  " + " / ".join(k for k in GROUPS if k != "all"))
            return 2
        groups = decide(files)
        why = "按改动判断（%d 个文件）" % len(files)
        for f in files:
            print("  改: " + f)
        if not groups:
            print("改动不落在已知目录（可能是文档/脚本），跳过测试。")
            return 0

    names = []
    for g in groups:
        for n in GROUPS[g]:
            if n not in names:
                names.append(n)

    print("\n测试组：%s   （%s）" % (" + ".join(groups), why))
    print("要跑 %d 个文件\n" % len(names))

    # 没登记进分组的测试会并进 all。每次都提一句，免得一直没人补。
    if LOST and "all" in groups:
        print("⚠ 有 %d 个测试没登记进任何分组，已并入 all：" % len(LOST))
        for f in LOST:
            print("    " + f)
        print("  建议补进 _dev/t.py 的对应分组\n")

    failed = []
    total = 0.0
    for n in names:
        res = run_one(n)
        if res is None:
            continue
        name, ok, dt, tail = res
        total += dt
        mark = "过" if ok else "失败"
        print("  %-32s %5.1fs  %s" % (name, dt, mark))
        if not ok:
            failed.append((name, tail))

    print("\n耗时 %.1fs" % total)
    if failed:
        print("\n失败 %d 个：" % len(failed))
        for name, tail in failed:
            print("  " + name)
            if tail:
                print(tail)
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

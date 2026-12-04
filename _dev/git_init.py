#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
VidSlim 版本控制初始化。

用法（在 D:\\VidSlim 下）：
    ./_dev/venv313/Scripts/python.exe _dev/git_init.py           看会提交什么，不真做
    ./_dev/venv313/Scripts/python.exe _dev/git_init.py --do      真初始化 + 提交
    ./_dev/venv313/Scripts/python.exe _dev/git_init.py --push    提交完再推送到远程

为什么先 dry-run：要提交的内容必须人工核对一遍，
尤其别把大文件或带私人路径的配置提进去。
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REMOTE_SSH = "git@github.com:DestroyerCN/Vidslim.git"
REMOTE_HTTPS = "https://github.com/DestroyerCN/Vidslim.git"

# 提交前必须确认这些文件不在待提交列表里
FORBIDDEN = [
    "testvideo/", "bin/ffmpeg", "bin/ffprobe", "_internal/", "runtimes/",
    "VidSlim.exe", "vidslim/web/index.html",
    "runtime.json", "rules.json", "queue.json", "state.json", "cache.json",
]
# 单文件上限：超过这个大小就停下来问
MAX_MB = 5


def run(args, check=True, capture=True):
    return subprocess.run(args, cwd=ROOT, text=True, encoding="utf-8",
                          errors="replace",
                          capture_output=capture, check=check)


def main():
    do = "--do" in sys.argv
    push = "--push" in sys.argv

    # ---- 1 环境检查 ----
    if run(["git", "--version"]).returncode != 0:
        print("找不到 git")
        return 2

    name = run(["git", "config", "user.name"]).stdout.strip()
    mail = run(["git", "config", "user.email"]).stdout.strip()
    print("git 身份：%s <%s>" % (name or "未配置", mail or "未配置"))
    if not name or not mail:
        print("先配：git config --global user.name / user.email")
        return 2

    if not os.path.exists(os.path.join(ROOT, ".gitignore")):
        print("缺 .gitignore，先别初始化")
        return 2

    # ---- 2 初始化 ----
    # 预演也得先有 .git 才能算准（要读 .gitignore 规则）。
    # init 只在目录里加一个隐藏的 .git 文件夹，不动任何现有文件，
    # 不想要了直接删掉 .git 即可，也不会影响程序运行。
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        print("\n[1/4] git init（只加 .git 目录，不动现有文件）")
        run(["git", "init", "-q"])
        run(["git", "branch", "-M", "main"], check=False)
    else:
        print("\n[1/4] 已有 .git，跳过 init")

    # ---- 3 预演：看会提交什么 ----
    print("\n[2/4] 检查待提交内容")
    run(["git", "add", "-An"], check=False)         # dry-run 版 add
    # -uall：把目录展开成一个个文件，否则只看得到 "vidslim/" 这种汇总项
    out = run(["git", "status", "--porcelain", "-uall"]).stdout
    staged = [l[3:].strip().strip('"') for l in out.splitlines() if l.strip()]

    if not staged:
        print("  没有待提交的文件")
        return 0

    # 逐个查大小
    total = 0
    big = []
    for rel in staged:
        full = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.isfile(full):
            continue
        mb = os.path.getsize(full) / 1048576.0
        total += mb
        if mb > MAX_MB:
            big.append((rel, mb))

    print("  待提交 %d 个文件，合计 %.1f MB" % (len(staged), total))

    # ---- 4 危险检查 ----
    bad = [f for f in staged
           if any(f.startswith(x) or x in f for x in FORBIDDEN)]
    if bad:
        print("\n  !! 这些不该提交，先修 .gitignore：")
        for b in bad[:10]:
            print("     " + b)
        return 1
    if big:
        print("\n  !! 这些文件超过 %d MB，确认要提交吗：" % MAX_MB)
        for rel, mb in big:
            print("     %-50s %.1f MB" % (rel, mb))
        return 1
    print("  没有大文件、没有私人配置，可以提交")

    if not do:
        print("\n（预演结束。加 --do 才真的初始化和提交）")
        print("\n样例，前 15 个：")
        for s in staged[:15]:
            print("  " + s)
        return 0

    # ---- 5 真提交 ----
    print("\n[3/4] 提交")
    run(["git", "add", "-A"])
    msg = (
        "chore: 初始化仓库\n"
        "\n"
        "VidSlim 是批量视频压缩工具（Python + WebView2 界面 + ffmpeg）。\n"
        "本次提交的是源码基线：\n"
        "  vidslim/       程序源码（引擎、界面、桥接、多语言）\n"
        "  _dev/          构建脚本、测试脚本、回归用例\n"
        "  VidSlim_devdocs/  开发记录（改动史、决策理由、踩过的坑）\n"
        "\n"
        "不入库：跑批素材 testvideo/（52GB）、ffmpeg 二进制、\n"
        "打包产物、运行配置与缓存（含本地素材路径）。\n"
        "\n"
        "由 WorkBuddy 协助整理。\n"
    )
    r = subprocess.run(["git", "commit", "-q", "-F", "-"], cwd=ROOT,
                       input=msg, text=True, encoding="utf-8",
                       capture_output=True)
    if r.returncode != 0:
        print("  提交失败：" + (r.stderr or r.stdout)[:400])
        return 1
    print("  已提交：" + run(["git", "log", "--oneline", "-1"]).stdout.strip())

    # ---- 6 远程 ----
    print("\n[4/4] 配置远程")
    have = run(["git", "remote", "get-url", "origin"], check=False)
    if have.returncode == 0:
        print("  origin 已存在：" + have.stdout.strip())
    else:
        run(["git", "remote", "add", "origin", REMOTE_SSH], check=False)
        print("  已添加 origin -> " + REMOTE_SSH)

    if push:
        print("\n推送中……")
        r = subprocess.run(["git", "push", "-u", "origin", "main"], cwd=ROOT,
                           text=True, encoding="utf-8", errors="replace",
                           capture_output=True)
        print((r.stdout + r.stderr).strip()[:600] or "（无输出）")
        return 0 if r.returncode == 0 else 1

    print("\n没推送。要推的时候：")
    print("  git push -u origin main")
    print("\n用 HTTPS 的话远程改成：")
    print("  git remote set-url origin " + REMOTE_HTTPS)
    return 0


if __name__ == "__main__":
    sys.exit(main())

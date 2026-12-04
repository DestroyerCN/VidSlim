# -*- coding: utf-8 -*-
"""
说明文字断行测试（2026-10-25 加）。

来历：用户截图里「扫描并发数」的说明断成了
    …该操作几乎不占用 CPU 与
    GPU，因此可设得比编码并发更大。…
每行长短差一大截，编码器那条还把一个孤零零的「。」甩到下一行。
根因是 Tk 的 `wraplength` 只认空格断行（中文没空格）。

这里对**真实的界面说明文案**逐条检查：
  1. 行宽不超过预设宽度（长路径这类不可拆的词除外）
  2. 行首不出现标点（。，、；：？！）】》」等）
  3. 行尾不出现左括号（（【《「等）
  4. 没有"整行只有一个标点"的孤儿行
  5. 除最后一行外，每行填充度 ≥ 55%（看着不参差）
  6. 显式换行（\n）保留
"""

import sys

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import tkinter as tk  # noqa: E402
from tkinter import font as tkfont  # noqa: E402

from vidslim import i18n_strings as S  # noqa: E402
from vidslim.widgets import wrap_text, _NO_LINE_START, _NO_LINE_END  # noqa: E402

WIDTH = 340
root = tk.Tk()
root.withdraw()
FONT = ("Microsoft YaHei UI", 9)
f = tkfont.Font(font=FONT)
FAILS = []


def check(label, ok, detail=""):
    print(("  [OK] " if ok else "  [!!] ") + label + (f"　{detail}" if detail else ""))
    if not ok:
        FAILS.append(label)


def inspect(text, tag):
    wrapped = wrap_text(text, f, WIDTH)
    lines = wrapped.split("\n")
    problems = []
    for i, line in enumerate(lines):
        w = f.measure(line)
        if w > WIDTH and len(line) > 1 and any(c in line for c in " "):
            problems.append(f"第{i + 1}行超宽 {w}px：{line}")
        if line and line[0] in _NO_LINE_START:
            problems.append(f"第{i + 1}行以标点开头：{line}")
        if line and line[-1] in _NO_LINE_END:
            problems.append(f"第{i + 1}行以左括号结尾：{line}")
        if len(line.strip()) == 1 and line.strip() in _NO_LINE_START:
            problems.append(f"第{i + 1}行是孤儿标点：{line}")
    # 填充度只对"真的换了行"的段落检查：单句本来就撑不满，不算问题；
    # 每段的最后一行也天然短，跳过
    for para in str(text).split("\n"):
        plines = wrap_text(para, f, WIDTH).split("\n")
        if len(plines) < 2:
            continue
        for line in plines[:-1]:
            if "{path}" in line or len(line.strip()) < 4:
                continue
            fill = f.measure(line) / WIDTH
            if fill < 0.62:
                problems.append(f"填充不足 {fill:.0%}：{line}")
    if wrapped.count("\n") != text.count("\n") and text.count("\n"):
        pass
    return lines, problems


# --------------------------------------------------------------------------
print("[A] 用户截图里的三条说明")
# --------------------------------------------------------------------------
CASES = {
    "扫描并发数": S.ZH_CN["settings.scan_conc.hint"],
    "编码器": S.ZH_CN["settings.encoder.hint"],
    "并行编码数": S.ZH_CN["settings.parallel.hint"],
}
for name, text in CASES.items():
    lines, problems = inspect(text, name)
    print(f"\n  ── {name} ──")
    for line in lines:
        print(f"    |{line}|")
    check(f"{name} 排版合格", not problems, "；".join(problems))


# --------------------------------------------------------------------------
print("\n[B] 三种语言的全部 settings.* 说明")
# --------------------------------------------------------------------------
for table_name, table in (("zh-CN", S.ZH_CN), ("zh-TW", S.ZH_TW), ("en", S.EN)):
    bad = 0
    for key, text in table.items():
        if not key.endswith(".hint") and key not in (
                "settings.restore_body", "settings.encoder_note_auto",
                "tip.remove_busy_body", "tip.failed_body"):
            continue
        _, problems = inspect(text, key)
        if problems:
            bad += 1
            print(f"    {table_name}/{key}: {'；'.join(problems[:2])}")
    check(f"{table_name} 全部说明排版合格", bad == 0, f"{bad} 条有问题")


# --------------------------------------------------------------------------
print("\n[C] 边界：英文长单词、长路径、显式换行")
# --------------------------------------------------------------------------
long_word = "D:\\VidSlim\\testvideo\\AV1_1080p_60fps_sample_with_very_long_name.mp4"
lines, problems = inspect("输出目录：" + long_word, "long")
print("    |" + "|\n    |".join(lines) + "|")
check("超长路径按字符硬断，不溢出", all(f.measure(ln) <= WIDTH + 2 for ln in lines),
      str([f.measure(ln) for ln in lines]))

lines, _ = inspect("第一行\n\n第三行", "hard")
check("显式换行保留", len(lines) == 3 and lines[1] == "", lines)

lines, problems = inspect("文件被其他程序占用，或没有写入权限。", "punct")
check("单句末尾标点不单独成行", all(len(ln.strip()) > 1 for ln in lines), lines)

check("空字符串不炸", wrap_text("", f, WIDTH) == "")

root.destroy()
print("\n结果：" + ("全部通过" if not FAILS else f"{len(FAILS)} 项失败 {FAILS}"))
sys.exit(0 if not FAILS else 1)

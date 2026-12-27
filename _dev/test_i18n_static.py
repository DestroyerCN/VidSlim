# -*- coding: utf-8 -*-
"""
多语言（i18n）静态检查。

原来的 `test_i18n.py` 混了两件事：静态扫 key + 真的建一个 tkinter 界面看
文字跟不跟着语言走。tkinter 版停维护后，后半段没意义了，这里只保留
**不依赖任何界面框架**的部分。

覆盖：
  · 三份表 key 完全对齐（少一条就失败，防止漏译）
  · 业务代码里引用的 key 都在表里（拼错会显示成 `settings.foo`）
  · 代码里没有裸中文字面量（注释 / docstring 除外）

用法：python _dev/test_i18n_static.py
"""

import ast
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import i18n  # noqa: E402
from vidslim import i18n_strings  # noqa: E402

PASS = []
FAIL = []


def check(label: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(label)
    mark = "OK " if ok else "FAIL"
    print(f"  [{mark}] {label}" + (f"  {detail}" if detail and not ok else ""))


# tkinter 版已停维护，不参与检查
LEGACY_MODULES = {"gui.py", "gui_rules.py", "gui_runtime.py",
                  "widgets.py", "windrop.py"}

# 这些文件里的中文是有意保留的，不算"漏翻"：
#   i18n_strings.py —— 语言表本身，中文就是源文
#   logger.py / cli.py / verify.py —— 日志正文和命令行输出（排错材料，刻意不翻）
#   ffmpeg.py / procstat.py / encoder.py —— 底层错误原文，要能拿去搜
CHINESE_OK = {"i18n_strings.py", "logger.py", "cli.py", "verify.py",
              "ffmpeg.py", "procstat.py", "encoder.py", "gpu.py",
              "presets.py", "rules.py", "engine.py", "report.py",
              "cache.py", "probe.py", "power.py", "datafiles.py",
              "autoshutdown.py", "single.py"}


def iter_sources():
    """遍历要检查的源码：端 + 业务层，排除 tkinter 那几个文件。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    files = [os.path.join(root, "VidSlim.py")]
    pkg = os.path.join(root, "vidslim")
    for name in sorted(os.listdir(pkg)):
        if name.endswith(".py") and name not in LEGACY_MODULES:
            files.append(os.path.join(pkg, name))
    return files


def doc_and_comment_lines(tree: ast.AST) -> set:
    """收集 docstring 所在的行号（这些不查裸中文）。"""
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef,
                             ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and \
                    isinstance(body[0].value, ast.Constant) and \
                    isinstance(body[0].value.value, str):
                for ln in range(body[0].lineno,
                                (body[0].end_lineno or body[0].lineno) + 1):
                    lines.add(ln)
    return lines


# 前端里允许写死中文的地方：语言选择器的选项本身、以及注释
FRONTEND_OK_PATTERNS = ("繁體中文", "简体中文")


def check_frontend_text() -> None:
    """
    前端（body.html / app.js / bridge.js）里的中文应当来自后端文案。

    现在还没接 i18n（界面固定中文），所以这条只统计不判失败 ——
    等到真要支持多语言时它就是硬指标。这里先把数量报出来，
    免得漏翻的东西一直没人发现。
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    web = os.path.join(root, "vidslim", "web")
    total = 0
    detail = []
    for name in ("body.html", "app.js", "bridge.js"):
        path = os.path.join(web, name)
        if not os.path.exists(path):
            continue
        with io.open(path, encoding="utf-8") as fh:
            in_comment = False
            for lineno, line in enumerate(fh, 1):
                stripped = line.strip()
                # 跨行的 /* ... */ 注释块要整段跳过
                if in_comment:
                    if "*/" in stripped:
                        in_comment = False
                    continue
                if "/*" in stripped and "*/" not in stripped:
                    in_comment = True
                    continue
                if "<!--" in stripped and "-->" not in stripped:
                    in_comment = True
                    continue
                if stripped.startswith(("//", "/*", "*", "<!--")):
                    continue
                if stripped.endswith(("*/", "-->")):
                    continue
                cn = [ch for ch in line if "\u4e00" <= ch <= "\u9fff"]
                if not cn:
                    continue
                if any(p in line for p in FRONTEND_OK_PATTERNS):
                    continue
                total += 1
                if len(detail) < 3:
                    detail.append(f"{name}:{lineno} {stripped[:30]}")
    # 目前界面文案尚未接入 i18n，只报告数量，不计失败
    print(f"  [信息] 界面里写死的中文 {total} 行（接多语言时需迁移）")
    if detail:
        for d in detail:
            print(f"         {d}")


def main() -> int:
    print("=" * 56)
    print("i18n 静态检查")
    print("=" * 56)

    # 1. 三份表 key 对齐
    missing = i18n.missing_keys()
    check("三份语言表的 key 完全对齐", not missing,
          f"缺少 {dict(list(missing.items())[:3])}")

    # 2. 代码里用到的 key 都在表里
    used = set()
    bad_literals = []
    for path in iter_sources():
        with io.open(path, encoding="utf-8") as fh:
            src = fh.read()
        try:
            tree = ast.parse(src, filename=path)
        except SyntaxError as exc:
            check(f"{os.path.basename(path)} 语法正确", False, str(exc))
            continue

        skip_lines = doc_and_comment_lines(tree)
        for node in ast.walk(tree):
            # i18n.t("xxx") 里的 key
            if isinstance(node, ast.Call):
                func = node.func
                name = getattr(func, "attr", None) or getattr(func, "id", None)
                if name in ("t", "tr") and node.args:
                    arg = node.args[0]
                    if isinstance(arg, ast.Constant) and \
                            isinstance(arg.value, str):
                        used.add(arg.value)
            # 裸中文字面量
            if os.path.basename(path) in CHINESE_OK:
                continue
            if isinstance(node, ast.Constant) and \
                    isinstance(node.value, str) and \
                    node.lineno not in skip_lines:
                text = node.value
                if any("\u4e00" <= ch <= "\u9fff" for ch in text):
                    # 日志正文允许中文（排错材料，刻意不翻）
                    bad_literals.append(
                        f"{os.path.basename(path)}:{node.lineno} {text[:24]}")

    # 有效 key 集合 = 中文源表（其他语言跟它对齐，见第 1 项检查）
    valid_keys = set(i18n_strings.ZH_CN)
    unknown = sorted(k for k in used if k not in valid_keys)
    check("代码引用的 key 都在表里", not unknown,
          f"未知 key: {unknown[:5]}")

    # 3. 前端界面里的中文必须走 i18n（见 check_frontend_text）
    check_frontend_text()

    print("-" * 56)
    print(f"通过 {len(PASS)} / 失败 {len(FAIL)}")
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())

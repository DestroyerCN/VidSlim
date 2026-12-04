# -*- coding: utf-8 -*-
"""
多语言（i18n）测试。

覆盖：
  · 三份表 key 完全对齐（少一条就失败，防止漏译）
  · 代码里用到的 key 都在表里（拼错 key 会显示成 `settings.foo`，必须提前发现）
  · 三个语言的界面真的能建起来、控件文字跟着语言走
  · 重启提示用**目标语言**（选了英文就用英文提示）
  · 界面代码里没有裸中文残留（注释/docstring 除外）
"""

import ast
import io
import os
import re
import sys

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import i18n, i18n_strings as S     # noqa: E402

PASS = 0
FAIL = 0
ROOT = r"."
CJK = re.compile(r"[\u4e00-\u9fff]")


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [失败] {label}" + (f"　{detail}" if detail else ""))


# --------------------------------------------------------------------------
print("\n[A] 三份表必须完全对齐")
# --------------------------------------------------------------------------
check("语言列表是三个", i18n.LANGUAGES == ("zh-CN", "zh-TW", "en"),
      str(i18n.LANGUAGES))
check("默认语言是简体", i18n.DEFAULT_LANGUAGE == "zh-CN")

missing = i18n.missing_keys()
check("没有缺漏/多余", not missing, str(missing)[:200])
check("中文表非空", len(S.ZH_CN) > 300, f"{len(S.ZH_CN)} 条")

# 语言名必须各用自己的文字写（用户要求"简体中文/繁體中文/English"）
labels = [i18n.label_of(c) for c in i18n.LANGUAGES]
check("语言名用各自文字", labels == ["简体中文", "繁體中文", "English"], str(labels))

# --------------------------------------------------------------------------
print("\n[B] 代码用到的 key 都在表里")
# --------------------------------------------------------------------------
used = {}
for name in ("gui", "gui_rules", "gui_runtime", "runtime", "engine",
             "failure", "report"):
    path = os.path.join(ROOT, "vidslim", f"{name}.py")
    src = io.open(path, encoding="utf-8").read()
    for key in re.findall(r'i18n\.t\("([^"]+)"', src):
        used.setdefault(key, name)

unknown = sorted(k for k in used if k not in S.ZH_CN)
check("没有不存在的 key", not unknown, str(unknown)[:300])
print(f"     （已用 {len(used)} 个 key）")

# --------------------------------------------------------------------------
print("\n[C] 切换语言")
# --------------------------------------------------------------------------
i18n.set_language("en")
check("切成英文", i18n.get_language() == "en")
check("英文文案生效", i18n.t("toolbar.settings") == "Settings",
      i18n.t("toolbar.settings"))
i18n.set_language("zh-TW")
check("切成繁中", i18n.t("toolbar.settings") == "應用程式設定",
      i18n.t("toolbar.settings"))
i18n.set_language("zh-CN")
check("切回简体", i18n.t("toolbar.settings") == "应用配置")

# 认不出的语言回退默认，不能崩
check("非法语言回退默认", i18n.set_language("fr") == "zh-CN")
i18n.set_language("zh-CN")

# 占位符
check("占位符替换", i18n.t("status.failed_count", n=3) == "失败 3",
      i18n.t("status.failed_count", n=3))
check("目标语言参数",
      i18n.t("settings.restart_body", lang="en") == "Restart to apply this language.",
      i18n.t("settings.restart_body", lang="en"))
check("繁中重启提示",
      i18n.t("settings.restart_body", lang="zh-TW") == "重新啟動後套用此語言。",
      i18n.t("settings.restart_body", lang="zh-TW"))
check("简体重启提示",
      i18n.t("settings.restart_body", lang="zh-CN") == "重新启动后应用该语言。",
      i18n.t("settings.restart_body", lang="zh-CN"))

# 缺 key 时返回 key 本身，不抛异常
check("缺 key 不崩", i18n.t("no.such.key") == "no.such.key")

# --------------------------------------------------------------------------
print("\n[D] 界面：三种语言都要能建起来")
# --------------------------------------------------------------------------

import json
import tkinter as tk

from vidslim import cache, gui, gui_rules, gui_runtime, presets, runtime

TMP = os.path.join(ROOT, "_dev", "_i18n_test")


def clean():
    for suffix in ("_c.json", "_s.json", "_r.json", "_rt.json"):
        p = TMP + suffix
        if os.path.exists(p):
            os.remove(p)


for lang, expect_settings, expect_rules in (
        ("zh-CN", "应用配置", "压缩配置"),
        ("zh-TW", "應用程式設定", "壓縮設定"),
        ("en", "Settings", "Compression")):

    clean()
    # 写一份指定语言的运行配置，模拟"上次选了它"
    json.dump({"version": 1, "language": lang, "encoder": "auto",
               "encode_concurrency": 4, "probe_concurrency": 8,
               "sample_concurrency": 4, "priority": "normal"},
              open(TMP + "_rt.json", "w", encoding="utf-8"), ensure_ascii=False)

    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(TMP + "_c.json"),
        state=cache.TaskState(TMP + "_s.json"),
        rule_store=presets.RuleStore(TMP + "_r.json"),
        runtime_store=runtime.RuntimeStore(TMP + "_rt.json"),
        enable_tray=False, restore=False)
    app.root.update()

    check(f"{lang} 启动语言正确", i18n.get_language() == lang)
    check(f"{lang} 工具栏文案", app.btn_runtime["text"] == expect_settings,
          app.btn_runtime["text"])
    check(f"{lang} 压缩配置按钮", app.btn_config["text"] == expect_rules,
          app.btn_config["text"])

    win = gui_runtime.SettingsWindow(app.root, app.engine)
    win.win.update()
    check(f"{lang} 应用配置窗口标题", win.win.title() == expect_settings,
          win.win.title())
    check(f"{lang} 语言下拉是三语",
          [x[0] for x in win.lang_choice._items] == ["简体中文", "繁體中文", "English"])
    win._tip.destroy()
    win.win.destroy()

    cfg = gui_rules.ConfigWindow(app.root, app.engine)
    cfg.win.update()
    check(f"{lang} 压缩配置窗口标题", cfg.win.title() == expect_rules,
          cfg.win.title())
    check(f"{lang} 质量预设是四档",
          len(cfg.quality._items) == 4, str([x[0] for x in cfg.quality._items]))
    cfg._tip.destroy()
    cfg.win.destroy()

    app._quitting = True
    try:
        app.root.destroy()
    except Exception:
        pass

clean()

# --------------------------------------------------------------------------
print("\n[E] 界面代码里没有裸中文残留")
# --------------------------------------------------------------------------

def doc_lines(tree) -> set:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            body = getattr(node, "body", [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                d = body[0].value
                out.update(range(d.lineno, (d.end_lineno or d.lineno) + 1))
    return out


# 这些文件里的可见文案必须全部走 t()；日志正文（logger.py）刻意保留中文
for name in ("gui.py", "gui_rules.py", "gui_runtime.py",
             "engine.py", "report.py", "failure.py"):
    path = os.path.join(ROOT, "vidslim", name)
    src = io.open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    skip = doc_lines(tree)
    left = [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and n.lineno not in skip and CJK.search(n.value)]
    # failure.py 里的 ffmpeg 关键词是英文原文里的中文提示，允许保留
    if name == "failure.py":
        left = [(ln, v) for ln, v in left
                if not any(k in v for k in ("磁盘空间不足", "另一个程序正在使用"))]
    check(f"{name} 无裸中文", not left,
          f"{len(left)} 处：" + str([f"{ln}:{v[:20]}" for ln, v in left[:3]]))

# --------------------------------------------------------------------------
print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(1 if FAIL else 0)

# -*- coding: utf-8 -*-
"""运行配置窗口 + 压缩配置「自定义」档的验收截图（临时脚本，用完删）。"""

import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import tkinter as tk

from PIL import ImageGrab

from vidslim import cache, gui, gui_rules, gui_runtime, presets, runtime

SHOT_DIR = os.path.join(BASE, "_dev", "_shots")
os.makedirs(SHOT_DIR, exist_ok=True)
TMP = os.path.join(BASE, "_dev", "_rt")


def clean(paths):
    for s in ("_c.json", "_s.json", "_r.json", "_rt.json", "_rt.json.bad"):
        p = paths + s
        if os.path.exists(p):
            os.remove(p)


clean(TMP)
app = gui.VidSlimApp(
    sample_cache=cache.SampleCache(TMP + "_c.json"),
    state=cache.TaskState(TMP + "_s.json"),
    rule_store=presets.RuleStore(TMP + "_r.json"),
    runtime_store=runtime.RuntimeStore(TMP + "_rt.json"),
    enable_tray=False, restore=False)
app.root.attributes("-topmost", True)
app.root.update()


def grab(win, name):
    win.update()
    time.sleep(0.12)
    win.update()
    x, y = win.winfo_rootx(), win.winfo_rooty()
    img = ImageGrab.grab(bbox=(x, y, x + win.winfo_width(), y + win.winfo_height()))
    img.save(os.path.join(SHOT_DIR, name))
    return img.size


print("=== 工具栏 ===")
app.root.update()
ox, oy = app.root.winfo_rootx(), app.root.winfo_rooty()
bar = ImageGrab.grab(bbox=(ox, oy, ox + app.root.winfo_width(), oy + 46))
bar.resize((bar.width * 2, bar.height * 2)).save(
    os.path.join(SHOT_DIR, "ui_toolbar_6btn.png"))
print("  按钮:", [b["text"] for b in (app.btn_runtime, app.btn_config,
                                     app.btn_add, app.btn_refresh,
                                     app.btn_start, app.btn_pause)])
xs = [b.winfo_x() for b in (app.btn_runtime, app.btn_config, app.btn_add,
                            app.btn_refresh)]
print(f"  左侧 x: {xs}  {'[OK] 无重叠' if xs == sorted(xs) else '[失败] 有重叠'}")
right = app.btn_start.winfo_x()
print(f"  左侧最右 {app.btn_refresh.winfo_x() + app.btn_refresh.winfo_width()}，"
      f"右侧起点 {app.btn_pause.winfo_x()}  "
      f"{'[OK] 不打架' if app.btn_refresh.winfo_x() + app.btn_refresh.winfo_width() < app.btn_pause.winfo_x() else '[失败] 挤在一起'}")

print("\n=== 运行配置窗口 ===")
win = gui_runtime.RuntimeWindow(app.root, app.engine)
win.win.attributes("-topmost", True)
print("  尺寸", grab(win.win, "ui_runtime_window.png"))

print("  编码器状态:", win.enc_note["text"])
print("  当前选项:", win.enc_choice._btn["text"],
      "| 并发", win.cfg.encode_concurrency,
      win.cfg.probe_concurrency, win.cfg.sample_concurrency,
      "| 优先级", win.cfg.priority)

# 切到 HEVC，看状态行
win.enc_choice.set("hevc", notify=True)
win.win.update()
print("  切 HEVC 后:", win.enc_note["text"])
win.enc_choice.set("auto", notify=False)
win.win.update()

# 恢复默认值（跳过确认框）
win._on_restore = win._on_restore  # 保留引用
orig_confirm = gui_runtime.modal_confirm
gui_runtime.modal_confirm = lambda *a, **k: True
win.cfg.encode_concurrency = 1
win._bind()
win._on_restore()
print("  恢复默认后并发:", win.cfg.encode_concurrency)
gui_runtime.modal_confirm = orig_confirm

# 保存（并发不变 → 不该重扫）
saved = {}
win.on_applied = lambda rescan, warning="": saved.update(
    rescan=rescan, warning=warning)
win._on_save()
print(f"  保存结果 rescan={saved.get('rescan')} warning={saved.get('warning')!r}")
print(f"  {'[OK]' if saved.get('rescan') is False else '[失败]'} 只改并发不重扫")
print("  runtime.json 存在:", os.path.exists(TMP + "_rt.json"))

# 再打开一次，改成 HEVC → 应该要求重扫
app.engine.is_busy = lambda: False
win2 = gui_runtime.RuntimeWindow(app.root, app.engine)
win2.enc_choice.set("hevc", notify=True)
saved2 = {}
win2.on_applied = lambda rescan, warning="": saved2.update(rescan=rescan)
win2._on_save()
print(f"  {'[OK]' if saved2.get('rescan') is True else '[失败]'} 换编码器要重扫")
print("  引擎当前编码器:", app.engine.encoder)
win2 = None

print("\n=== 压缩配置：自定义档 ===")
cfg = gui_rules.ConfigWindow(app.root, app.engine,
                             on_applied=app._on_rule_applied)
cfg.win.attributes("-topmost", True)
cfg.quality.set("custom", notify=True)
cfg.win.update()
print("  自定义行可见:", cfg.custom_row.winfo_ismapped(),
      "| 范围:", cfg.custom_range["text"], "| 值:", cfg.custom_var.get())
print("  编码器状态:", cfg.enc_note["text"])
print("  尺寸", grab(cfg.win, "ui_config_custom.png"))

# 填一个越界值
cfg.custom_var.set("99")
cfg._on_custom_commit()
cfg.win.update()
print("  填 99 后:", cfg.custom_var.get(), "| 提示:", cfg._hint["text"])

cfg.quality.set("high", notify=True)
cfg.win.update()
print("  切回高档后自定义行可见:", cfg.custom_row.winfo_ismapped())

for obj, name in ((cfg, "cfg"), (win, "win")):
    try:
        obj._tip.destroy()
    except Exception:
        pass
for w in ("cfg", "win"):
    pass
cfg.win.grab_release()
cfg.win.destroy()
win.win.destroy()

app._quitting = True
app.root.destroy()
clean(TMP)
print("\n完成")

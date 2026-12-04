# -*- coding: utf-8 -*-
"""
配置流程端到端验收：改参数 → 保存 → 落盘 → 引擎换规则；取消要能回滚；
运行中点「配置」要拦住。

不跑 mainloop，直接调用窗口的方法。
"""

import json
import os
import sys

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, gui, gui_rules, presets  # noqa: E402

PASS = 0
FAIL = 0
TMP = r"./_dev\_e2e_rules"
RULES = TMP + "_rules.json"


def check(label, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [失败] {label}" + (f"　{detail}" if detail else ""))


def read_rules():
    with open(RULES, "r", encoding="utf-8") as fh:
        return json.load(fh)


def main():
    for suffix in ("_c.json", "_s.json", "_rules.json"):
        p = TMP + suffix
        if os.path.exists(p):
            os.remove(p)

    app = gui.VidSlimApp(
        sample_cache=cache.SampleCache(TMP + "_c.json"),
        state=cache.TaskState(TMP + "_s.json"),
        rule_store=presets.RuleStore(RULES),
        enable_tray=False, restore=False)
    app.root.update()

    # ---------- 1. 运行锁 ----------
    print("\n[A] 运行中不让改配置")
    app.engine._running = True
    app._on_config()
    app.root.update()
    check("没打开配置窗口", not any(
        isinstance(w, gui.tk.Toplevel) for w in app.root.winfo_children()))
    check("给了提示", "配置" in app.lbl_status["text"],
          f"状态栏 = {app.lbl_status['text']}")
    app.engine._running = False

    # ---------- 2. 改参数并保存 ----------
    print("\n[B] 改参数 → 保存并应用")
    win = gui_rules.ConfigWindow(app.root, app.engine,
                                on_applied=app._on_rule_applied)
    win.win.update()

    before = win.rule.short_side
    win.side_choice.set(720)
    win.quality.set("medium")
    win.win.update()
    check("内存里的规则已改", win.rule.short_side == 720 and win.rule.short_side != before)
    check("还没落盘", not os.path.exists(RULES))

    win._on_save()
    app.root.update()

    check("窗口关掉了", not win.win.winfo_exists())
    check("rules.json 写出来了", os.path.isfile(RULES))

    data = read_rules()
    saved = data["rules"][0]
    check("落盘的清晰度是 720", saved["short_side"] == 720, str(saved.get("short_side")))
    check("落盘的是中画质档", saved["quality"] == "medium",
          str(saved.get("quality")))
    # 档位存的是意图，实际 CQ 在压缩前查表（AV1 40 / HEVC 34）
    saved_rule = presets.Rule.from_dict(saved)
    check("中档 AV1 CQ = 40", saved_rule.cq("av1") == 40, str(saved_rule.cq("av1")))
    check("中档 HEVC CQ = 34", saved_rule.cq("hevc") == 34, str(saved_rule.cq("hevc")))
    check("自定义保底值仍在文件里",
          saved.get("custom_cq_av1") == 34 and saved.get("custom_cq_hevc") == 28,
          f"{saved.get('custom_cq_av1')}/{saved.get('custom_cq_hevc')}")
    check("引擎当前规则同步", app.engine.rule.short_side == 720)
    check("状态栏提示已换规则", "默认规则" in app.lbl_status["text"],
          app.lbl_status["text"])

    # 固定项必须原样留在文件里（界面不显示，但不能丢）
    for key, expect in (("preset", "p4"), ("tune", "uhq"),
                        ("no_upscale", True), ("fps_mode", "halve")):
        check(f"固定项 {key} 保留", saved.get(key) == expect, str(saved.get(key)))

    # ---------- 3. 取消要回滚 ----------
    print("\n[C] 改了不保存 → 取消回滚")
    win2 = gui_rules.ConfigWindow(app.root, app.engine)
    win2.win.update()
    win2.side_choice.set(480)
    win2.win.update()
    check("内存里改了", win2.rule.short_side == 480)
    win2._on_cancel()
    app.root.update()

    reread = presets.RuleStore(RULES)
    check("取消后磁盘还是 720", reread.active().short_side == 720)
    check("引擎也没被改", app.engine.rule.short_side == 720)

    # ---------- 4. 新建 / 删除 ----------
    print("\n[D] 新建与删除规则")
    win3 = gui_rules.ConfigWindow(app.root, app.engine)
    win3.win.update()
    win3._on_new()
    win3.win.update()
    check("新建后列表两条", win3.listbox.size() == 2)
    check("新规则是自定义", win3.rule.builtin is False)
    # 确认框现在是自己画的（居中于配置窗口），测试里直接让它返回"确定"
    win3._confirm = lambda *a, **k: True
    win3._on_delete()
    win3.win.update()
    check("删除后剩一条", win3.listbox.size() == 1)
    check("删完回到默认规则", win3.rule.builtin is True)

    # 默认规则删不掉
    win3._on_delete()
    win3.win.update()
    check("默认规则删不掉", win3.listbox.size() == 1)
    check("给了说明", "不能删除" in win3._hint["text"], win3._hint["text"])

    # ---------- 5. 恢复出厂 ----------
    print("\n[E] 恢复默认参数")
    win3._on_restore()
    win3.win.update()
    check("清晰度回到 1080", win3.rule.short_side == 1080)
    check("画质回到高画质档", win3.rule.quality_tier() == "high",
          win3.rule.quality_tier())
    check("回到高画质后 AV1 CQ = 34", win3.rule.cq("av1") == 34)
    check("自定义保底值也回到 34/28",
          win3.rule.custom_cq_av1 == 34 and win3.rule.custom_cq_hevc == 28)
    win3._on_cancel()
    app.root.update()

    reread = presets.RuleStore(RULES)
    check("取消后磁盘仍是 720（恢复默认没保存）", reread.active().short_side == 720)

    app._quitting = True
    app.root.destroy()

    for suffix in ("_c.json", "_s.json"):
        p = TMP + suffix
        if os.path.exists(p):
            os.remove(p)

    print(f"\n结果：通过 {PASS}　失败 {FAIL}")
    print(f"（临时规则文件保留在 {RULES}，看内容用）")


if __name__ == "__main__":
    main()

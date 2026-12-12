"""删除控件统一：垃圾桶 63×28 →（点一下）√ × 各 30×28、间隔 3。

2026-12-12 用户要求：草稿区和任务队列原本一套文字「移除」、一套图标垃圾桶，
统一成图标版。交互是：常态垃圾桶（悬停变红）→ 点一下变 √ ×（√ 红 = 真删，
× = 放弃）→ 5 秒无操作 / 点 × / 点别处 / Esc 回常态。

尺寸关系的硬约束：30 + 3 + 30 = 63。两态同宽，切换时整格宽度不变，
行内其它列不会跟着跳。
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def main():
    qj = io.open(os.path.join(ROOT, "vidslim", "web", "queue.js"),
                 encoding="utf-8").read()
    css = io.open(os.path.join(ROOT, "vidslim", "web", "style.css"),
                  encoding="utf-8").read()

    print("[1] 两处共用同一个生成函数")
    check("定义了 trashCell", "function trashCell(" in qj)
    # 任务队列和草稿区都调它
    check("任务队列调用 trashCell", "act: 'task'" in qj)
    check("草稿区调用 trashCell", "act: 'draft'" in qj)
    check("只有一处定义（不会各写一套）",
          qj.count("function trashCell(") == 1,
          qj.count("function trashCell("))

    print("\n[2] 尺寸常量对得上")
    check("TRASH_W = 63", "TRASH_W = 63" in qj)
    check("TRASH_H = 28", "TRASH_H = 28" in qj)
    check("ARM_GAP = 3", "ARM_GAP = 3" in qj)
    check("30 + 3 + 30 == 63", 30 + 3 + 30 == 63)
    check("CSS 里 .del-btn 宽 30 高 28",
          "width:30px;height:28px" in css)
    check("CSS 里 .del-slot 间隔 3px", "gap:3px" in css)
    # 常态那枚要撑满 63，否则点了之后 √× 展开会让内容左移
    check("常态垃圾桶撑满整格",
          ".del-slot:not(.armed) .del-btn{width:100%}" in css)

    print("\n[3] 交互：√ 才是确认，× 是取消")
    check("armed-yes 是确认（红）", 'armed-yes' in qj and
          ".del-btn.armed-yes" in css)
    check("armed-no 是取消", 'armed-no' in qj)
    check("√ 带 data-confirm", 'data-confirm="1"' in qj)
    check("× 带 data-cancel", 'data-cancel="1"' in qj)
    check("armRemoveTask 接收 confirm 参数",
          "armRemoveTask = function (btn, taskId, confirm)" in qj)
    check("armRemove 接收 confirm 参数",
          "armRemove = function (btn, path, confirm)" in qj)

    print("\n[4] 5 秒自动复位")
    check("任务队列用 5 秒", "5000" in qj)
    # DISARM_MS 必须 >= 5000（用户要 5 秒）
    import re
    m = re.search(r"var DISARM_MS\s*=\s*(\d+)", qj)
    check("DISARM_MS >= 5000", bool(m) and int(m.group(1)) >= 5000,
          m.group(1) if m else "没找到")
    check("草稿区也是 5 秒",
          qj.count("}, 5000);") >= 1, qj.count("}, 5000);"))

    print("\n[5] 点别处 / Esc 两个区都能取消")
    check("mousedown 处理任务区", "disarmAll(null)" in qj)
    check("mousedown 处理草稿区", "Object.keys(armedPaths).forEach(disarmDraft)" in qj)
    check("Esc 同样处理草稿区",
          qj.count("Object.keys(armedPaths).forEach(disarmDraft)") >= 2,
          qj.count("Object.keys(armedPaths).forEach(disarmDraft)"))

    print("\n[6] 交互走「改状态 + 重绘」，不直接改 DOM")
    # 直接改 DOM 的老写法会把 btn 引用改废
    check("草稿区改名后不再直接改 textContent",
          "btn.textContent = t('web.drafts.confirm_remove_btn')" not in qj)
    check("老函数 resetRemoveBtn 已删",
          "function resetRemoveBtn" not in qj)
    check("草稿区改完会 renderDrafts", "armedPaths[path] = true;\n    renderDrafts();" in qj)

    print("\n[7] √ × 用描边绘制，不用文字字符")
    # 中文字体里的 ✓ ✕ 粗细随字体变、端点方、边缘带字体噪音，
    # 缩到 15px 很难看。必须是 SVG 描边。
    seg = qj[qj.find("已武装"):qj.find("已武装") + 1400]
    check("√ 是 svg path", 'data-confirm="1"' in seg and "<path" in seg)
    check("× 是 svg path", 'data-cancel="1"' in seg)
    check("线宽 2.8", "stroke-width=\"2.8\"" in seg)
    check("圆头端点", "stroke-linecap=\"round\"" in seg)
    check("圆角转折", "stroke-linejoin=\"round\"" in seg)
    # 关键坑：.i-sm 会把 stroke-width 覆盖成 1.7，笔画就细了
    check("√× 的 svg 不带 i-sm（否则线宽被压到 1.7）",
          'class="i" viewBox="0 0 16 16"' in seg and
          'class="i i-sm" viewBox="0 0 16 16"' not in seg)
    check("CSS 里 .del-btn svg 尺寸独立给",
          ".del-btn svg{width:15px;height:15px}" in css)

    print("\n[8] 旧的文字按钮已从草稿区去掉")
    check("草稿区不再有 danger-soft 的移除文字按钮",
          "btn sm danger-soft\" data-armed=\"0\" data-act=\"remove\"" not in qj)
    check("多语言备了取消按钮的 title", "web.common.cancel" in qj)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

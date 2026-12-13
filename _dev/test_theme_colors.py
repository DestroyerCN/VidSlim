"""浅色模式的配色不能写死（2026-12-13 用户报）。

三处：
① 说明气泡（.info-pop-floating）背景写死深灰 —— 浅色下是突兀的黑疙瘩
② 分段控件选中态文字（--on-accent）写死 #fff —— 强调色选浅色时字糊了
③ 悬浮滚动条写死浅灰 —— 浅色模式白底上看不见
"""
import os
import re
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


def strip_comments(src):
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def rule_body(css, selector):
    """取某条规则的声明块（不含注释）。"""
    i = css.find(selector + "{")
    if i < 0:
        return ""
    j = css.find("}", i)
    return css[i:j + 1]


def main():
    css = open(os.path.join(ROOT, "vidslim", "web", "style.css"),
               encoding="utf-8").read()
    css_code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    theme = open(os.path.join(ROOT, "vidslim", "web", "theme.js"),
                 encoding="utf-8").read()

    print("[1] 说明气泡的背景跟着主题走")
    body = rule_body(css_code, ".info-pop.info-pop-floating")
    check("找到了规则", bool(body), ".info-pop.info-pop-floating")
    check("背景用变量 --popup", "background:var(--popup)" in body, body[:200])
    check("不再写死 rgba(48,52,62)", "48,52,62" not in body, body[:200])
    check("文字用变量", "color:var(--text-2)" in body or
          "color:var(--text)" in body, body[:250])
    check("边框用变量", "border:1px solid var(--border)" in body, body[:250])
    # backdrop-filter 在浅色下会把背景糊成脏灰，已去掉
    check("没有 backdrop-filter", "backdrop-filter" not in body, body[:250])

    print("\n[2] --on-accent 按强调色亮度自动选")
    check("theme.js 有同步函数", "function syncOnAccent" in theme)
    check("用 WCAG 亮度", "0.2126" in theme and "0.7152" in theme)
    check("有分界值", "0.55" in theme)
    check("浅色强调给深字", "#101216" in theme)
    check("深色强调给白字", "'#ffffff'" in theme)
    # 必须被 applyMode 调用，否则切主题时不重算
    seg = theme[theme.find("function applyMode"):]
    seg = seg[:seg.find("\n  }") + 4]
    check("applyMode 里会调", "syncOnAccent()" in seg, seg[:300])
    # CSS 里的默认值保留，作为算不出来时的兜底
    check("CSS 仍有兜底默认值", "--on-accent:#ffffff" in css_code)

    print("\n[3] 悬浮滚动条不写死浅灰")
    th = rule_body(css_code, ".ovl-scrollbar-thumb")
    check("找回规则", bool(th), ".ovl-scrollbar-thumb")
    check("不再写死 rgba(190,196,208", "190,196,208" not in css_code,
          [l for l in css_code.splitlines() if "190,196,208" in l])
    check("用 --surface 派生", "var(--surface)" in th, th[:250])

    print("\n[3b] 强调色当文字用时的可读性（2026-12-13）")
    # .nav-item.active / .n-item.active 的文字就是 --accent 本身。
    # 用户把强调色调浅后这些字直接消失 —— 与 --on-accent 是同一个病的两面。
    check("有 syncAccentReadable", "function syncAccentReadable" in theme)
    seg_r = theme[theme.find("function syncAccentReadable"):]
    seg_r = seg_r[:seg_r.find("\n  }") + 4]
    check("目标对比度 4.5", "4.5" in seg_r, seg_r[:300])
    check("压深而非换色", "0.08" in seg_r or "* k" in seg_r, seg_r[:400])
    # 必须被 applyMode 调用
    check("applyMode 会调它", "syncAccentReadable()" in seg, seg[:400])
    # 内置强调色不该被动（CSS 已调好，多此一举反而走样）
    check("没自定义时不改", "removeProperty('--accent')" in seg_r, seg_r[:400])

    print("\n[4] 全局没有其它写死的白/黑前景色")
    # 只查"前景色"和"背景色"，阴影里的 rgba(0,0,0,…) 是允许的
    bad = []
    for ln in css_code.splitlines():
        s = ln.strip()
        if s.startswith("/*"):
            continue
        if re.search(r"(^|[;{ ])color:\s*(#fff|#ffffff|white)\b", s, re.I):
            bad.append(s)
        if re.search(r"background:\s*(#fff|#ffffff)\b", s, re.I):
            bad.append(s)
    check("没有写死的白色前景/背景", not bad, bad)

    print("\n[5] 主题变量体系完整（浅深两套都从同一个 base 派生）")
    check("有 --bg-base", "--bg-base:" in css_code)
    check("--surface 是方向开关", "--surface:" in css_code)
    check("--popup 由 base 派生",
          "color-mix(in srgb, var(--bg-base) 82%, var(--surface))"
          in css_code.replace("  ", " "))
    # 浅色/深色两套 base
    check("两套主题各自定义 base",
          css_code.count("--bg-base:") >= 2,
          css_code.count("--bg-base:"))

    print("\n[6] 侧栏「处理报告」不再挂失败计数角标")
    # 用户 2026-12-13 要求去掉：失败信息在报告页看得更全，
    # 侧栏常驻一个红角标只是噪音，看着像出事。
    body = open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                encoding="utf-8").read()
    check("body.html 已删除 nav-fail", "nav-fail" not in body)
    brj = open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
               encoding="utf-8").read()
    brj_code = strip_comments(brj)
    check("bridge.js 不再写它", "nav-fail" not in brj_code,
          [l for l in brj_code.splitlines() if "nav-fail" in l])
    check("报告页本身没受影响",
          'data-view="report"' in body)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

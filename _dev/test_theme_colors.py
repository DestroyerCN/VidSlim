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


def func_body(src, name):
    """按花括号配对取出函数体（不含前面的注释）。"""
    i = src.find("function " + name)
    if i < 0:
        return ""
    depth = 0
    j = i
    while j < len(src):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
        j += 1
    return src[i:]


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

    print("\n[3b] 强调色本身绝不改，只调「当文字用」的那一版")
    # 2026-12-13 用户指出：之前"对比不够就把 --accent 压深"，导致用户
    # 选的亮色被压成暗色，自定义等于白选。正确做法是引入 --accent-ink。
    code_t = strip_comments(theme)
    check("有 --accent-ink 概念", "--accent-ink" in code_t)
    body_ink = func_body(code_t, "syncAccentInk")
    check("只 set --accent-ink", "--accent-ink" in body_ink)
    check("绝不 set --accent ", 
          "setProperty('--accent'" not in body_ink
          and 'setProperty("--accent"' not in body_ink, body_ink[:300])
    # 达标时原样用（不无端改观感）
    check("达标就原样", "removeProperty('--accent-ink')" in body_ink)
    check("目标 4.5:1", "4.5" in body_ink)

    print("\n[3c] 能解析 color-mix（否则整段静默失效）")
    # 踩过：直接把 --accent 的值丢给 _parseColor，拿回来是
    # "color-mix(in srgb, #00a8e1 94%, #000000)" 这种表达式，解析失败
    # → 函数提前 return，界面上毫无异常。
    check("有 _mixColor 自查", "function _mixColor" in code_t)
    check("srgb 混合", "in\\s+srgb" in code_t or "in srgb" in code_t)
    check("能处理 var()", "var\\(" in code_t or "var(" in code_t)
    check("解析走 _resolveColor", "_resolveColor(" in body_ink, body_ink[:300])

    print("\n[3d] CSS 里「强调色当文字」都用 ink")
    ink_lines = [l for l in css_code.splitlines()
                 if "color:var(--accent-ink)" in l]
    check("至少 15 处已换", len(ink_lines) >= 15, len(ink_lines))
    # 色块/描边必须还用 --accent，不能被换掉
    plain = [l for l in css_code.splitlines()
             if re.search(r"(?<!-)\bcolor:var\(--accent\)", l)
             and "border" not in l and "accent-color" not in l]
    check("没有漏网的 color:var(--accent)", not plain, plain[:4])
    check("色块仍用 --accent",
          "background:var(--accent)" in css_code)
    check("--accent-ink 有默认值",
          "--accent-ink:var(--accent)" in css_code)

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

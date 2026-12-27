"""底栏：定宽防横跳 + 多路标签 + 磁盘写入（2026-12-13 用户要求）。

用户提了四件事：
1. "留的宽度还是会导致左右横跳，因为数字位数增多会顶，按最大值固定宽度"
2. "磁盘写三个字有点抽象，加一个字变成磁盘写入"
3. "右侧有一个 log 的空间，可能会影响，要看一下会不会把 log 空间挤变形"
4. "正在压缩 / 正在采样需要升级为正在压缩*x 正在采样*x"

实测数据（1080px 窗口，改前）：
  hw 组宽在 259 ~ 384px 之间跳（差 125px），now-bar 跟着 552~677 伸缩。
改后：hw 恒 410、now 恒 526，标签切换时路径起点纹丝不动。
"""
import io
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


def main():
    css = io.open(os.path.join(ROOT, "vidslim", "web", "style.css"),
                  encoding="utf-8").read()
    brj = io.open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
                  encoding="utf-8").read()

    print("[1] 四个数值定宽（不再按内容伸缩）")
    seg = css[css.find(".hw-item b{"):css.find(".hw-item b{") + 600]
    # 定宽必须配 flex:none，否则父级 flex 容器会把宽度压回内容宽
    check("b 上有 flex:none", "flex:none" in seg, seg[:200])
    check("数字等宽", "tabular-nums" in seg)
    check("右对齐", "text-align:right" in seg)
    for pid, w in (("hw-enc", 34), ("hw-dec", 34), ("hw-io", 78),
                   ("hw-speed", 36)):
        pat = r"\.hw-item #%s[^{]*\{width:%dpx\}" % (pid, w)
        check("%s 定宽 %dpx" % (pid, w), re.search(pat, css) is not None)
    # io 要能放 "1234.5 MB/s"，78px 是实测值
    m = re.search(r"\.hw-item #hw-io\{width:(\d+)px\}", css)
    check("io 够放 1234.5 MB/s", m and int(m.group(1)) >= 78,
          m.group(1) if m else "")

    print("\n[2] 磁盘写入文案")
    from vidslim import i18n
    for lang in i18n.LANGUAGES:
        v = i18n.t("hw.disk_write", lang=lang)
        check("%s 有文案" % lang, bool(v) and v != "hw.disk_write", v)
    check("中文是「磁盘速率」",
          i18n.t("hw.disk_write", lang="zh-CN") == "磁盘速率",
          i18n.t("hw.disk_write", lang="zh-CN"))

    print("\n[3] 多路标签 ×N")
    check("拼 ×N", "'×' + list.length" in brj)
    check("去尾部冒号再拼", "replace(/[：:]\\s*$/, '')" in brj)
    check("只有多路才加", "list.length > 1" in brj)
    # 单路不该出现「正在压缩×1」
    seg2 = brj[brj.find("let nextLabel"):
               brj.find("let nextLabel") + 500]
    check("单路走原文案", "if (nextLabel && list.length > 1)" in seg2)

    print("\n[4] 标签宽度锁定（防路径左右挪）")
    check("有 _lockNowLabelWidth", "function _lockNowLabelWidth" in brj)
    check("用 min-width 而非固定 width",
          "el.style.minWidth" in brj)
    check("有代数标记防跨语言失效", "nowLabelGen" in brj)
    check("换语言时重置", "nowLabelGen += 1" in brj)
    check("CSS 里 label 不再写死 width",
          not re.search(r"\.now-label\{[^}]*width:\d+px", css))
    check("label 有 flex-shrink:0", "flex-shrink:0" in css[
        css.find(".now-label{"):css.find(".now-label{") + 200])

    print("\n[5] 轮播间隔是 3 秒")
    m = re.search(r"NOW_ROTATE_MS = (\d+)", brj)
    check("3 秒", m and int(m.group(1)) == 3000,
          m.group(1) if m else "")

    print("\n[5b] 顺序：磁盘写入放末尾（用户 2026-12-13）")
    body = io.open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                   encoding="utf-8").read()
    gi = body.find('class="hw-group"')
    ge = body.find("</div>", gi)
    grp = body[gi:ge]
    order = re.findall(r'id="(hw-[a-z]+)"', grp)
    check("四个 id 都在", len(order) == 4, order)
    check("顺序 enc→dec→speed→io",
          order == ["hw-enc", "hw-dec", "hw-speed", "hw-io"], order)
    # 「磁盘写入」四个字最长，放中间显得突兀，要排最后
    check("磁盘写入在最后", order and order[-1] == "hw-io", order)

    print("\n[5c] 空值不显示横杠（用户 2026-12-13）")
    # 渲染时不能回落到 '—'
    seg3 = brj[brj.find("const setHw = "):brj.find("const setHw = ") + 240]
    check("setHw 回落成空串", "v || ''" in seg3, seg3[:120])
    check("setHw 不再回落成横杠", "v || '—'" not in seg3, seg3[:120])
    # 初始 HTML 里也不能预置横杠，否则首帧会闪一下
    for pid in ("hw-enc", "hw-dec", "hw-io", "hw-speed"):
        pat = r'<b id="%s">\s*</b>' % pid
        check("%s 初始为空" % pid, re.search(pat, body) is not None,
              "首帧会闪横杠")

    print("\n[6] now-bar 仍能吃掉剩余空间（log 不被挤变形）")
    nb = css[css.find(".now-bar{"):css.find(".now-bar{") + 300]
    check("flex:1 1 0", "flex:1 1 0" in nb, nb[:120])
    check("min-width:0 允许收缩", "min-width:0" in nb)
    # 左侧既然定宽了，就不该再靠 flex:none 兜底 —— 两种保护可共存
    check("hw-group 仍 flex:none",
          ".hw-group{" in css and "flex:none" in css[
              css.find(".hw-group{"):css.find(".hw-group{") + 120])

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

"""设置/关于页：滚动位置与内边栏高亮联动（2026-12-13 用户要求）。

用户描述："我在右侧操作滚动到某个模块后，左边选中状态也跟着同步"。

根因：`onBoxScroll` 与 `scrollToSec` 都写成了
`el.offsetTop - box.offsetTop`，但 `.settings-content` 本身就是各
`.set-sec` 的 offsetParent，el.offsetTop **已经相对滚动内容**了。
多减一次导致第一个分组算出负数，页顶判不出当前块，高亮不跟随。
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
    """去掉注释，只查真实代码 —— 注释里解释"为什么不能这么写"是正常的。"""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)




def func_body(src, name):
    """精确取出某个函数的完整函数体（按花括号配对，不含前面的注释）。"""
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


def main():
    app = open(os.path.join(ROOT, "vidslim", "web", "app.js"),
               encoding="utf-8").read()
    code = strip_comments(app)

    print("[1] 滚动联动存在")
    check("有 onBoxScroll", "function onBoxScroll" in code)
    check("有 setActiveNav", "function setActiveNav" in code)
    check("有 initScrollWatch", "function initScrollWatch" in code)
    check("初始化被调用", "initSetScrollWatch();" in code)
    check("监听了 scroll", "addEventListener('scroll'" in code)

    print("\n[2] offsetTop 不重复减容器偏移（2026-12-13 的 bug）")
    # 容器就是 offsetParent，el.offsetTop 已相对内容；
    # 再减 box.offsetTop 会让首块算出负数
    seg = code[code.find("function onBoxScroll"):
               code.find("function initScrollWatch")]
    check("onBoxScroll 不减 box.offsetTop",
          "el.offsetTop - box.offsetTop" not in seg, seg[:200])
    check("用 el.offsetTop 直接比", "el.offsetTop <= y" in seg, seg[:300])

    seg2 = code[code.find("function scrollToSec"):
                code.find("function setActiveNav")]
    check("scrollToSec 不减 box.offsetTop",
          "sec.offsetTop - box.offsetTop" not in seg2, seg2[:250])
    check("scrollToSec 用 sec.offsetTop", "sec.offsetTop - 4" in seg2,
          seg2[:250])

    print("\n[3] 只数可见分组（但不能用 offsetParent 判）")
    # sec-debug 默认 display:none，算进去会选中看不见的块；
    # 但**也不能**用 offsetParent !== null —— 设置页/关于页互斥显示，
    # 未激活那页整体 display:none，里面所有块 offsetParent 都是 null，
    # 用它过滤会把整页块全滤掉（2026-12-13 关于页不联动的真因）。
    check("按自身 display 过滤", "getComputedStyle(el).display" in seg,
          seg[:400])
    check("不用 offsetParent 判可见",
          "offsetParent !== null" not in seg, seg[:400])

    print("\n[3b] 两个 view 互斥显示（不能用祖先可见性判块）")
    # .view 只有 .active 才 display:flex，另一页整体隐藏。
    # 这决定了"判断块是否可见"只能看块自己，不能看 offsetParent。
    css = open(os.path.join(ROOT, "vidslim", "web", "style.css"),
               encoding="utf-8").read()
    check(".view 默认 display:none", ".view{display:none" in css.replace(" ", ""))
    check("只有 .active 才显示",
          ".view.active{display:flex}" in css.replace(" ", ""))
    body = open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                encoding="utf-8").read()
    check("两个页面各自有独立滚动容器",
          'id="set-content"' in body and 'id="about-content"' in body)
    check("两页各有独立导航",
          'id="set-nav"' in body and 'id="about-nav"' in body)

    print("\n[4] 关于页也联动")
    check("监听 about-content", "initScrollWatch('#about-content')" in code)
    check("监听 set-content", "initScrollWatch('#set-content')" in code)
    # 分组从 DOM 现取，不写死 id 列表（两页分组不同）
    check("分组从 DOM 现取", "querySelectorAll(':scope > .set-sec')" in seg)

    print("\n[5] 首屏有默认高亮")
    check("初始化时选中第一块", "const first = box.querySelector" in code)
    check("首块也过滤隐藏项",
          "first" in code and "setActiveNav(first.id)" in code)

    print("\n[6] 滚到底能选中最后一块")
    check("有到底判定", "scrollHeight - 2" in seg, seg[:500])
    check("到底选最后一个可见块",
          "secs[secs.length - 1].id" in seg)

    print("\n[6b] 不能依赖 scroll 事件 / rAF（2026-12-13 两轮才定位）")
    # 实测 WebView2 下 scroll 事件极其稀疏（连滚 8 次只来 1 个），
    # rAF 在无渲染帧时整段停摆。必须用 setInterval 轮询兜底。
    check("有位置轮询", "function _pollScroll" in code)
    # _pollScroll 定义在 initScrollWatch 之后，分段要往后找
    i_p = code.find("function _pollScroll")
    i_pend = code.find("function applyDebugToolsUI", i_p)
    if i_pend < 0: i_pend = i_p + 1800
    seg_p = code[i_p:i_pend]
    check("用 setInterval 而非 rAF", "setInterval" in seg_p, seg_p[:200])
    body_p = strip_comments(func_body(code, "_pollScroll"))
    check("轮询体内不用 requestAnimationFrame",
          "requestAnimationFrame" not in body_p, body_p[:250])
    check("容器移除后停掉轮询", "isConnected" in seg_p)
    check("interval 会 clear",
          "clearInterval" in seg_p)

    print("\n[6c] 不能用 CSS scroll-behavior:smooth")
    # 它会让所有 scrollTop 赋值异步化，并在 WebView2 下吞掉 scroll 事件 ——
    # 这是滚动联动彻底失效的根因。
    css2 = open(os.path.join(ROOT, "vidslim", "web", "style.css"),
                encoding="utf-8").read()
    css_code = strip_comments(css2) if False else re.sub(r"/\*.*?\*/", "", css2, flags=re.S)
    check("style.css 里没有 scroll-behavior:smooth",
          "scroll-behavior:smooth" not in css_code.replace(" ", ""),
          [ln for ln in css_code.splitlines() if "scroll-behavior" in ln])
    # 平滑改由 JS 自己做
    check("有 smoothScrollTo", "function smoothScrollTo" in code)
    body_s = strip_comments(func_body(code, "smoothScrollTo"))
    check("JS 平滑不用 rAF",
          "requestAnimationFrame" not in body_s, body_s[:250])

    print("\n[6d] 初始化链不能被单个异常截断")
    # 真因：renderRules() 是已删除函数的残留调用，抛 ReferenceError 后
    # initSetScrollWatch 再也没执行过。
    check("没有 renderRules() 残留调用",
          "renderRules();" not in code, "找到 renderRules();")
    check("初始化用了 safe 包装", "_initSafe" in code, code[-600:])

    print("\n[7] 点击跳转不被滚动监听打断")
    check("有 setScrolling 时间窗", "setScrolling = Date.now()" in code)
    check("onBoxScroll 尊重时间窗",
          "Date.now() < setScrolling" in seg, seg[:150])

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

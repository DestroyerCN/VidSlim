"""调试工具隐藏手势解锁（2026-12-13 用户要求）。

方案：侧栏 Logo 连点 5 次 + 小键盘依次 135790，顺序正确且 10 秒内完成。
· 启动时一定隐藏，状态不持久化
· 只有成功时给一次中性绿色提示
· 界面与用户文档都不提示怎么开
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




def func_body(src, name):
    """精确取出函数体（花括号配对），不含前面注释。"""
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


def strip_comments(src):
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def main():
    app = open(os.path.join(ROOT, "vidslim", "web", "app.js"),
               encoding="utf-8").read()

    print("[1] 手势参数")
    check("连点 5 次", "_UNLOCK_CLICKS = 5" in app)
    check("按键序列 135790",
          "_UNLOCK_KEYS = ['1', '3', '5', '7', '9', '0']" in app)
    check("十秒窗口", "_UNLOCK_WINDOW_MS = 10000" in app)

    print("\n[2] 默认隐藏，状态不持久化")
    check("初始未解锁", "let DEBUG_UNLOCKED = false" in app)
    # 不能写进 localStorage / sessionStorage —— 否则重启还开着
    seg = app[app.find("DEBUG_UNLOCKED"):]
    seg = seg[:seg.find("function applyDebugToolsUI")]
    check("不写 localStorage", "localStorage" not in seg)
    check("不写 sessionStorage", "sessionStorage" not in seg)
    check("显示条件是 后端允许 且 已解锁",
          "allowed && DEBUG_UNLOCKED" in app)

    print("\n[3] 只认小键盘")
    check("用 e.code 判 Numpad", "Numpad[0-9]" in app)
    check("主键盘数字不算数", "isNumpad" in app)
    # 主键盘按了不应推进进度
    seg_k = app[app.find("function debugUnlockKey"):]
    seg_k = seg_k[:seg_k.find("function debugInstallUnlock")]
    check("非小键盘直接返回", "if(!isNumpad)" in seg_k)

    print("\n[4] 顺序与超时")
    check("按错整串重来", "_unlockReset()" in seg_k)
    check("有超时判定", "_unlockTick" in seg_k)
    check("超时也重置连点", "if(!_unlockTick())" in seg_k)

    print("\n[5] 成功时只给中性提示")
    seg_d = app[app.find("function _unlockDone"):]
    seg_d = seg_d[:seg_d.find("function debugLogoClick")]
    check("有提示", "notify(" in seg_d)
    # 只查 notify 的实参，注释里出现"调试"二字没关系（那不给用户看）
    m = re.search(r"notify\(([^)]*)\)", seg_d)
    arg = m.group(1) if m else ""
    check("提示是 helloworld（用户 2026-12-13 定）",
          "helloworld" in arg, arg)
    check("提示不提「调试」", "调试" not in arg, arg)
    check("提示不提「解锁」", "解锁" not in arg, arg)
    check("提示类型是 ok", "'ok'" in arg or '"ok"' in arg, arg)

    print("\n[5b] 不能引用别的闭包里的变量（2026-12-13 真踩过）")
    # 事故：_unlockDone 里写了 applyDebugToolsUI(LAST_CFG || {})，
    # 但 LAST_CFG 是 bridge.js 闭包里的私有变量，app.js 访问不到 →
    # ReferenceError，函数在 notify 之前就崩了 → 能解锁但没有提示。
    # 这里用正则查**代码里**的引用（注释里说明为何不能用是允许的）。
    code_only = re.sub(r"/\*.*?\*/", "", seg_d, flags=re.S)
    code_only = re.sub(r"//[^\n]*", "", code_only)
    check("_unlockDone 不读 LAST_CFG", "LAST_CFG" not in code_only,
          code_only[:200])
    # 整份 app.js 也不该访问 bridge 的私有变量
    app_code = re.sub(r"/\*.*?\*/", "", app, flags=re.S)
    app_code = re.sub(r"//[^\n]*", "", app_code)
    check("app.js 全文不读 LAST_CFG", "LAST_CFG" not in app_code)
    # 反过来确认它确实是 bridge 的私有变量（不是全局）
    brj = open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
               encoding="utf-8").read()
    check("LAST_CFG 定义在 bridge 闭包内", "let LAST_CFG" in brj)
    check("没有导出到 window", "window.LAST_CFG" not in brj)

    print("\n[5c] 解锁前的前置状态（2026-12-13 用户要求加深）")
    # 必须处在：应用设置页 + 内边栏选中「外观」+ 主题选「浅色」
    code_no_c = strip_comments(app)
    body_pre = func_body(code_no_c, "_unlockPreconditionMet")
    check("有三条校验", body_pre.count("return false") >= 3,
          body_pre[:300])
    check("查设置页 active", "view-settings" in body_pre)
    check("查内边栏是外观", "sec-appearance" in body_pre)
    check("查主题是浅色", "themeChoice !== 'light'" in body_pre
          or "themeChoice==='light'" in body_pre, body_pre[:400])
    # 两个阶段都要校验
    body_click = func_body(code_no_c, "debugLogoClick")
    check("连点阶段校验前置", "_unlockPreconditionMet()" in body_click)
    body_key = func_body(code_no_c, "debugUnlockKey")
    check("按键阶段也校验前置", "_unlockPreconditionMet()" in body_key)
    # 不满足时静默重置，不给提示
    check("不满足即重置", "_unlockReset()" in body_click)
    check("不满足时不提示", "notify" not in body_click, body_click[:300])

    print("\n[5d] 监听必须无条件挂上（2026-12-13 实测漏绑）")
    code_no_c2 = strip_comments(app)
    body_ui = func_body(code_no_c2, "applyDebugToolsUI")
    check("applyDebugToolsUI 无条件调 debugInstallUnlock",
          "debugInstallUnlock()" in body_ui
          and "if(allowed) debugInstallUnlock" not in body_ui,
          body_ui[-200:])
    check("初始化块也挂了一次",
          "_initSafe('debugInstallUnlock'" in app, "缺启动时绑定")

    print("\n[6] 手势监听挂在 Logo 上")
    check("找 .brand-ico", ".side-brand .brand-ico" in app)
    check("绑 click 事件", "addEventListener('click', debugLogoClick)" in app)
    check("只绑一次", "_unlockBound" in app)
    # Logo 有 aria-label="VidSlim"，无障碍工具不会念出"可点击"
    check("光标不用 pointer", "cursor = 'default'" in app)

    print("\n[7] 界面上不提示怎么开")
    body = open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                encoding="utf-8").read()
    # 不能出现"连点""手势""135790"这类说明
    for word in ("135790", "连点", "手势解锁", "点击 Logo"):
        # 只在 body 里查（代码注释里出现是允许的）
        check("正文没有「%s」" % word, word not in body)
    i18n_py = open(os.path.join(ROOT, "vidslim", "i18n_strings.py"),
                   encoding="utf-8").read()
    for word in ("135790", "连点 5", "连点5"):
        check("文案表没有「%s」" % word, word not in i18n_py)

    print("\n[8] 基础反调试")
    check("拦 F12", "'F12'" in app or "keyCode === 123" in app)
    check("拦 Ctrl+Shift+I", "'i'" in app and "shiftKey" in app)
    check("拦右键菜单", "contextmenu" in app)
    # 输入框的右键要留着（要复制粘贴）
    check("输入框放行右键",
          "input" in app and "textarea" in app and "if(tag ===" in app)
    wa = open(os.path.join(ROOT, "vidslim", "web_app.py"),
              encoding="utf-8").read()
    check("WebView2 关开发者工具", "_harden_webview2" in wa)
    check("用了 --disable-dev-tools", "--disable-dev-tools" in wa)
    check("有排错放开开关", "VIDSLIM_ALLOW_DEVTOOLS" in wa)
    # 必须在 WebView2 初始化之前设（main 里）
    i_call = wa.find("_harden_webview2()")
    i_win = wa.find("app.create_window()")
    check("反调试早于窗口创建", 0 < i_call < i_win,
          "harden=%d window=%d" % (i_call, i_win))

    print("\n[9] 后端仍保留守卫（前端不是唯一防线）")
    br = open(os.path.join(ROOT, "vidslim", "bridge.py"),
              encoding="utf-8").read()
    for fn in ("debug_make_report", "debug_clear_report"):
        seg_f = br[br.find("def " + fn):]
        seg_f = seg_f[:seg_f.find("def ", 10)]
        check("%s 有 enabled 守卫" % fn, "debugtools.enabled()" in seg_f)
    cfg = open(os.path.join(ROOT, "vidslim", "config.py"),
               encoding="utf-8").read()
    check("config 恒为 True（代码在包里）", "\nDEBUG_TOOLS = True" in cfg)
    check("注释说明靠手势隐藏", "手势" in cfg)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

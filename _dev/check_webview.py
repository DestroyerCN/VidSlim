"""
环境自检：确认 pywebview + WebView2 在当前机器上能不能真正显示出网页。

为什么单独写一个
----------------
开发过程中遇到过一次"窗口能弹出、但网页内容永远加载不出来"，
`NavigationCompleted` 报 `ConnectionAborted`。这种情况代码是好的，
是环境的 WebView2 起不来，需要一个 10 秒内能给出明确结论的工具。

用途：
1. 老大在自己机器上跑，确认不是代码问题
2. 换机器 / 换 Python 环境后快速验证
3. 打包后确认目标机器能跑

用法：
    python _dev/check_webview.py

退出码：
    0 = 一切正常，网页能加载
    1 = 窗口能开但网页加载失败（环境问题）
    2 = 连窗口都开不了（缺依赖）
"""

import io
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

TEST_HTML = """
<html><body style="background:#141518;color:#34c77b;font:16px 'Microsoft YaHei'">
<h2>WebView2 自检通过</h2>
<p>如果你看到这段绿字，说明 pywebview + WebView2 工作正常。</p>
</body></html>
"""


def _check_com() -> bool:
    """
    检查主线程的 COM 单元是不是 STA。

    WebView2 的 WinForms 控件要求 STA。如果线程被初始化成 MTA（或是被环境
    拦成 NA），初始化会抛 RPC_E_CHANGED_MODE，后续每次导航都以
    ConnectionAborted 收场 —— 表现很像"网页加载不出来"，极难查。
    """
    import ctypes
    names = {0: "None", 1: "STA", 2: "MTA", 3: "NA",
             4: "MTA_MAIN", 5: "STA_MAIN", 6: "IMPLICIT_MTA",
             7: "NA_ON_MTA", 8: "NA_ON_STA"}
    ole32 = ctypes.windll.ole32
    hr = ole32.CoInitializeEx(None, 2)          # COINIT_APARTMENTTHREADED
    apt = ctypes.c_long()
    qual = ctypes.c_long()
    hr2 = ole32.CoGetApartmentType(ctypes.byref(apt), ctypes.byref(qual))

    if hr2 != 0:
        print("[警告] COM 未初始化")
        return False

    name = names.get(apt.value, apt.value)
    if name == "STA":
        print("[通过] COM 单元 = STA")
        return True

    print(f"[警告] COM 单元 = {name}（WebView2 需要 STA）")
    if hr not in (0, 1):
        print(f"        CoInitializeEx(STA) 返回 {hr & 0xFFFFFFFF:#x}"
              f"（0x80010106 = 已被设成别的模式）")
    else:
        print("        CoInitializeEx 报告成功，但单元仍不是 STA ——")
        print("        说明本进程的 COM 被外部限制（沙箱 / 安全软件）。")
    return False


def main() -> int:
    print("=" * 56)
    print("VidSlim 环境自检")
    print("=" * 56)

    _check_com()

    # 1. 依赖
    try:
        import webview
    except ImportError as exc:
        print(f"[失败] pywebview 未安装：{exc}")
        return 2
    print("[通过] pywebview 已安装")

    # 2. WinForms（pywebview 会自己 AddReference，所以要 call 它）
    try:
        from webview.platforms import edgechromium  # noqa: F401
        from Microsoft.Web.WebView2.WinForms import WebView2
        print(f"[通过] WebView2 控件可用：{WebView2.__name__}")
    except Exception as exc:
        print(f"[失败] WebView2 程序集加载不了：{type(exc).__name__}: {exc}")
        return 2

    # 3. 运行时版本
    runtime_dir = os.environ.get("WEBVIEW2_RUNTIME_PATH") or ""
    for base in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),):
        cand = os.path.join(base, "Microsoft", "EdgeWebView", "Application")
        if os.path.isdir(cand):
            vers = [d for d in os.listdir(cand) if d[0].isdigit()]
            if vers:
                print(f"[通过] WebView2 运行时已安装：{sorted(vers)[-1]}")
            break
    else:
        print("[警告] 未找到 WebView2 运行时目录（Win10 可能未预装）")

    # 4. 真正跑一个窗口
    print("-" * 56)
    print("正在创建测试窗口（10 秒内应看到绿色文字）…")
    state = {"shown": False, "loaded": False, "error": ""}

    win = webview.create_window("VidSlim 自检", html=TEST_HTML,
                                width=560, height=220, on_top=True)

    def on_shown():
        state["shown"] = True
        print("[通过] 窗口已显示")

    def on_loaded():
        # 注意：destroy() 也会触发 loaded。所以必须用 JS 真的读到内容才算通过，
        # 否则 watchdog 关窗口后这里会误报"成功"（踩过）。
        if state.get("closing"):
            return
        try:
            text = win.evaluate_js("(document.querySelector('h2')||{}).innerText || ''")
        except Exception as exc:
            print(f"[失败] JS 执行不了：{type(exc).__name__}: {exc}")
            state["error"] = "js"
            state["closing"] = True
            try:
                win.destroy()
            except Exception:
                pass
            return

        if not text:
            # 页面没内容，说明是 destroy 带出来的假事件，等下一轮
            return

        state["loaded"] = True
        print(f"[通过] 网页已加载，读到标题：{text}")
        state["closing"] = True
        time.sleep(0.8)
        win.destroy()

    win.events.shown += on_shown
    win.events.loaded += on_loaded

    def watchdog():
        time.sleep(10)
        if not state["loaded"]:
            print(f"[失败] 10 秒内网页未加载  窗口显示了={state['shown']}")
            state["closing"] = True
            try:
                win.destroy()
            except Exception:
                pass

    threading.Thread(target=watchdog, daemon=True).start()
    webview.start()

    print("-" * 56)
    if state["loaded"] and not state["error"]:
        print("结论：环境正常，可以运行 VidSlim")
        return 0
    if state["shown"]:
        print("结论：窗口能开，但网页加载失败 —— 环境问题，不是代码问题")
        print("      常见原因：WebView2 进程被安全软件拦截、用户数据目录不可写")
        return 1
    print("结论：连窗口都开不了 —— 缺依赖或显示环境受限")
    return 2


if __name__ == "__main__":
    sys.exit(main())

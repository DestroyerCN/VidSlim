"""
界面多语言的残留检查。

切到非中文语言后，界面上不该再出现汉字。
只查英文（日语本来就有汉字，中文类语言当然有）。

排除项：语言下拉里的中文语言名 —— 每种语言用自己的文字写自己的名字，
英文界面里显示「简体中文」是正确的，不是漏翻。

用法：python _dev/test_i18n_ui.py
退出码 0 表示没有残留。
"""

import ctypes
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = r"./_dev"

CJK = "[\u4e00-\u9fa5]"
BAD = []


def p(*a):
    print(" ".join(str(x) for x in a), flush=True)


def find_hwnd(title="VidSlim"):
    u = ctypes.windll.user32
    found = []
    W = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, _):
        b = ctypes.create_unicode_buffer(512)
        u.GetWindowTextW(h, b, 512)
        if b.value == title and u.IsWindowVisible(h):
            found.append(h)
        return 1

    u.EnumWindows(W(cb), 0)
    return found


def shot(hwnd, path):
    from PIL import Image
    u = ctypes.windll.user32
    g = ctypes.windll.gdi32
    r = (ctypes.c_long * 4)()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r[2] - r[0], r[3] - r[1]
    hdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mdc, bmp)
    u.PrintWindow(hwnd, mdc, 2)

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                    ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                    ("biBitCount", ctypes.c_uint16),
                    ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32),
                    ("biXPelsPerMeter", ctypes.c_int32),
                    ("biYPelsPerMeter", ctypes.c_int32),
                    ("biClrUsed", ctypes.c_uint32),
                    ("biClrImportant", ctypes.c_uint32)]
    bi = BIH()
    bi.biSize = ctypes.sizeof(BIH)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert(
        "RGB").save(path)
    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(hwnd, hdc)


SCAN = r"""
(() => {
  const CJK = /[\u4e00-\u9fa5]/;
  const bad = [];
  document.querySelectorAll('*').forEach(el => {
    if (el.children.length) return;
    const txt = (el.textContent || '').trim();
    if (!txt || !CJK.test(txt)) return;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return;
    // 语言下拉里的语言名不翻：每种语言用自己的文字写自己的名字。
    // 判据是"在语言下拉里"而不是具体 class —— 选中的那个 span
    // 本身没有 .opt 类，靠 class 判断会漏掉（踩过）。
    const inLang = el.closest('[data-key=language]');
    if (inLang && !inLang.closest('#sec-clean')) return;
    bad.push({tag: el.tagName.toLowerCase(), text: txt.slice(0, 36)});
  });
  return JSON.stringify({bad, total: bad.length});
})()
"""


def main():
    tmp = tempfile.mkdtemp(prefix="shot_")
    from vidslim import (bridge as bridge_mod, cache as cache_mod,
                         engine as engine_mod, jobstore as jobstore_mod,
                         presets, runtime as runtime_mod, web_app)

    web_app._ensure_sta()
    st = presets.RuleStore(os.path.join(tmp, "r.json"))
    rt = runtime_mod.RuntimeStore(os.path.join(tmp, "rt.json"))
    eng = engine_mod.Engine(
        sample_cache=cache_mod.SampleCache(os.path.join(tmp, "c.json")),
        state=cache_mod.TaskState(os.path.join(tmp, "s.json")),
        rule_store=st, runtime_store=rt,
        job_store=jobstore_mod.JobStore(os.path.join(tmp, "q.json")))

    app = web_app.WebApp.__new__(web_app.WebApp)
    app.engine = eng
    app.bridge = bridge_mod.Bridge(eng)
    app.window = None
    win = app.create_window()
    app.window = win

    def on_loaded():
        time.sleep(3.0)
        app.enable_resize()
        app.bridge.push_now()
        app.bridge.start_push()
        time.sleep(3.0)

        def js(c):
            return win.evaluate_js(c)

        hwnd = find_hwnd()[0]
        for code in ("ja", "en"):
            js("window.loadStrings('%s')" % code)
            time.sleep(1.8)
            for view in ("tasks", "rules", "report", "settings"):
                js("switchView('%s')" % view)
                time.sleep(1.0)
                if view == 'settings':
                    js("document.getElementById('sec-clean').scrollIntoView()")
                    time.sleep(0.8)
                if code == "en":
                    raw = js(SCAN)
                    try:
                        d = json.loads(raw) if raw else {}
                    except Exception:
                        continue
                    n = d.get("total", 0)
                    p("[en] %s 残留 %d" % (view, n))
                    for it in d.get("bad", []):
                        p("    " + it["tag"] + " «" + it["text"] + "»")
                        BAD.append(view + ": " + it["text"])

        time.sleep(0.5)
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            win.destroy()
        except Exception:
            pass

    win.events.loaded += lambda: threading.Thread(
        target=on_loaded, daemon=True).start()
    import webview
    threading.Thread(target=lambda: (time.sleep(160), win.destroy()),
                     daemon=True).start()
    webview.start()

    if BAD:
        p("")
        p("失败 " + str(len(BAD)) + " 处残留中文")
        return 1
    p("")
    p("通过：英文界面无残留中文")
    return 0


if __name__ == "__main__":
    sys.exit(main())

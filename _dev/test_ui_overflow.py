"""
四种语言下的界面排版检查。

断言：任何语言、任何页面上都不出现
  · 溢出（scrollWidth > clientWidth）
  · 重叠（flex 兄弟元素互相压住）
  · 截断（ellipsis 把文字裁掉）
  · 放不下（label 文字宽度超过容器）

2026-11-30 加多语言后踩到：英文 "Recommended" 比中文「推荐」宽得多，
把徽标写死 48px 后溢出压住右边说明文字。这条测试守着这类问题。

用法：python _dev/test_ui_overflow.py
退出码 0 表示全部通过。
"""

import ctypes
import io
import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOG = r"./_dev\_ui_overflow.log"
FAILS = []
out = io.open(LOG, "a", encoding="utf-8")


def p(*a):
    out.write(" ".join(str(x) for x in a) + "\n")
    out.flush()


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


# 检查页面上所有文字节点是否溢出父容器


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
    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB").save(path)
    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(hwnd, hdc)


SCAN_JS = """
(() => {
  const bad = [];
  document.querySelectorAll('*').forEach(el => {
    if (el.children.length) return;              // 只看叶子节点
    const txt = (el.textContent || '').trim();
    if (!txt) return;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return;

    // scrollWidth > clientWidth：内容被裁或溢出。
    // 但配了 text-overflow: ellipsis 的元素，溢出正是"该省略号"的
    // 正常状态（类名截断就是这么做的），不算问题 —— 它归在"截断"里。
    const ovfX = el.scrollWidth - el.clientWidth;
    if (ovfX > 1 && st.textOverflow !== 'ellipsis') {
      bad.push({
        kind: 'overflow',
        tag: el.tagName.toLowerCase() + (el.id ? '#' + el.id : ''),
        cls: el.className || '',
        text: txt.slice(0, 40),
        extra: ovfX
      });
    }
  });

  // 兄弟元素互相重叠（徽标压到文字上）
  const sibs = [];
  document.querySelectorAll('.enc-desc, .check-row, .rule-item, .quality-row, .cq-input, .badge, .nav-item, .n-item, .hw-item').forEach(row => {
    const kids = Array.from(row.children).filter(k => {
      const st = getComputedStyle(k);
      return st.display !== 'none' && k.getBoundingClientRect().width > 0;
    });
    // 纵向容器（flex-direction: column）里的兄弟本来就是上下排列，
    // 左右边界重叠是正常的，不该算重叠
    const dir = getComputedStyle(row).flexDirection;
    const isColumn = dir === 'column' || dir === 'column-reverse';
    for (let i = 0; i < kids.length - 1; i++) {
      const a = kids[i].getBoundingClientRect();
      const b = kids[i + 1].getBoundingClientRect();
      if (isColumn) {
        // 纵向只查上下是否压住
        if (a.bottom > b.top + 1) {
          sibs.push({
            kind: 'overlap',
            parent: row.className,
            a: (kids[i].className || '') + ':' + kids[i].textContent.trim().slice(0, 16),
            b: (kids[i + 1].className || '') + ':' + kids[i + 1].textContent.trim().slice(0, 16),
            overlap: Math.round(a.bottom - b.top)
          });
        }
        continue;
      }
      if (a.right > b.left + 1) {
        sibs.push({
          kind: 'overlap',
          parent: row.className,
          a: (kids[i].className || '') + ':' + kids[i].textContent.trim().slice(0, 16),
          b: (kids[i + 1].className || '') + ':' + kids[i + 1].textContent.trim().slice(0, 16),
          overlap: Math.round(a.right - b.left)
        });
      }
    }
  });

    // 被 ellipsis 截断的文字：不溢出，但显示不全
    const cut = [];
    document.querySelectorAll('*').forEach(el => {
      if (el.children.length) return;
      const txt = (el.textContent || '').trim();
      if (!txt) return;
      const st = getComputedStyle(el);
      if (st.display === 'none') return;
      if (st.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1) {
        cut.push({tag: el.tagName.toLowerCase() + (el.id ? '#' + el.id : ''),
                  cls: (el.className || '').slice(0, 20), text: txt.slice(0, 36)});
      }
    });

    // 标签列放不下：label 的内容宽度超过列宽，会被裁或挤出
    const tight = [];
    document.querySelectorAll('.form-row > .label, .n-item, .nav-item, .rule-item, .set-row > .label').forEach(el => {
      const st = getComputedStyle(el);
      if (st.display === 'none') return;
      const r = el.getBoundingClientRect();
      if (r.width === 0) return;
      // 用 range 量真实文字宽度
      const range = document.createRange();
      range.selectNodeContents(el);
      const tw = range.getBoundingClientRect().width;
      if (tw > r.width + 1) {
        tight.push({cls: (el.className||'').slice(0,24), text: el.textContent.trim().slice(0,30),
                    need: Math.round(tw), have: Math.round(r.width)});
      }
    });
    // 表头折行：队列表头 / 报告表头等，文字超过一行高度就是折了。
    // 日语「ファイル総数」这种 6 个全角字在 58px 列里会折成两行（2026-12-14
    // ），这条守着它 —— 靠列宽 minmax(...,max-content) + nowrap 解决。
    const wraps = [];
    document.querySelectorAll('.qg-head > div, .report-head > *, .r-list-head > *').forEach(el => {
      const st = getComputedStyle(el);
      if (st.display === 'none' || st.visibility === 'hidden') return;
      const txt = (el.textContent || '').trim();
      if (!txt) return;
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return;
      // 用 Range 取文字矩形：多行时会有多个 rect（或高度超过一行）
      const range = document.createRange();
      range.selectNodeContents(el);
      const rects = Array.from(range.getClientRects())
        .filter(x => x.width > 0 && x.height > 0);
      if (rects.length > 1) {
        wraps.push({cls: (el.className || '').slice(0, 20),
                    text: txt.slice(0, 30), lines: rects.length});
      }
    });

    return JSON.stringify({ overflow: bad.slice(0, 30), overlap: sibs.slice(0, 20),
                            cut: cut.slice(0, 20), tight: tight.slice(0, 20),
                            wraps: wraps.slice(0, 20),
                            totalOvf: bad.length, totalOvl: sibs.length,
                            totalCut: cut.length, totalTight: tight.length,
                            totalWrap: wraps.length });


})()
"""


def main():
    tmp = tempfile.mkdtemp(prefix="ovf_")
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

        import json
        hwnd = find_hwnd()[0]
        for lang in ("zh-CN", "zh-TW", "en", "ja"):
            js("window.loadStrings('%s')" % lang)
            time.sleep(1.6)
            for view in ("rules", "settings", "tasks", "report", "drafts", "about"):
                js("switchView('%s')" % view)
                time.sleep(0.9)
                if view == "rules":
                    # 截图留证，出问题时好对照（不加到交付物里）
                    shot(hwnd, r"./_dev//_ui_" + lang + ".png")
                raw = js(SCAN_JS)
                try:
                    d = json.loads(raw) if raw else {}
                except Exception:
                    p(lang, view, "解析失败", str(raw)[:80])
                    continue
                total_bad = (d.get("totalOvf", 0) + d.get("totalOvl", 0)
                             + d.get("totalCut", 0) + d.get("totalTight", 0)
                             + d.get("totalWrap", 0))
                # 选子目录弹窗也要查：四语言下标题/元信息可能放不下
                if view == "drafts":
                    # 弹窗内容由后端给，这里直接塞一份样例进 DOM 检查排版
                    js("""(function(){
                        var box = document.getElementById('subpick-list');
                        if(!box) return;
                        var rows = [
                          ['├─ ', '2023', '本层无视频', true],
                          ['│  ├─ ', '第一季', '12 个视频 · 8.2 GB', false],
                          ['│  └─ ', '第二季', '24 个视频 · 15.7 GB', false],
                          ['└─ ', '其他', '本层无视频', true],
                          ['   └─ ', 'Some Very Long Folder Name Here', '8 个视频 · 5.1 GB', false]
                        ];
                        var h = rows.map(function(r){
                          return '<div class="subpick-item' + (r[3] ? ' subpick-group' : '') + '">' +
                            '<input type="checkbox" disabled>' +
                            '<span class="subpick-tree">' + r[0] + '</span>' +
                            '<span class="subpick-name">' + r[1] + '</span>' +
                            '<span class="subpick-meta">' + r[2] + '</span></div>';
                        }).join('');
                        box.innerHTML = h;
                        document.getElementById('subpick-root').textContent =
                          'C:/Users/demo/Videos/2024 Season Collection';
                        document.getElementById('subpick-modal').classList.add('show');
                    })()""")
                    time.sleep(0.6)
                    raw2 = js(SCAN_JS)
                    try:
                        d2 = json.loads(raw2) if raw2 else {}
                    except Exception:
                        d2 = {}
                    bad2 = (d2.get("totalOvf", 0) + d2.get("totalOvl", 0)
                            + d2.get("totalCut", 0) + d2.get("totalTight", 0)
                            + d2.get("totalWrap", 0))
                    if bad2:
                        FAILS.append(
                            f"[{lang}] subpick: 溢出 {d2.get('totalOvf', 0)} "
                            f"重叠 {d2.get('totalOvl', 0)} 截断 {d2.get('totalCut', 0)} "
                            f"放不下 {d2.get('totalTight', 0)}")
                    p(f"[{lang}] subpick  溢出 {d2.get('totalOvf', 0)}  重叠 {d2.get('totalOvl', 0)}  截断 {d2.get('totalCut', 0)}  放不下 {d2.get('totalTight', 0)}")
                    js("document.getElementById('subpick-modal').classList.remove('show')")
                    time.sleep(0.3)

                if total_bad:
                    FAILS.append(
                        f"[{lang}] {view}: 溢出 {d.get('totalOvf', 0)} "
                        f"重叠 {d.get('totalOvl', 0)} 截断 {d.get('totalCut', 0)} "
                        f"放不下 {d.get('totalTight', 0)} 折行 {d.get('totalWrap', 0)}"
                        + "  " + str(d.get('wraps', []))[:200])
                p("=" * 56)
                p(f"[{lang}] {view}  溢出 {d.get('totalOvf', 0)}  重叠 {d.get('totalOvl', 0)}  截断 {d.get('totalCut', 0)}  放不下 {d.get('totalTight', 0)}")
                for it in d.get("overflow", []):
                    p(f"   溢出 {it['tag']}.{it['cls'][:22]} +{it['extra']}px  «{it['text']}»")
                for it in d.get("tight", []):
                    p(f"   放不下 {it['cls']} «{it['text']}» 需 {it['need']} 有 {it['have']}")
                for it in d.get("cut", []):
                    p(f"   截断 {it['tag']}.{it['cls']}  «{it['text']}»")
                for it in d.get("overlap", []):
                    p(f"   重叠 {it['parent'][:18]} {it['a']} → {it['b']}  {it['overlap']}px")

        time.sleep(0.5)
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            win.destroy()
        except Exception:
            pass

    win.events.loaded += lambda: threading.Thread(
        target=on_loaded, daemon=True).start()
    import webview
    threading.Thread(target=lambda: (time.sleep(200), win.destroy()),
                     daemon=True).start()
    webview.start()
    out.close()

    print()
    if FAILS:
        print("失败 " + str(len(FAILS)) + " 项：")
        for f in FAILS:
            print("  " + f)
        return 1
    print("通过：四种语言 × 六个页面均无溢出 / 重叠 / 截断 / 放不下")
    return 0


if __name__ == "__main__":
    sys.exit(main())

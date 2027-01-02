# -*- coding: utf-8 -*-
"""数据清理按钮的两段式确认（与任务移除同款）。

断言：
  · 未勾选时按钮禁用
  · 勾选后点「清理所选数据」→ 进入确认态（出现 × / √ 两个按钮）
  · 点 × → 回到常态，没有调 clearData
  · 点 √ → 才真的调 clearData
  · 确认态 5 秒无操作会自动收回
"""

import json
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PASS = 0
FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def main():
    from vidslim import (bridge as bridge_mod, cache as cache_mod,
                         engine as engine_mod, jobstore as jobstore_mod,
                         presets, runtime as runtime_mod, web_app)

    web_app._ensure_sta()
    tmp = tempfile.mkdtemp(prefix="cln_")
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

    result = {"done": False}

    def on_loaded():
        time.sleep(3.0)
        app.enable_resize()
        app.bridge.push_now()
        app.bridge.start_push()
        time.sleep(2.5)

        def js(c):
            return win.evaluate_js(c)

        try:
            js("switchView('settings')")
            time.sleep(0.8)
            js("document.getElementById('sec-clean').scrollIntoView()")
            time.sleep(0.5)

            # 1) 未勾选：按钮应为禁用
            v = js("""(function(){
                document.querySelectorAll('#sec-clean .cb').forEach(function(c){
                    c.checked = false; c.dispatchEvent(new Event('change', {bubbles:true}));
                });
                if (typeof cleanCount === 'function') cleanCount();
                var b = document.getElementById('btn-clean');
                return JSON.stringify({disabled: b ? b.disabled : null});
            })()""")
            d = json.loads(v)
            check("未勾选时按钮禁用", d.get("disabled") is True, str(d))

            # 2) 勾一项后按钮可用；点它进确认态
            v2 = js("""(function(){
                var cb = document.querySelector('#sec-clean .cb');
                if (cb){ cb.checked = true; cb.dispatchEvent(new Event('change', {bubbles:true})); }
                if (typeof cleanCount === 'function') cleanCount();
                var b = document.getElementById('btn-clean');
                var wasDisabled = b ? b.disabled : null;
                if (b) b.click();
                var slot = document.getElementById('clean-slot');
                return JSON.stringify({
                    wasDisabled: wasDisabled,
                    armed: slot ? slot.classList.contains('armed') : null,
                    yes: !!document.querySelector('#clean-slot .cl-yes'),
                    no: !!document.querySelector('#clean-slot .cl-no')
                });
            })()""")
            d2 = json.loads(v2)
            check("勾选后按钮可用", d2.get("wasDisabled") is False, str(d2))
            check("进入确认态", d2.get("armed") is True, str(d2))
            check("出现 × 按钮", d2.get("no") is True, str(d2))
            check("出现 √ 按钮", d2.get("yes") is True, str(d2))

            # 2b) 确认态总宽 == 常态宽（切换时不跳位）
            v2b = js("""(function(){
                var slot = document.getElementById('clean-slot');
                var wArmed = slot ? slot.getBoundingClientRect().width : 0;
                var yes = document.querySelector('#clean-slot .cl-yes');
                var no = document.querySelector('#clean-slot .cl-no');
                var wyn = yes ? yes.getBoundingClientRect().width : 0;
                var wno = no ? no.getBoundingClientRect().width : 0;
                return JSON.stringify({
                    armed: Math.round(wArmed), yes: Math.round(wyn), no: Math.round(wno)
                });
            })()""")
            d2b = json.loads(v2b)
            # 先回常态量基准，再回来
            v2c = js("""(function(){
                var slot = document.getElementById('clean-slot');
                var no = document.querySelector('#clean-slot .cl-no');
                if (no) no.click();
                var wNorm = slot ? slot.getBoundingClientRect().width : 0;
                var b = document.getElementById('btn-clean');
                if (b) b.click();
                return JSON.stringify({norm: Math.round(wNorm)});
            })()""")
            d2c = json.loads(v2c)
            # 2b-顺序) √ 在左、× 在右（与参考一致）
            v2o = js("""(function(){
                var s = document.getElementById('clean-slot');
                var k = s ? s.children : [];
                return JSON.stringify({first: k[0] ? (k[0].className||'') : '',
                                       last: k[k.length-1] ? (k[k.length-1].className||'') : ''});
            })()""")
            d2o = json.loads(v2o)
            check("√ 在左、× 在右",
                  'cl-yes' in d2o.get('first', '') and 'cl-no' in d2o.get('last', ''),
                  str(d2o))
            check("确认态总宽 == 常态总宽",
                  abs(d2b.get("armed", 0) - d2c.get("norm", 0)) <= 1,
                  "armed=%s norm=%s" % (d2b.get("armed"), d2c.get("norm")))
            check("确认态两按钮等宽",
                  abs(d2b.get("yes", 0) - d2b.get("no", 0)) <= 1,
                  "yes=%s no=%s" % (d2b.get("yes"), d2b.get("no")))
            # 回到确认态继续后面的断言
            js("""(function(){
                var no = document.querySelector('#clean-slot .cl-no');
                if (no) no.click();
                var b = document.getElementById('btn-clean');
                if (b) b.click();
            })()""")

            # 3) 点 × → 回常态
            v3 = js("""(function(){
                var no = document.querySelector('#clean-slot .cl-no');
                if (no) no.click();
                var slot = document.getElementById('clean-slot');
                return JSON.stringify({
                    armed: slot ? slot.classList.contains('armed') : null,
                    btnBack: !!document.getElementById('btn-clean')
                });
            })()""")
            d3 = json.loads(v3)
            check("点 × 退出确认态", d3.get("armed") is False, str(d3))
            check("点 × 回到常态按钮", d3.get("btnBack") is True, str(d3))

            # 4) 再进确认态 → 点 √ → 应调用 clearData（打桩计数）
            v4 = js("""(function(){
                window.__cleanCalls = 0;
                var orig = (window.VSACT && VSACT.clearData) ? VSACT.clearData : null;
                if (window.VSACT) {
                    window.VSACT.clearData = function(kinds){
                        window.__cleanCalls += 1;
                        return Promise.resolve({ok: true, cleared: {}});
                    };
                }
                var b = document.getElementById('btn-clean');
                if (b) b.click();
                var yes = document.querySelector('#clean-slot .cl-yes');
                if (yes) yes.click();
                return JSON.stringify({calls: window.__cleanCalls});
            })()""")
            time.sleep(0.4)
            d4 = json.loads(v4)
            check("点 √ 才调用 clearData", d4.get("calls") == 1, str(d4))

            # 5) 自动收回：进入确认态后等 5.5 秒
            js("""(function(){
                var cb = document.querySelector('#sec-clean .cb');
                if (cb){ cb.checked = true; cb.dispatchEvent(new Event('change', {bubbles:true})); }
                if (typeof cleanCount === 'function') cleanCount();
                var b = document.getElementById('btn-clean');
                if (b) b.click();
            })()""")
            time.sleep(5.6)
            v5 = js("""(function(){
                var slot = document.getElementById('clean-slot');
                return JSON.stringify({armed: slot ? slot.classList.contains('armed') : null});
            })()""")
            d5 = json.loads(v5)
            check("5 秒后自动收回", d5.get("armed") is False, str(d5))

        except Exception as e:
            check("执行异常", False, str(e))
        finally:
            result["done"] = True
            try:
                win.destroy()
            except Exception:
                pass

    win.events.loaded += lambda: threading.Thread(
        target=on_loaded, daemon=True).start()
    import webview
    threading.Thread(target=lambda: (time.sleep(90), win.destroy()),
                     daemon=True).start()
    webview.start()
    time.sleep(0.5)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

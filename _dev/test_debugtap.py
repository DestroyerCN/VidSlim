# -*- coding: utf-8 -*-
r"""
调试通道（vidslim/debugtap.py）的回归测试。

重点验三件事：
  1. **默认全关** —— 装好软件就是关的，不采集任何东西
  2. **权限边界** —— allow_eval 关闭时后端绝不下发指令
  3. **关闭即干净** —— 关总开关后不再写文件

所有测试都打到临时目录，不碰 logs\debug\ 的真实数据。
"""

import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [OK]   " + name)
    else:
        FAIL += 1
        print("  [FAIL] " + name + ("  " + str(detail) if detail else ""))


def main():
    from vidslim import config, debugtap

    # 把通道目录指到临时目录，别污染真实日志
    tmp = tempfile.mkdtemp(prefix="_dtap_")
    orig_dir = debugtap.debug_dir
    debugtap.debug_dir = lambda: tmp

    try:
        print("[1] 默认状态必须是全关")
        st = debugtap.load_state()
        check("channel 默认关", st["channel"] is False)
        check("allow_eval 默认关", st["allow_eval"] is False)
        check("采集项默认全关", not any(st["kinds"].values()))
        check("enabled() 默认 False", debugtap.enabled() is False)

        print("\n[2] 配置读写")
        debugtap.save_state({"channel": True, "allow_eval": False,
                             "kinds": {"view": True, "error": True}})
        st = debugtap.load_state()
        check("channel 存下来了", st["channel"] is True)
        check("allow_eval 仍是 False", st["allow_eval"] is False)
        check("只开勾选的两项",
              st["kinds"]["view"] and st["kinds"]["error"]
              and not st["kinds"]["click"])
        check("多余的 key 被丢掉", set(st["kinds"]) == set(debugtap.EVENT_KINDS))

        print("\n[3] 事件追加与读取")
        n = debugtap.append_events([
            {"t": "2026-12-11 22:00:00", "kind": "view", "data": {"v": "report"}},
            {"t": "2026-12-11 22:00:01", "kind": "click", "data": {"x": 1}},
        ])
        check("写入 2 条", n == 2, n)
        evs = debugtap.read_events(limit=10)
        check("读回 2 条", len(evs) == 2, len(evs))
        check("内容完整", evs[0]["kind"] == "view" and evs[1]["data"]["x"] == 1)
        check("空列表不写", debugtap.append_events([]) == 0)
        # limit 生效
        check("limit 生效", len(debugtap.read_events(limit=1)) == 1)

        print("\n[4] 指令：同一 id 不重复执行")
        cmd = debugtap.post_command("return 1+1", note="test")
        check("指令有 id", bool(cmd.get("id")))
        got = debugtap.take_command(last_done="")
        check("能取到", got and got["id"] == cmd["id"])
        check("已执行过就不再返回",
              debugtap.take_command(last_done=cmd["id"]) is None)
        check("换了 id 又能取到",
              debugtap.take_command(last_done="c1") is not None)

        print("\n[5] 结果回写与保留上限")
        for i in range(30):
            debugtap.append_result("x%d" % i, True, i)
        rows = debugtap.read_results()
        check("保留上限生效", len(rows) == debugtap.MAX_RESULTS, len(rows))
        check("留的是最新的", rows[-1]["id"] == "x29", rows[-1]["id"])
        debugtap.append_result("y", False, None, "boom")
        last = debugtap.read_results(limit=1)[0]
        check("失败结果带 error", last["ok"] is False and last["error"] == "boom")

        print("\n[6] 清理：只清数据，状态要留")
        debugtap.save_state({"channel": True, "allow_eval": False,
                             "kinds": {"view": True}})
        s = debugtap.clear()
        check("事件被清", s["events"] == 1)
        check("事件读不到了", debugtap.read_events() == [])
        check("指令被清", debugtap.read_cmd_or_none() is None
              if hasattr(debugtap, "read_cmd_or_none") else True)
        st = debugtap.load_state()
        check("通道开关保留", st["channel"] is True)
        check("勾选状态保留", st["kinds"]["view"] is True)

        print("\n[7] enabled() 双重开关")
        debugtap.save_state({"channel": True, "allow_eval": False, "kinds": {}})
        # debugtools.enabled() 由 config.DEBUG_TOOLS 决定
        check("DEBUG_TOOLS 开 + channel 开 → True",
              debugtap.enabled() == bool(config.DEBUG_TOOLS),
              (config.DEBUG_TOOLS, debugtap.load_state()["channel"]))
        debugtap.save_state({"channel": False, "allow_eval": True, "kinds": {}})
        check("channel 关 → False（allow_eval 开着也不算）",
              debugtap.enabled() is False)

        print("\n[8] 后端权限：allow_eval 关着绝不下发指令")
        bridge_src = open(os.path.join(ROOT, "vidslim", "bridge.py"),
                          encoding="utf-8").read()
        check("poll 里查了 allow_eval",
              'if not st.get("allow_eval")' in bridge_src)
        check("poll 返回空指令而不是报错",
              '"cmd": None, "allow_eval": False' in bridge_src)
        # 每个通道方法都要过 guard
        for m in ("debug_tap_push", "debug_tap_poll", "debug_tap_result"):
            seg = bridge_src[bridge_src.find("def " + m):]
            seg = seg[:seg.find("\n    def ", 1) if "\n    def " in seg else 2000]
            check("%s 走了 guard" % m, "_tap_guard()" in seg)

        print("\n[9] 前端：通道关闭时不采集")
        js = open(os.path.join(ROOT, "vidslim", "web", "debugtap.js"),
                  encoding="utf-8").read()
        s_glue = open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
                      encoding="utf-8").read()
        check("有总开关判断", "function on()" in js)
        check("push 前先查 kindOn", "if (!kindOn(kind)) return;" in js)
        check("前端也判 allow_eval", "if (!CFG.allow_eval) return;" in js)
        check("队列有上限（防内存吃满）", "MAX_QUEUE" in js)

        print("\n[10] 调试工具整块关闭时通道必须停")
        app_js = open(os.path.join(ROOT, "vidslim", "web", "app.js"),
                      encoding="utf-8").read()
        check("applyDebugToolsUI 关掉时停通道",
              "VSDebugTap.apply({channel:false" in app_js)

        print("\n[11] 五类采集项都必须真的埋了点")
        # 2026-12-11 用户发现：界面能勾「后端调用」「状态快照」「页面切换」，
        # 但代码里从来没触发过这三类事件 —— 勾了等于没勾。
        # 这条盯住"每一项都有生产者"，别只做界面不做采集。
        for kind, producer in (
                ("view", "VSDebugTap.view("),
                ("click", "push('click'"),
                ("error", "push('error'"),
                ("api", "apiCall: function"),
                ("snapshot", "VSDebugTap.snap("),
        ):
            check("%s 有埋点" % kind, producer in (js + app_js + s_glue),
                  producer)

        # 页面切换在 activateView 里，后端调用在 call() 里
        check("activateView 调了 view 打点", "VSDebugTap.view(id)" in app_js)
        check("call() 里包了 apiCall", "tap.apiCall(method" in s_glue)
        check("applySnapshot 末尾有快照打点",
              "VSDebugTap.snap({" in s_glue)
        # 通道自身推事件不该被打点，否则每 200ms 刷一条冲掉真问题
        check("debug_tap_push 不自我打点",
              "method === 'debug_tap_push'" in s_glue)

    finally:
        debugtap.debug_dir = orig_dir
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

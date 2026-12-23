"""报告页与暂停语义（2026-12-12 用户提的三条）。

1. 报告列表没有行分割、不显示时间
2. 报告详情里状态列表头和内容不对齐；运行指标排版怪异
3. 暂停按钮是开关语义（点两次就悄悄开始），反直觉
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vidslim import i18n  # noqa: E402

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
    html = io.open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                   encoding="utf-8").read()
    app = io.open(os.path.join(ROOT, "vidslim", "web", "app.js"),
                  encoding="utf-8").read()
    brj = io.open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
                  encoding="utf-8").read()
    brp = io.open(os.path.join(ROOT, "vidslim", "bridge.py"),
                  encoding="utf-8").read()
    eng = io.open(os.path.join(ROOT, "vidslim", "engine.py"),
                  encoding="utf-8").read()

    print("[1] 报告列表：行分割 + 生成时间")
    # 分割线用 --border 而不是 --border-soft：soft 太淡，行少时看不见
    rrow = re.search(r"\.rlist\s+\.rrow\{[^}]*\}", css)
    check("报告行有 border-bottom", rrow and "border-bottom" in rrow.group(0))
    check("用的是 --border（不是过淡的 soft）",
          rrow and "var(--border)" in rrow.group(0),
          rrow.group(0)[:60] if rrow else "")
    check("有 hover 反馈", rrow and "transition" in rrow.group(0))
    # ---- 最后一行那根收口线 ----
    # 踩过两次：
    #   ① 容器 border-bottom:none，指望最后一行自己画线 → 线落在 8px 圆角里被裁
    #   ② 容器 flex:1 撑满高度 → 底边框跑到几百像素之外，最后一行下面空一大片
    box = re.search(r"^\.rlist\{([^}]*)\}", css, re.M)
    box_code = re.sub(r"/\*.*?\*/", "", box.group(1) if box else "", flags=re.S)
    check("容器边框四边完整", "border-bottom:none" not in box_code,
          box_code[:80])
    check("容器用 --border 同色", "var(--border)" in box_code)
    # 关键：不能撑满，否则收口线离最后一行太远
    check("容器不撑满（flex 不取 1）",
          "flex:1;" not in box_code and "flex:0 1 auto" in box_code,
          box_code[:80])
    check("有 max-height 兜底（行多时内部滚动）", "max-height" in box_code)
    last = re.search(r"\.rlist\s+\.rrow:last-child\{([^}]*)\}", css)
    check("最后一行不画底线（否则叠成双线）",
          last and "border-bottom:none" in last.group(1),
          last.group(1)[:60] if last else "")

    print("\n[1c] DATA 白名单不能漏字段")
    # applySnapshot 是按字段白名单重组的，后端加了新字段这里不写就等于没加。
    # 2026-12-12 就因为这个 last_done_at 一直是空的。
    check("applySnapshot 透传 last_done_at",
          "last_done_at: j.last_done_at" in brj,
          "白名单里没写，界面永远空")
    # 时间来自后端 last_done_at，不是 new Date()
    check("列表渲染时间字段", "last_done_at" in app)
    check("时间样式存在", ".rlist .rtime" in css)
    check("路径+时间竖排（rmain）", ".rlist .rmain" in css)
    # 报告是长期留存的，跨年之后只写 12-12 分不清哪一年（用户 2026-12-12 问）
    check("显示到年（不裁掉年份）", "replace(/^\\d{4}-/" not in app)
    check("裁到分钟（去掉秒）", "slice(0, 16)" in app)
    # 后端索引
    check("bridge 有 _last_done_index", "_last_done_index" in brp)
    check("快照带 last_done_at", '"last_done_at"' in brp)

    print("\n[1b] 调试样例也有时间")
    # 调试样例是内存造的假任务，不落 state.json，所以没有 completed 记录。
    # 用户用调试工具生成 5 条报告后发现列表里时间是空的（2026-12-12）。
    dbg = io.open(os.path.join(ROOT, "vidslim", "debugtools.py"),
                  encoding="utf-8").read()
    check("调试任务带时间", "debug_done_at" in dbg)
    check("_job 优先读调试时间", 'getattr(job, "debug_done_at"' in brp)
    try:
        from vidslim import debugtools as dbg_mod
        jobs = dbg_mod.build_jobs()
        check("造出 5 条样例", len(jobs) == 5, len(jobs))
        check("每条都有时间",
              all(getattr(j, "debug_done_at", "") for j in jobs))
        check("时间格式是 YYYY-MM-DD HH:MM:SS",
              all(len(getattr(j, "debug_done_at", "")) == 19 for j in jobs))
    except Exception as exc:
        check("能构造调试任务", False, repr(exc))

    print("\n[2] 状态列：表头和内容都居中")
    # 上一轮我理解反了：用户要的是"整体居中"，不是"都靠左"。
    # 内容（徽章）本来就是居中的，偏的是表头 —— 全局 thead th 是 left。
    check("表头和单元格一起居中",
          ".report-list th.c-center" in css and ".report-list td.c-center" in css)
    check("居中规则是 text-align:center",
          re.search(r"\.report-list th\.c-center[^{]*\{[^}]*text-align:\s*center",
                    css) is not None)
    # 千万别再改成 flex-start —— 那是把内容也左对齐，方向反了
    seg = css[css.find(".report-list th.c-center"):
              css.find(".report-list th.c-center") + 600]
    check("没有把徽章改成左对齐", "flex-start" not in seg)
    check("状态列表头带 c-center", 'class="c-center"' in html)
    check("状态列单元格带 c-center", 'class="c-center"' in app)
    check("徽章 justify-content:center",
          re.search(r"\.badge\{[^}]*justify-content:center", css) is not None)

    print("\n[2b] 运行指标：三列（项目 / 峰值 / 平均），谷值已去掉")
    mg = re.search(r"\.metric-grid\{([^}]*)\}", css)
    mg_code = re.sub(r"/\*.*?\*/", "", mg.group(1) if mg else "", flags=re.S)
    check("metric-grid 存在", bool(mg))
    check("三列布局（repeat(2)）", "repeat(2" in mg_code, mg_code[:80])
    check("有 text-align:left", "text-align:left" in mg_code)
    # 数值列用固定宽度：用 1fr 会把 "—" 摊得东一个西一个（用户 2026-12-13 指出）
    check("数值列固定宽度", re.search(r"repeat\(2,\s*\d+px\)", mg_code) is not None,
          mg_code[:80])
    check("不靠 1fr 平分", "repeat(2, minmax(88px,1fr))" not in mg_code)
    # 谷值列去掉（2026-12-23 用户要求）；平均列保留
    check("渲染里有平均", "web.hw.avg" in app)
    check("渲染里不再有谷值列", "web.hw.low" not in app)
    check("不再用 low_avg 拼一格", "'web.hw.low_avg'" not in app)
    for lang in i18n.LANGUAGES:
        v = i18n.t("web.hw.avg", lang=lang)
        check("%s web.hw.avg 有文案" % lang, v and v != "web.hw.avg", v)

    print("\n[2d] 报告表列宽固定，表头不折行")
    # 没有 table-layout:fixed 时 th 的 width 只是建议值，
    # "6298.1 MB" 会把「原始大小」挤到折行（用户 2026-12-13 截图指出）
    check("table-layout:fixed", ".report-list table{table-layout:fixed}" in css)
    check("表头不折行", ".report-list th{white-space:nowrap}" in css)
    check("单元格超长省略",
          re.search(r"\.report-list td\{[^}]*text-overflow:ellipsis", css)
          is not None)
    # 宽度要够放"原始大小"四个字（12px 字体约 48px + 左右 padding 24px）
    before = re.search(r'style="width:(\d+)px"[^>]*col_before', html)
    check("原始大小列 ≥100px", before and int(before.group(1)) >= 100,
          before.group(1) if before else "未找到")

    print("\n[2c] 运行指标接的是真实统计，不是写死的假数据")
    # 2026-12-13 起实例归引擎（批次收尾要落盘），bridge 只转发
    check("有 hwstats 实例", "hwstats.HwStats()" in eng)
    check("采样时喂给统计", "self.hw_stats.add(" in brp)
    check("传的是原始数值不是字符串", "float(gpu[" in brp or "gpu.get(" in brp)
    check("新批次重置", "self.hw_stats.start()" in eng)
    check("报告返回带 hw", '"hw": self._hw_for_path(' in brp
          or '"hw": self._hw_summary()' in brp)
    check("有 _hw_summary", "def _hw_summary" in brp)
    # 前端不再出现写死的示例值
    check("app.js 没有写死的 61%", "'61%'" not in app)
    check("app.js 没有写死的 142.7", "142.7" not in app)
    check("拿不到就显示 —", "'—'" in app)

    print("\n[3] 暂停：只暂停，不再翻转")
    pause = re.search(r"def pause\(self\).*?return \{", brp, re.S)
    check("bridge.pause 存在", bool(pause))
    body = pause.group(0) if pause else ""
    check("只调 pause，不调 resume", "self.engine.resume()" not in body, body[:100])
    check("重复调用幂等", "if not self.engine.is_paused" in body)
    check("有独立的 resume 接口", "def resume(self)" in brp)
    # 主按钮在暂停态分流到 resume，避免 start 重置批次计数
    check("前端 start 按 paused 分流", "window.LAST_SNAP.paused" in brj)
    check("分流走 resume", "call('resume')" in brj)
    # 暂停中禁用暂停键，避免"再点一次就开跑"
    check("暂停时禁用暂停键", "!snap.running || !!snap.paused" in brj)

    print("\n[X] 空状态与「添加路径」页统一（2026-12-13 用户要求）")
    css = open(os.path.join(ROOT, "vidslim", "web", "style.css"),
               encoding="utf-8").read()
    css_code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)

    # .rlist.is-empty 要虚线框
    i = css_code.find(".rlist.is-empty{")
    body = css_code[i:css_code.find("}", i)] if i >= 0 else ""
    check("报告空态容器有虚线", "dashed" in body, body[:200])
    check("虚线宽度 1.5px", "1.5px dashed" in body, body[:200])
    check("背景透明（露出底板）", "background:transparent" in body or
          "background: none" in body, body[:250])

    # .report-empty 撑满 + 居中
    i2 = css_code.find(".report-empty{")
    body2 = css_code[i2:css_code.find("}", i2)] if i2 >= 0 else ""
    check("空态撑满容器", "flex:1 1 auto" in body2, body2[:200])
    check("内容垂直居中", "justify-content:center" in body2, body2[:240])

    # 图标尺寸与 .empty 一致（96px）
    i3 = css_code.find(".report-empty .drop{")
    body3 = css_code[i3:css_code.find("}", i3)] if i3 >= 0 else ""
    check("图标 96px（与添加路径页一致）",
          "width:96px" in body3 and "height:96px" in body3, body3[:200])

    # 图标本身也调成 38
    check("SVG 尺寸 38", "width:38px" in app, "未改到 38px")

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

"""底栏「正在压缩 / 正在采样」（2026-12-12 用户要求）。

需求原文：
  · 中间划一块 log，固定长度，不影响当前显示的
  · 显示正在压缩和正在采样，显示真实的当前正在处理什么
  · 「正在压缩：」「正在采样：」要多语言且固定位置
  · 路径+文件名直接抄过来显示，超长就慢速滚动
  · 多路 3 秒换一路，单路不轮换
  · 只在压缩/采样中显示，没任务时两个「正在」一起隐藏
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
    html = io.open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                   encoding="utf-8").read()
    css = io.open(os.path.join(ROOT, "vidslim", "web", "style.css"),
                  encoding="utf-8").read()
    js = io.open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
                 encoding="utf-8").read()
    eng = io.open(os.path.join(ROOT, "vidslim", "engine.py"),
                  encoding="utf-8").read()
    br = io.open(os.path.join(ROOT, "vidslim", "bridge.py"),
                 encoding="utf-8").read()

    print("[1] 底栏结构：只有一行")
    check("有 now-bar 容器", 'id="now-bar"' in html)
    # 用户 2026-12-12 明确要求单行：压缩优先，两件事同时发生只显示压缩
    check("只有一行 now-line", html.count('class="now-line"') == 1,
          html.count('class="now-line"'))
    check("不再有独立的两行容器",
          'now-enc-line' not in html and 'now-sam-line' not in html)
    check("容器初始 hidden（空闲不占位）", 'class="now-bar" id="now-bar" hidden' in html)
    # 标签要能在两种文字间切换，所以不能写死 data-i18n，由 JS 填
    check("标签元素存在", 'id="now-label"' in html)
    check("标签由 JS 切换（不写死 data-i18n）",
          'data-i18n="hw.now_encoding"' not in html)

    print("\n[1b] 压缩优先：两边都有时只显示压缩")
    check("先判有压缩", "const showingEncode = encList.length > 0" in js)
    check("按类别选列表", "showingEncode ? encList : samList" in js)
    check("标签跟着类别切", "showingEncode ? 'hw.now_encoding' : 'hw.now_sampling'" in js)
    # 指纹带类别，从"压 1"切"采 1"时索引要复位
    check("轮播指纹区分类别", "(showingEncode ? 'E' : 'S')" in js)
    # 轮播只看当前显示那一类的条数
    check("轮播只看当前类别", "const multi = list.length > 1" in js)

    print("\n[2] 宽度：log 吃满剩余空间，左侧数字变宽时自动让位")
    # 用户要"能多宽就多宽，只要不挤到两侧"。左侧数字会从 — 变到
    # 100% / 9999.9 MB/s，宽度是变的，所以左侧按内容自然撑开、log 让位。
    bar = re.search(r"\.now-bar\{[^}]*\}", css)
    check("now-bar 用 flex 弹性", bar and "flex:1" in bar.group(0),
          bar.group(0)[:60] if bar else "")
    check("有 min-width 下限（不至于缩没）",
          bar and "min-width" in bar.group(0))
    # min-width:0 缺了的话内容再长也压不下去，会把左侧数字挤走
    check("now-text 有 min-width:0（否则压不下去）",
          re.search(r"\.now-text\{[^}]*min-width:\s*0", css) is not None)
    # 右侧必须恒靠右：底栏中段吃掉剩余空间后，右侧得自己贴边
    check("右侧用 margin-left:auto 贴右",
          re.search(r"\.shutdown-ctl\{[^}]*margin-left:\s*auto", css) is not None)
    # 不能再用 spacer 撑开（会和 flex:1 打架，右侧位置漂移）
    footer = html[html.find('<footer class="global-bar">'):
                  html.find('</footer>')]
    check("底栏内不再用 spacer 撑位", 'class="spacer"' not in footer)
    # 左侧数字会变宽，但绝不能被 log 挤压 —— 否则「磁盘写」会折成两行
    hg = re.search(r"\.hw-group\{[^}]*\}", css)
    check("左侧 hw-group 不收缩", hg and "flex:none" in hg.group(0),
          hg.group(0)[:60] if hg else "")
    hi = re.search(r"\.hw-item\{[^}]*\}", css)
    check("左侧 hw-item 不收缩", hi and "flex:none" in hi.group(0))
    check("左侧单项不换行", hi and "nowrap" in hi.group(0))
    sd = re.search(r"\.shutdown-ctl\{[^}]*\}", css)
    check("右侧也不收缩", sd and "flex:none" in sd.group(0))

    print("\n[2b] 标签列宽锁定，路径起点不跳")
    # 原来这里是固定 width:70px。实测日语「サンプリング中：」要 128px，
    # 70px 装不下，写死会把日语的标签裁掉。2026-12-13 改成
    # "按当前语言量一次最长标签，设成 min-width，之后只增不减"：
    # 同一语言内切状态不会变宽，路径起点纹丝不动；
    # 换语言时重量一次（那时整页文字本来就在变）。
    # 真正要防的是"同一个语言里打字变化导致路径左右挪"。
    seg = css[css.find(".now-label{"):css.find(".now-label{") + 300]
    check("标签列不写死 width", not re.search(r"[^-]width:\d+px", seg), seg[:120])
    check("标签列有 flex-shrink:0", "flex-shrink:0" in seg, seg[:120])
    check("宽度由 JS 设 min-width", "el.style.minWidth" in js)
    check("量一次就缓存", "nowLabelMin" in js)
    check("换语言时重量", "nowLabelGen += 1" in js)

    print("\n[2c] 底栏文字整体上移 1px")
    # 坑：用 padding-top 会让内容区变矮、中线一起下移，相对偏移不变。
    # 必须 transform 平移。
    check("用 transform 上移", "translateY(-1px)" in css)
    check("不靠 padding-top（那样中线会跟着下移）",
          'padding:1px var(--gutter) 0' not in css)

    print("\n[3] 只显示真在处理的文件")
    # 后端要暴露"全部并发中的文件"，不能只有第一路
    check("engine 暴露 active_files", '"active_files"' in eng)
    active = re.search(r'"active_files":\s*\[(.*?)\]', eng, re.S)
    check("active_files 带 path", bool(active) and "src_path" in active.group(1))
    check("bridge 透传 active_files", '"active_files"' in br)
    check("bridge 透传 sampling_files", '"sampling_files"' in br)
    check("采样取自 scan_current", 'scan_current' in br)
    check("bridge 给出 busy 标志", '"busy"' in br)
    # busy 必须同时算上"跑批"和"扫描/采样"，只有 running 会漏掉采样
    busy = re.search(r'"busy":\s*(.{0,120})', br, re.S)
    check("busy 包含 running", bool(busy) and "running" in busy.group(1))
    check("busy 包含扫描阶段", bool(busy) and "scan_stage" in busy.group(1))

    print("\n[4] 跑马灯：超长才滚，短文本不滚")
    check("JS 有 _fitNowLine", "function _fitNowLine" in js)
    check("按溢出量判断是否滚", "scrollWidth - box.clientWidth" in js)
    check("外层裁剪 + 内层滚动（两层结构）",
          "now-inner" in js and "overflow:hidden" in css and
          re.search(r"\.now-text\s*\{[^}]*overflow:\s*hidden", css) is not None)
    check("内层独立成块才能被平移",
          re.search(r"\.now-text\s+\.now-inner\s*\{[^}]*inline-block", css)
          is not None)
    check("只需 CSS 一段 keyframes", css.count("@keyframes now-marquee") == 1)
    check("位移用变量注入（长度不同走不同距离）",
          "--marquee-dist" in js and "--marquee-dist" in css)
    check("时长也按距离算（长文本不会太快）",
          "--marquee-dur" in js and "dist / 40" in js)

    print("\n[5] 多路 3 秒轮换，单路不轮")
    check("3 秒常量", "NOW_ROTATE_MS = 3000" in js)
    multi = re.search(r"const multi = (.{0,80})", js)
    check("只在多路时轮播", bool(multi) and "length > 1" in multi.group(1))
    check("单路时不设定时器（走 else 分支）", "nowRotateIdx = 0;" in js)
    # 每次快照都调 renderNowBar，不清旧定时器会叠着跑
    check("重建定时器前先清旧的", "if (nowRotateTimer) {" in js)

    print("\n[6] 没任务时隐藏")
    check("busy 为假时隐藏整块", "if (!busy)" in js)
    check("busy 为假但拿不到文件名也收起",
          "if (!list.length)" in js)

    print("\n[7] 多语言")
    for lang in i18n.LANGUAGES:
        enc = i18n.t("hw.now_encoding", lang=lang)
        sam = i18n.t("hw.now_sampling", lang=lang)
        check("%s 压缩标签非空且不是 key" % lang,
              enc and enc != "hw.now_encoding", enc)
        check("%s 采样标签非空且不是 key" % lang,
              sam and sam != "hw.now_sampling", sam)
    # 中文/日文用全角冒号，英文用半角
    check("中文标签用全角冒号", "：" in i18n.t("hw.now_encoding", lang="zh-CN"))
    check("英文标签用半角冒号", ":" in i18n.t("hw.now_encoding", lang="en"))

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

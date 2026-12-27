"""已完成页签的列（2026-12-13 用户要求）。

用户原话：
"已完成界面就不需要勾选、序号了，把这四列的表头和列干掉吧。现在已完成
里面的文件总数显示的应该是实际压缩的数量，这不太准确……已完成的表头
应该是 路径(保持) / 压缩规则(保持) / 文件总数(改成真正的文件总数) /
已压缩(原来叫可压缩) / 已跳过(原已跳过) / 实际节省(保持) / 状态(保持)，
查看报告保持现状没有表头。不过查看报告的按钮从文字改成图标。"

核心 bug：已完成行「文件总数」填的是 done_count（压了几个），
96 个文件的目录显示成 1，看着像只处理了一个。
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
    qjs = io.open(os.path.join(ROOT, "vidslim", "web", "queue.js"),
                  encoding="utf-8").read()
    body = io.open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                   encoding="utf-8").read()
    css = io.open(os.path.join(ROOT, "vidslim", "web", "style.css"),
                  encoding="utf-8").read()

    print("[1] 文件总数改成真正的总数（核心 bug）")
    # 改之前：if (isDone) { filesCell = v.done_count; ... }
    seg = qjs[qjs.find("var filesCell"):qjs.find("var allSkipped")]
    check("文件总数取 file_count", "var filesCell = v.file_count || 0" in seg,
          seg[:60])
    check("已完成不再用 done_count 当文件数",
          "filesCell = v.done_count" not in seg)
    check("已完成用 done_count 当「已压缩」",
          "encodeCell = v.done_count" in seg)
    check("已跳过两页都取 skip_count", seg.count("skipCell = v.skip_count") == 2)

    print("\n[2] 已完成不再显示勾选和序号")
    check("有 .tab-done 类切换", "classList.toggle('tab-done', done)" in qjs)
    check("行内两格按 done 短路", "var pickCells = isDone" in qjs)
    # 两套 grid 模板：去掉 34px(勾选) 和 30px(序号)
    m = css.find(".queue-grid.tab-done .qg-head")
    check("有 tab-done 的列模板", m > 0)
    if m > 0:
        tpl = css[m:m + 400]
        check("列模板不含 34px 勾选列", "34px" not in tpl, tpl[:100])
        check("列模板不含 30px 序号列", "30px minmax" not in tpl, tpl[:100])
        check("操作列收窄到 44px", "44px" in tpl)

    print("\n[3] 表头文案随页签换")
    check("可压缩表头有 id", 'id="qg-col-encode"' in body)
    check("切换时改可压缩表头", "t('web.queue.col_encoded')" in qjs)
    check("切换时改节省表头", "t('web.queue.col_saved_actual')" in qjs)
    # 路径 / 压缩规则 / 文件总数 / 已跳过 / 状态 这几列两页共用，不该有 id
    check("路径表头保持不动", 'data-i18n="web.queue.col_path"' in body)

    print("\n[3b] 表头与行的列数必须一致（2026-12-13 整片错位）")
    # 踩过：只给行换了 9 列模板，表头仍是 11 格、那两格还占着位置，
    # 从「路径」往后全歪。修法是模板 + display:none 两件事一起做。
    head = body[body.find('<div class="qg-head">'):
                body.find('<div id="queue-tbody">')]
    n_head = len(re.findall(r"<div", head)) - 1
    check("表头 12 格（含 2 格待隐藏）", n_head == 12, n_head)
    check("勾选格有定位 class", "q-all-cell" in head)
    check("序号格有定位 class", 'class="c q-order-cell"' in head,
          "少了这个 class 就藏不掉")

    m2 = re.search(r"\.queue-grid\.tab-done \.qg-head,\s*\n"
                   r"\.queue-grid\.tab-done \.queue-row\{\s*\n"
                   r"\s*grid-template-columns:([^;]+);", css)
    check("tab-done 模板存在", bool(m2))
    if m2:
        cols = m2.group(1).split()
        check("模板是 10 列", len(cols) == 10, len(cols))
        check("表头 12-2 = 10 与模板一致", n_head - 2 == len(cols),
              "%d vs %d" % (n_head - 2, len(cols)))
    check("表头两格有 display:none",
          ".queue-grid.tab-done .qg-head > .q-all-cell," in css
          and ".qg-head > .q-order-cell{" in css)
    check("display:none 的规则真的隐藏",
          re.search(r"\.qg-head > \.q-order-cell\{\s*\n?\s*display:none",
                    css) is not None)

    print("\n[4] 查看报告改成图标按钮")
    check("用 btn-icon", 'class="btn-icon q-report"' in qjs)
    check("复用 i-report 图标", 'href="#i-report"' in qjs)
    check("不再渲染文字按钮",
          "esc(t('web.queue.view_report')) + '</button>'" not in qjs)
    # 图标按钮：用户 2026-12-13 明确不要无障碍描述，所以不带 title/aria-label
    btn = qjs[qjs.find("var reportBtn"):qjs.find("var reportBtn") + 300]
    check("不带 title", 'title="' not in btn, btn[:80])
    check("不带 aria-label", 'aria-label=' not in btn, btn[:80])
    check("有 btn-icon 样式", ".btn-icon{" in css)

    print("\n[5] 文案四语言齐全")
    from vidslim import i18n
    for k in ("web.queue.col_encoded", "web.queue.col_encode",
              "web.queue.col_files_all", "web.queue.col_skip",
              "web.queue.col_saved_actual"):
        ok = all(i18n.t(k, lang=lg) not in ("", k) for lg in i18n.LANGUAGES)
        check("%s 四语言" % k, ok,
              i18n.t(k, lang="zh-CN"))
    # 「已压缩」不能和「可压缩」撞词，否则页签切了也看不出区别
    check("已压缩 ≠ 可压缩",
          i18n.t("web.queue.col_encoded", lang="zh-CN")
          != i18n.t("web.queue.col_encode", lang="zh-CN"))

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

"""规则选项：说明写清处理方式、统一【推荐】、补 2K。

2026-12-12 用户提的三点：
1. 选项说明只写了"是什么意思"，没写"实际会怎么处理"（比如比上限大的
   分辨率怎么砍、帧率怎么砍）
2. 只有音频码率有（推荐）字样，其他选项也该有；括号统一成【推荐】
3. 分辨率 1080 直接跳 4K，少了 2K

第 3 点特别注意：**不只是前端加一行** —— 后端 SHORT_SIDE_CHOICES 要有
1440、校验要放行，否则选了保存不上。
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vidslim import i18n, presets  # noqa: E402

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
    print("[1] 2K：后端必须认识 1440（不只是前端加选项）")
    check("SHORT_SIDE_CHOICES 含 1440", 1440 in presets.SHORT_SIDE_CHOICES,
          presets.SHORT_SIDE_CHOICES)
    check("1080 和 2160 之间的空档被补上",
          sorted(presets.SHORT_SIDE_CHOICES) == [0, 480, 720, 1080, 1440, 2160],
          presets.SHORT_SIDE_CHOICES)
    r = presets.Rule(id="t", name="t", short_side=1440)
    check("规则能承载 1440", r.short_side == 1440, r.short_side)

    html = io.open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                   encoding="utf-8").read()
    check("前端下拉有 2K 选项", 'data-value="1440"' in html)
    check("2K 排在 4K 之后、1080p 之前",
          html.find('data-value="2160"') < html.find('data-value="1440"')
          < html.find('data-value="1080"'))

    print("\n[2] 说明必须写清「实际怎么处理」，不能只说是什么")
    # 界面上的 ⓘ 浮层读的是 tip.*，不是 rules.*.hint —— 后者早就不被引用了。
    # 改文案必须改 tip.*，否则界面上一个字都不会变（2026-12-12 踩过）。
    TIPS = ['tip.short_side', 'tip.fps_cap', 'tip.audio_bitrate',
            'tip.audio_channels', 'tip.subtitle', 'tip.vmaf_every',
            'tip.skip_factor', 'tip.min_saving']
    html_all = io.open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                       encoding="utf-8").read()
    for key in TIPS:
        check("界面确实在用 %s" % key, ('data-tip="%s"' % key) in html_all)

    # 分辨率：要讲清"短边判定 + 等比例缩 + 长边对齐 + 没超保持"
    res = i18n.t("tip.short_side", lang="zh-CN")
    check("分辨率说明提到短边判据", "短边" in res, res[:40])
    check("分辨率说明提到等比例缩小", "等比例缩小" in res, res)
    check("分辨率说明提到长边比例", "长边" in res, res)
    check("分辨率说明提到对齐 16", "16" in res, res)
    check("分辨率说明提到不超时保持", "保持原分辨率" in res, res)

    # 帧率：要讲清"不机械裁剪"的原因 + 折算比例 + 不超时保持
    fps = i18n.t("tip.fps_cap", lang="zh-CN")
    check("帧率说明讲清不做机械裁剪", "机械裁剪" in fps, fps)
    check("帧率说明给出折算比例", "1/2" in fps and "1/4" in fps and "1/8" in fps, fps)
    check("帧率说明提到不超时保持", "保持源帧率" in fps, fps)

    check("音频说明提到码率与体积",
          "体积" in i18n.t("tip.audio_bitrate", lang="zh-CN"))
    check("声道说明提到混缩双声道",
          "混缩" in i18n.t("tip.audio_channels", lang="zh-CN"))
    check("字幕说明提到位图被移除",
          "位图" in i18n.t("tip.subtitle", lang="zh-CN"))
    check("抽检说明提到不增加耗时",
          "不额外增加" in i18n.t("tip.vmaf_every", lang="zh-CN"))
    check("预估门槛说明提到跳过编码",
          "跳过编码" in i18n.t("tip.skip_factor", lang="zh-CN"))
    check("实际门槛说明提到保留原始文件",
          "保留原始文件" in i18n.t("tip.min_saving", lang="zh-CN"))

    print("\n[2b] 浮层宽度 224px，文案不宜过长")
    # 浮层不是常驻元素，超出窗口高度会被裁一点点也还能接受，
    # 所以这里只挡"明显失控"的文案（用户 2026-12-12 说超过 8 行也无所谓）。
    LIMIT = 12
    for lang in i18n.LANGUAGES:
        for key in TIPS:
            v = i18n.t(key, lang=lang)
            # 中日文按字符数算（每行约 17），英文按字符/2 折算视觉宽度
            visual = len(v) if lang in ("zh-CN", "zh-TW", "ja") else len(v) / 1.75
            lines = visual / 17
            check("%s %s 不超过 %d 行" % (lang, key, LIMIT), lines <= LIMIT,
                  "约 %.1f 行" % lines)

    print("\n[3] 【推荐】标记：下拉类选项都要有，画质预设不加")
    VAL_KEYS = [
        "rules.fps.30", "rules.audio.192", "rules.channels.stereo",
        "rules.subtitle.embed", "rules.vmaf.20",
        "rules.min_est.13", "rules.min_actual.5",
    ]
    for lang in i18n.LANGUAGES:
        missing = [k for k in VAL_KEYS if "【" not in i18n.t(k, lang=lang)]
        check("%s：7 个下拉选项都有【推荐】" % lang, not missing, missing)

    # 画质是 6 格分段按钮，加推荐会让格子不等宽 —— 用户明确说不加
    check("画质预设不加推荐（分段按钮要保持等宽）",
          "【" not in i18n.t("rules.quality.high", lang="zh-CN"),
          i18n.t("rules.quality.high", lang="zh-CN"))

    print("\n[4] 括号统一成【】而不是（）")
    all_cn = io.open(os.path.join(ROOT, "vidslim", "i18n_strings.py"),
                     encoding="utf-8").read()
    # 选项值里不许再出现（推荐）/（建議）/（推奨）/ (Recommended)
    bad = re.findall(r'"rules\.\w+\.\d+":\s*"[^"]*（(?:推荐|建議|推奨)）', all_cn)
    check("没有残留的（推荐）括号", not bad, bad[:3])
    bad2 = re.findall(r'"rules\.\w+\.\d+":\s*"[^"]*\(Recommended\)', all_cn)
    check("没有残留的 (Recommended)", not bad2, bad2[:3])

    print("\n[5] 四种语言都改了同类内容")
    for lang in i18n.LANGUAGES:
        fps_l = i18n.t("tip.fps_cap", lang=lang)
        res_l = i18n.t("tip.short_side", lang=lang)
        # 2026-12-12 精简后中文约 40~55 字，英文按字符算
        need = 30 if lang in ("zh-CN", "zh-TW", "ja") else 80
        check("%s 帧率说明是完整句" % lang, len(fps_l) > need, len(fps_l))
        check("%s 分辨率说明是完整句" % lang, len(res_l) > need, len(res_l))

    print("\n[6] tkinter 版的孤儿文案已删除")
    # rules.*.hint 是 tkinter 版（2026-12-05 已移除）的字段说明，
    # Web 版改用 tip.*。两套并存会让人改错地方（2026-12-12 踩过）。
    from vidslim import i18n_strings as S
    DEAD = ['rules.resolution.hint', 'rules.fps.hint', 'rules.audio.hint',
            'rules.channels.hint', 'rules.subtitle.hint', 'rules.vmaf.hint',
            'rules.min_est.hint', 'rules.min_actual.hint',
            'rules.quality.hint', 'rules.skip_action.hint']
    for lang_name, d in (('ZH_CN', S.ZH_CN), ('ZH_TW', S.ZH_TW),
                         ('EN', S.EN), ('JA', S.JA)):
        left = [k for k in DEAD if k in d]
        check("%s 已无 rules.*.hint" % lang_name, not left, left)

    print("\n[7] 说明文案里的选项名要和下拉一致")
    # 2026-12-12 用户润色后改成"只讲规则、不复述选项名"，所以这里只检查
    # 说明里**不该再出现**已经废弃的旧选项名。
    audio_tip = i18n.t("tip.audio_bitrate", lang="zh-CN")
    check("音频说明不提「原样复制」（下拉里没有）",
          "原样复制" not in audio_tip, audio_tip)

    ch_tip = i18n.t("tip.audio_channels", lang="zh-CN")
    check("声道说明不写旧的「保持原样」", "保持原样" not in ch_tip, ch_tip)

    sub_tip = i18n.t("tip.subtitle", lang="zh-CN")
    check("字幕说明用「内封」（与界面用词一致）", "内封" in sub_tip, sub_tip)
    check("字幕说明不写旧的「内嵌」选项名", "「内嵌」" not in sub_tip, sub_tip)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

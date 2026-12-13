"""并发推荐值按显卡推算（2026-12-13 用户要求）。

用户原话："但是这个推荐是仅作用于我这台电脑的吧，推荐是不是不要写死比较好"

原来设置页把 "4【推荐】/ 8【推荐】/ 4【推荐】" 直接写死在 HTML 里 ——
那套值是作者在 RTX 4070 Ti + 8 核上标定的。贴给 1660 会互相拖慢，
贴给 4090 又吃不满。改成按本机显卡/CPU 推算，UI 按推算值动态标「推荐」。

推算依据：
· NVENC 是硬件单元，路数由芯片决定，和显存/CPU 无关
· 消费级 GeForce 实际稳态 4~5 路（驱动放宽到 8 路但芯片扛不住）
· 显存：实测 4 路 AV1 占 3.4G、单路 2.0G → 每路增量约 0.4G，不是瓶颈
· ffprobe 是 I/O 等待型，按 CPU 核数给（串行 24.4s → 8 路 1.76s）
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
    from vidslim import gpu, runtime

    print("[1] 引擎数表（2026-10 NVIDIA 官方矩阵）")
    # 引擎数才是编码吞吐的真实上限：同为 Ada 的 4060(1) 和 4090(2) 差一倍，
    # 看 compute_cap（都 8.9）分不出来。
    engines = [
        ("RTX 5090", 3), ("RTX 5080", 2), ("RTX 5070 Ti", 2), ("RTX 5070", 1),
        ("RTX 5060 Ti", 1), ("RTX 5050", 1),
        ("RTX 4090", 2), ("RTX 4080", 2), ("RTX 4070 Ti", 2),
        ("RTX 4070", 1), ("RTX 4060 Ti", 1), ("RTX 4060", 1),
        ("RTX 3090", 1), ("RTX 3060", 1), ("RTX 2060", 1),
        ("GTX 1660", 1), ("GTX 1650", 1),
        # SUPER / Ti SUPER 后缀必须单独核对，否则会被父型号抢走。
        # 2026-12-13 code review 曾报「4070 SUPER 应为 2 引擎」——
        # 查官方规格与多家评测，4070 SUPER 仍是 **1 个**第 8 代 NVENC
        # （只有 4070 Ti / Ti SUPER 是 2 个）。这里钉死，免得有人照着
        # 那份报告把 4070 SUPER 改成 2，反而让并发推荐翻倍、实际跑不动。
        ("RTX 4070 SUPER", 1), ("RTX 4070 Ti SUPER", 2),
        ("RTX 4080 SUPER", 2),
    ]
    for n, want in engines:
        got = gpu.nvenc_engines(n)
        check("%s = %d 引擎" % (n, want), got == want, got)
    check("认不出型号时保守取 1", gpu.nvenc_engines("未知显卡") == 1)
    check("空型号取 1", gpu.nvenc_engines("") == 1)
    # 前缀陷阱：4070 Ti 不能被 4070 抢走
    check("4070 Ti 不误判成 4070", gpu.nvenc_engines("RTX 4070 Ti") == 2,
          gpu.nvenc_engines("RTX 4070 Ti"))
    check("5070 Ti 不误判成 5070", gpu.nvenc_engines("RTX 5070 Ti") == 2,
          gpu.nvenc_engines("RTX 5070 Ti"))

    print("\n[2] 编码路数 = 引擎数 × 2（实测标定）")
    # 每引擎只给 2 路而不是理论饱和值 5：本工具是转码不是纯编码，
    # 还要解码 + 写盘。4070 Ti(2 引擎) 实测 4 路最优、5 路下降。
    for n, eng in (("RTX 5090", 3), ("RTX 4070 Ti", 2), ("RTX 4060", 1)):
        r = gpu.suggest_concurrency(cap=8.9, vram_mb=16384, name=n, hw_vendor="nvidia")
        want = min(eng * gpu._TARGET_ENCODES_PER_ENGINE,
                   gpu._ENGINE_ENCODE_CAP)
        check("%s → %d 路" % (n, want), r["encode"] == want, r["encode"])
    # 这条是本工具的核心标定，写死守着：4070 Ti 必须是 4
    r = gpu.suggest_concurrency(cap=8.9, vram_mb=12288,
                                name="NVIDIA GeForce RTX 4070 Ti",
                                hw_vendor="nvidia")
    check("4070 Ti 推 4 路（作者实测最优）", r["encode"] == 4, r["encode"])

    print("\n[3] 老卡受显存兜底")
    r = gpu.suggest_concurrency(cap=8.9, vram_mb=2048,
                                name="RTX 4090", hw_vendor="nvidia")
    check("4090 但只有 2G 显存 → 降到 2 路", r["encode"] == 2, r["encode"])

    print("\n[4] 软件编码按 CPU 核数给（不是按显卡）")
    # 语义变化（2026-12-13 接入 AMD/Intel 后）：以前是"没有 NVENC 就给保守值"，
    # 现在是"没有可用硬件编码才退软件编码，此时天花板在 CPU"。
    r = gpu.suggest_concurrency(cap=None, vram_mb=0, name="", hw_vendor="sw",
                                cpu_count=16)
    check("16 核 → 4 路", r["encode"] == 4, r["encode"])
    r4 = gpu.suggest_concurrency(cap=None, vram_mb=0, name="", hw_vendor="sw",
                                 cpu_count=4)
    check("4 核 → 2 路", r4["encode"] == 2, r4["encode"])
    check("核多给得多", r["encode"] > r4["encode"],
          (r["encode"], r4["encode"]))
    check("软件编码采样不超过 3", r["sample"] <= 3, r["sample"])

    print("\n[4] 探测并发按 CPU 核数")
    import os as _os
    n = _os.cpu_count() or 4
    r = gpu.suggest_concurrency(cap=8.9, vram_mb=12288, name="", hw_vendor="nvidia")
    if n >= 8:
        check("8 核以上给 8", r["probe"] == 8, r["probe"])
    else:
        check("小机器给得更少", r["probe"] <= 6, r["probe"])

    print("\n[5] default_config 用推算值而不是写死")
    c = runtime.default_config()
    check("三个值都在", all(isinstance(x, int) and x > 0 for x in
                            (c.encode_concurrency, c.probe_concurrency,
                             c.sample_concurrency)),
          (c.encode_concurrency, c.probe_concurrency, c.sample_concurrency))
    src_rt = io.open(os.path.join(ROOT, "vidslim", "runtime.py"),
                     encoding="utf-8").read()
    check("default_config 调 gpu.suggested_defaults",
          "gpu.suggested_defaults()" in src_rt)
    check("保留 config 兜底", "config.CONCURRENCY" in src_rt)

    print("\n[6] HTML 里不再写死「推荐」")
    body = io.open(os.path.join(ROOT, "vidslim", "web", "body.html"),
                   encoding="utf-8").read()
    for key in ("encode_concurrency", "probe_concurrency",
                "sample_concurrency"):
        i = body.find('data-key="%s"' % key)
        # 取到这个下拉自己的 select-menu 结束为止，别读进下一个区块
        j = body.find("</div></div></div>", i)
        seg = body[i:j if j > 0 else i + 700]
        check("%s 不写死推荐" % key,
              "（推荐）" not in seg and "【推荐】" not in seg,
              seg[:80])
        check("%s 选项是纯数字" % key,
              all(re.match(r"^\d+$", v) for v in re.findall(
                  r'data-value="(\d+)"', seg)),
              re.findall(r'data-value="(\d+)"', seg))

    print("\n[6b] 下拉选项与推算值必须对得上（2026-12-13 真踩过）")
    # 事故：推算给 3（30 系/20 系显卡），但下拉只有 8/6/4/2 ——
    # 界面上会出现"推荐了一个选不了的数"。两边必须逐值核对。
    html_opts = {}
    for key, field in (("encode_concurrency", "encode"),
                       ("probe_concurrency", "probe"),
                       ("sample_concurrency", "sample")):
        i = body.find('data-key="%s"' % key)
        j = body.find("</div></div></div>", i)
        vals = sorted(int(v) for v in re.findall(
            r'data-value="(\d+)"', body[i:j]))
        html_opts[field] = vals

    for field in ("encode", "probe", "sample"):
        want = sorted(gpu.CONCURRENCY_CHOICES[field])
        got = html_opts[field]
        check("%s 选项一致" % field, want == got,
              "权威=%s  HTML=%s" % (want, got))
        # 每个推算结果都得能选到
        for cap, vram, label in ((8.9, 12288, "4070Ti"), (8.6, 10240, "3080"),
                                 (7.5, 6144, "2060"), (6.1, 2048, "1050"),
                                 (None, 0, "无卡")):
            r = gpu.suggest_concurrency(cap=cap, vram_mb=vram, name="",
                                        hw_vendor="nvidia")
            check("  %s 建议 %d 在选项里" % (label, r[field]),
                  r[field] in got, "选项=%s" % got)

    print("\n[6c] 2~8 必须连续（用户 2026-12-13 定）")
    # 用户问："无论如何也没有 7？7 确实是不被需要的档咯？"
    # 回答：不是。上一轮只补了推算会用到的 3，7 是疏漏。
    # 现在的规则是 2~8 全部保留，不要为"看起来整齐"搞成偶数档 ——
    # 那样推算给 3 只能向上取 4，凭空多跑一路。
    for field in ("encode", "probe", "sample"):
        c = gpu.CONCURRENCY_CHOICES[field]
        miss = [n for n in range(2, 9) if n not in c]
        check("%s 覆盖 2~8" % field, not miss, "缺 %s" % miss)
        check("%s 不含 1" % field, 1 not in c,
              "1 路等于没有并行，没使用场景")
        check("%s 升序" % field, list(c) == sorted(c), list(c))
    # 探测多留一个 12：ffprobe 不吃 GPU，核多的机器有收益
    check("probe 额外保留 12", 12 in gpu.CONCURRENCY_CHOICES["probe"])

    print("\n[6d] 所有建议值都落在选项集合内（全枚举）")
    for field in ("encode", "probe", "sample"):
        choices = gpu.CONCURRENCY_CHOICES[field]
        bad = [v for v in range(1, 20)
               if gpu._nearest(v, choices) not in choices]
        check("%s _nearest 恒在集合内" % field, not bad, bad)

    print("\n[7] 前端按推算值动态标记")
    brj = io.open(os.path.join(ROOT, "vidslim", "web", "bridge.js"),
                  encoding="utf-8").read()
    check("有 markSuggestedConc", "function markSuggestedConc" in brj)
    check("读 concurrency_suggested", "concurrency_suggested" in brj)
    check("首屏调用", brj.count("markSuggestedConc()") >= 2,
          brj.count("markSuggestedConc()"))
    check("切换语言后重标",
          "applySettingsToUi(LAST_CFG);" in brj
          and "markSuggestedConc();" in brj)
    # 探测不到时不标（标错比如实不标更糟）
    seg = brj[brj.find("function markSuggestedConc"):
              brj.find("function markSuggestedConc") + 2000]
    check("无建议值就不标", "if (want == null) return" in seg)
    # 每次先清旧标记，防止语言切换后叠加
    check("先清旧标记", "removeAttribute('data-suggested')" in seg)

    print("\n[7] AMD / Intel 硬件编码（2026-12 接入后）")
    # 三家的引擎概念不同名但作用相同：NVENC / VCN / MFX。
    # 双引擎型号给 4 路，单引擎给 2 路 —— 与 NVIDIA 同一套换算。
    amd2 = gpu.suggest_concurrency(cap=None, vram_mb=16384,
                                   name="AMD Radeon RX 9070 XT",
                                   hw_vendor="amd", cpu_count=16)
    check("AMD 双引擎 → 4 路", amd2["encode"] == 4, amd2["encode"])
    amd1 = gpu.suggest_concurrency(cap=None, vram_mb=8192,
                                   name="AMD Radeon RX 7600",
                                   hw_vendor="amd", cpu_count=16)
    check("AMD 单引擎 → 2 路", amd1["encode"] == 2, amd1["encode"])
    intel2 = gpu.suggest_concurrency(cap=None, vram_mb=12288,
                                     name="Intel Arc B580",
                                     hw_vendor="intel", cpu_count=16)
    check("Intel 双 MFX → 4 路", intel2["encode"] == 4, intel2["encode"])
    intel1 = gpu.suggest_concurrency(cap=None, vram_mb=0,
                                     name="Intel UHD Graphics",
                                     hw_vendor="intel", cpu_count=16)
    check("Intel 核显单引擎 → 2 路", intel1["encode"] == 2,
          intel1["encode"])
    # 硬件编码和软件编码必须能区分开：前者看引擎，后者看核数
    sw = gpu.suggest_concurrency(cap=None, vram_mb=0, name="",
                                 hw_vendor="sw", cpu_count=16)
    check("硬件编码与软件编码结果不同", amd2 != sw, (amd2, sw))
    check("两家双引擎给出同样的路数", amd2["encode"] == intel2["encode"],
          (amd2["encode"], intel2["encode"]))

    print("\n[8] 编码器候选表已包含三家硬件（这是上面那条的前提）")
    enc_py = io.open(os.path.join(ROOT, "vidslim", "encoder.py"),
                     encoding="utf-8").read()
    i_c = enc_py.find("ENCODER_CANDIDATES = (")
    j_c = enc_py.find("\n)", i_c)
    seg_c = enc_py[i_c:j_c if j_c > 0 else i_c + 800]
    for fam in ("_nvenc", "_amf", "_qsv"):
        check("候选含 %s" % fam, fam in seg_c)
    for sw in ("libsvtav1", "libx265", "libx264"):
        check("候选含软件兜底 %s" % sw, sw in seg_c)
    # 硬件必须是元组（按优先级），不能退化回单个名字
    check("硬件候选是元组", '("av1_nvenc", "av1_amf", "av1_qsv")' in seg_c,
          seg_c[:200])

    print("\n[8b] 编码器能力表：四套参数体系")
    from vidslim import encoder as ENC
    expect = {
        "av1_nvenc": ("nvidia", "-cq"),
        # AMF 的 -qp 在本机 ffmpeg 里不存在、会被静默忽略，
        # 已改为 QVBR（2026-12-13，见 encoder.py 的注释）
        "av1_amf": ("amd", "-qvbr_quality_level"),
        "av1_qsv": ("intel", "-global_quality"),
        "libsvtav1": ("sw", "-crf"),
    }
    for codec, (vendor, flag) in expect.items():
        cap = ENC.ENCODER_CAPS.get(codec)
        check("%s 有声明" % codec, cap is not None)
        if cap:
            check("%s 厂家=%s" % (codec, vendor), cap["vendor"] == vendor,
                  cap["vendor"])
            check("%s 质量参数=%s" % (codec, flag), cap["quality"] == flag,
                  cap["quality"])
    # is_hardware 必须能正确区分三家硬件与软件
    for codec in ("av1_nvenc", "hevc_amf", "av1_qsv"):
        check("%s 判为硬件" % codec, ENC.is_hardware(codec))
    for codec in ("libsvtav1", "libx265", "libx264"):
        check("%s 判为软件" % codec, not ENC.is_hardware(codec))

    print("\n[8c] 速度档换算：以 NVENC p1..p7 为基准")
    # 不换算的直接后果是 ffmpeg 报 Invalid preset，整条命令失败
    for codec, want in (("av1_nvenc", "p4"), ("hevc_amf", "balanced"),
                        ("av1_qsv", "medium"), ("libsvtav1", "8"),
                        ("libx265", "medium")):
        got = ENC._preset_for(codec, "p4")
        check("%s 的 p4 → %s" % (codec, want), got == want, got)
    # SVT-AV1 方向相反：数字越大越快，p1(最快) 应得到大数字
    check("SVT-AV1 方向相反",
          int(ENC._preset_for("libsvtav1", "p1"))
          > int(ENC._preset_for("libsvtav1", "p7")),
          (ENC._preset_for("libsvtav1", "p1"),
           ENC._preset_for("libsvtav1", "p7")))
    # 质量值也要跟着量程映射（SVT-AV1 是 0-63，不是 0-51）
    # SVT-AV1 量程是 0-63，同样 cq=28（NVENC 量程 0-51 的中段）
    # 换算过去应落在 0-63 的中段，而不是原样 28
    sv = int(ENC._quality_value("libsvtav1", 28))
    check("SVT-AV1 按 0-63 量程换算", 30 <= sv <= 40, sv)
    check("NVENC 质量值原样", ENC._quality_value("av1_nvenc", 28) == "28",
          ENC._quality_value("av1_nvenc", 28))

    print("\n[9] suggested_defaults 用实测而非猜")
    gp = io.open(os.path.join(ROOT, "vidslim", "gpu.py"),
                 encoding="utf-8").read()
    seg_d = gp[gp.find("def suggested_defaults"):]
    seg_d = seg_d[:seg_d.find("def ", 10)]
    check("用 detect_hw_vendor 判定厂家", "detect_hw_vendor()" in seg_d)
    check("把厂家传下去", "hw_vendor=" in seg_d)
    # 厂家判定必须靠实测编码器，不是按装了什么卡猜
    seg_v = gp[gp.find("def detect_hw_vendor"):]
    seg_v = seg_v[:seg_v.find("def ", 10)]
    check("厂家判定用 can_encode", "encoder.can_encode" in seg_v)
    for hw in ("av1_nvenc", "av1_amf", "av1_qsv"):
        check("探测含 %s" % hw, hw in seg_v)
    brp = io.open(os.path.join(ROOT, "vidslim", "bridge.py"),
                  encoding="utf-8").read()
    check("settings 返回 concurrency_suggested",
          '"concurrency_suggested"' in brp)
    check("有 _concurrency_suggested", "def _concurrency_suggested" in brp)
    check("有 gpu_label 解释依据", "def _gpu_label" in brp)

    print("\n[11] 说明文案四语言")
    from vidslim import i18n
    for lang in i18n.LANGUAGES:
        v = i18n.t("settings.conc.note", lang=lang)
        check("%s 有文案" % lang, bool(v) and v != "settings.conc.note", v)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

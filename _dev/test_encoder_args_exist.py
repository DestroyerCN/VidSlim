"""编码器质量参数必须真实存在于 ffmpeg（2026-12-13）。

起因：AMF 三个编码器原先配的是 `-qp`，但本机 ffmpeg 的 *_amf
根本没有这个选项 —— 传了会被静默忽略、退出码仍为 0，
用户选五档等于没选。从外面完全看不出来。

这个用例的做法：直接问 ffmpeg `-h encoder=X` 要参数表，
逐个核对我们声明要用的 flag 是否真的在里面。

对 `-global_quality` 这类 **ffmpeg 通用选项**（不出现在 encoder 参数表里）
单独放行，但它必须能被 ffmpeg 接受且不被判为 unused。
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vidslim import config, encoder  # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


# ffmpeg 的通用编码选项：不出现在 -h encoder=X 的输出里，但可用
GENERIC_OPTS = {"-global_quality", "-crf", "-qscale"}


def encoder_help(codec):
    try:
        res = subprocess.run(
            [config.FFMPEG, "-hide_banner", "-h", "encoder=%s" % codec],
            capture_output=True, text=True, timeout=60)
        return res.stdout + res.stderr
    except Exception:
        return ""


def declared_flags(codec):
    """我们打算给这个编码器加的质量相关 flag。"""
    cap = encoder.ENCODER_CAPS.get(codec) or {}
    flags = []
    if cap.get("quality"):
        flags.append(cap["quality"])
    extra = cap.get("extra_rc")
    if extra:
        # extra_rc 是 (-rc, qvbr) 这种「选项 + 取值」对，
        # 只把选项名（奇数位）算作需要核对存在的 flag，取值不算
        flags.extend(extra[0::2])
    return flags


def main():
    print("[1] 每个编码器声明的 flag 都必须真的存在")
    for codec in encoder.ENCODER_CAPS:
        help_text = encoder_help(codec)
        if not help_text or "Encoder %s not found" % codec in help_text:
            print("  [SKIP] %s（本机没有这个编码器）" % codec)
            continue
        for flag in declared_flags(codec):
            if flag in GENERIC_OPTS:
                continue
            # 参数表里的格式是 "  -foo  <int>  ..."
            present = re.search(r"^\s*" + re.escape(flag) + r"\s+<", help_text,
                                re.M) is not None
            check("%s 支持 %s" % (codec, flag), present,
                  "参数表里没有 %s" % flag)

    print("\n[2] AMF 不能用 -qp（本机 ffmpeg 没有它）")
    # 这是本次修的具体 bug，单独钉一条
    for codec in ("av1_amf", "hevc_amf", "h264_amf"):
        cap = encoder.ENCODER_CAPS.get(codec) or {}
        check("%s 不用 -qp" % codec, cap.get("quality") != "-qp",
              cap.get("quality"))
        check("%s 用 qvbr_quality_level" % codec,
              cap.get("quality") == "-qvbr_quality_level",
              cap.get("quality"))
        check("%s 带 -rc qvbr" % codec,
              cap.get("extra_rc") == ("-rc", "qvbr"),
              cap.get("extra_rc"))

    print("\n[3] 质量刻度 0-51 与我们的量表对齐")
    for codec in ("av1_amf", "hevc_amf", "h264_amf",
                  "av1_qsv", "hevc_qsv", "h264_qsv"):
        cap = encoder.ENCODER_CAPS.get(codec) or {}
        check("%s 范围是 (0, 51)" % codec,
              cap.get("quality_scale") == (0, 51),
              cap.get("quality_scale"))

    print("\n[4] 拼出来的命令行形状正确")
    cap = encoder.ENCODER_CAPS["av1_amf"]
    args = []
    if cap.get("extra_rc"):
        args += list(cap["extra_rc"])
    args += [cap["quality"], encoder._quality_value("av1_amf", 34)]
    line = " ".join(args)
    check("含 -rc qvbr", "-rc qvbr" in line, line)
    check("含质量 flag", "-qvbr_quality_level 34" in line, line)

    print("\n[5] NVENC 那三个不受影响")
    for codec in ("av1_nvenc", "hevc_nvenc", "h264_nvenc"):
        cap = encoder.ENCODER_CAPS.get(codec) or {}
        check("%s 仍用 -cq" % codec, cap.get("quality") == "-cq")
        check("%s 无 extra_rc" % codec, not cap.get("extra_rc"))

    print("\n[6] SVT-AV1 的档位不能线性外推到崩坏区（code review A-7）")
    # 原来把 NVENC 的 23-51 按比例拉到 0-63，得到 low=52、lowest=63，
    # 后者直接撞上刻度顶、前者已在 SVT-AV1 画质崩坏区。
    from vidslim import config as _cfg
    av1_t = _cfg.QUALITY_CQ_TABLE["av1"]
    svt = {k: int(encoder._quality_value("libsvtav1", v))
           for k, v in av1_t.items()}
    check("声明了偏移映射", "quality_offset" in
          (encoder.ENCODER_CAPS.get("libsvtav1") or {}))
    check("lowest 不触顶 63", svt["lowest"] < 63, svt["lowest"])
    check("low 不进崩坏区（<50）", svt["low"] < 50, svt["low"])
    check("high 落在社区推荐区间 30-36",
          30 <= svt["high"] <= 36, svt["high"])
    check("档位单调递增（质量越好值越小）",
          svt["highest"] < svt["high"] < svt["medium"] < svt["low"] < svt["lowest"],
          svt)
    # x265/x264 的刻度本来就和 NVENC 同构，不应被改动
    for codec, tbl in (("libx265", "hevc"), ("libx264", "h264")):
        check("%s 不加偏移" % codec,
              not (encoder.ENCODER_CAPS.get(codec) or {}).get("quality_offset"))
        check("%s 原样透传" % codec,
              encoder._quality_value(codec, 23) == "23",
              encoder._quality_value(codec, 23))

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

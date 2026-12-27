"""
模拟各种硬件环境，验证「不支持的编码器不可选」这条逻辑。

为什么需要模拟
--------------
真实环境只有一台（4070 Ti，三种编码器全支持）。但用户可能是 RTX 2060、
可能是 A 卡、可能连独显都没有 —— 那些机器上界面必须把不可用的编码器
变成灰色不可选，而不是让人选完到编码时才失败。

做法：把 gpu.detect() 和 encoder.can_encode() 换成假的，
跑一遍「界面会拿到什么」的完整链路，不改任何真实配置。

用法：python _dev/test_encoder_support.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import encoder, gpu, presets  # noqa: E402

PASS = 0
FAIL = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK ] {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}  {detail}")


def fake_env(hw_ok: dict, sw_ok: dict):
    """
    造一个假环境：hw_ok / sw_ok 是 {编码器名: 能否用}。

    同时替换两处：
      gpu.detect()           —— 显卡型号、算力（影响"自动"的推荐）
      encoder.can_encode()   —— 实际能不能编（ffmpeg 试编的结果）
    两者都要换，因为界面的"可用/不可用"看 can_encode，
    而"推荐 AV1"的文案看 gpu.detect。
    """
    def can_encode(name):
        if name in hw_ok:
            return hw_ok[name]
        return sw_ok.get(name, False)

    encoder.can_encode = can_encode
    encoder._PROBE_CACHE.clear()
    return lambda: None


SCENARIOS = [
    # 名字, gpu 能力, 硬件编码器可用性, 软件编码器可用性, 期望
    ("RTX 4070 Ti（本机）",
     {"av1": True, "hevc": True, "h264": True},
     {"av1_nvenc": True, "hevc_nvenc": True, "h264_nvenc": True},
     {"libsvtav1": True, "libx265": True, "libx264": True},
     {"av1": True, "hevc": True, "h264": True}),

    ("RTX 3060（无 AV1 硬编）",
     {"av1": False, "hevc": True, "h264": True},
     {"av1_nvenc": False, "hevc_nvenc": True, "h264_nvenc": True},
     {"libsvtav1": True, "libx265": True, "libx264": True},
     {"av1": True, "hevc": True, "h264": True}),   # AV1 走软编仍可用

    ("GTX 1050（老卡，H.264 硬编）",
     {"av1": False, "hevc": True, "h264": True},
     {"av1_nvenc": False, "hevc_nvenc": True, "h264_nvenc": True},
     {"libsvtav1": False, "libx265": False, "libx264": True},
     # AV1 没有任何可用实现 → 必须禁用；这点很关键，老卡用户选 AV1
     # 会一路跑到编码才失败
     {"av1": False, "hevc": True, "h264": True}),

    ("只有 H.264 软编（无显卡）",
     {"av1": False, "hevc": False, "h264": False},
     {"av1_nvenc": False, "hevc_nvenc": False, "h264_nvenc": False},
     {"libsvtav1": False, "libx265": False, "libx264": True},
     {"av1": False, "hevc": False, "h264": True}),

    ("只有 AV1 软编（极罕见：只编得出 AV1）",
     {"av1": False, "hevc": False, "h264": False},
     {"av1_nvenc": False, "hevc_nvenc": False, "h264_nvenc": False},
     {"libsvtav1": True, "libx265": False, "libx264": False},
     {"av1": True, "hevc": False, "h264": False}),

    ("什么都不支持（环境损坏）",
     {"av1": False, "hevc": False, "h264": False},
     {"av1_nvenc": False, "hevc_nvenc": False, "h264_nvenc": False},
     {"libsvtav1": False, "libx265": False, "libx264": False},
     {"av1": False, "hevc": False, "h264": False}),
]


def main() -> int:
    real_can = encoder.can_encode
    print("=" * 62)
    print("编码器可用性模拟（不改真实配置）")
    print("=" * 62)

    for name, gpu_cap, hw, sw, expect in SCENARIOS:
        print(f"\n{name}")
        fake_env(hw, sw)
        # 推荐逻辑：gpu 支持 AV1 且能硬编才算推荐
        gpu.detect = lambda gc=gpu_cap: dict(gc, name="模拟显卡", cap=None,
                                             reason="模拟")

        items = encoder.available_encoders()
        got = {i["key"]: i["available"] for i in items}
        for item in items:
            mark = "可选" if item["available"] else "禁用"
            hwtxt = "硬编✓" if item["hw_ok"] else "硬编✗"
            swtxt = "软编✓" if item["sw_ok"] else "软编✗"
            rec = " [推荐]" if item["recommended"] else ""
            print(f"  {item['label']:16} {mark}  {hwtxt} {swtxt}{rec}")

        check("可用性与预期一致", got == expect, f"实际 {got} 预期 {expect}")

        # 不可用的编码器必须解析出空编码器名
        for item in items:
            if not item["available"]:
                codec = encoder.resolve_codec(item["key"], "auto")
                check(f"  {item['key']} 不可用时解析为空",
                      codec == "", f"得到 {codec!r}")

        # 可用的编码器必须解析出真实编码器名
        for item in items:
            if item["available"]:
                codec = encoder.resolve_codec(item["key"], "auto")
                check(f"  {item['key']} 可用时能解析", bool(codec),
                      f"得到 {codec!r}")

        # 软硬解取舍
        if items:
            for item in items:
                if item["hw_ok"]:
                    got_hw = encoder.resolve_codec(item["key"], "auto")
                    check(f"  {item['key']} auto 优先硬件",
                          got_hw == item["hw_codec"], f"得到 {got_hw}")

    # 恢复真实实现
    encoder.can_encode = real_can
    encoder._PROBE_CACHE.clear()

    print()
    print("-" * 62)
    print(f"通过 {PASS} / 失败 {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

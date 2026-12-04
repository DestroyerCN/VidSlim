# -*- coding: utf-8 -*-
"""
等价性验收：用**默认规则**跑出来的方案，必须和改造前（config 写死）逐条一致。

2026-10-25 加规则系统时的硬约束。做法：
  · 分辨率/帧率：拿 testvideo 的真实文件，把"旧逻辑"原样抄一份做参考实现，
    逐文件对比目标宽高、是否缩放、目标帧率
  · 跳过判定：构造一批"源体积 / 预估体积"组合，对比 1.15 系数下的结论
  · 编码参数：直接断言与 config.ENCODER_PROFILES 相同
"""

import os
import sys

sys.path.insert(0, r".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import config, presets, probe, rules, runtime  # noqa: E402

# 默认运行配置：auto → 本机 av1，并发 4/8/4（与改造前完全一致）
RUN = runtime.default_config()
ENC = RUN.resolved_encoder()

PASS = 0
FAIL = 0
VIDEO_DIR = r"./testvideo"


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [失败] {label}" + (f"　{detail}" if detail else ""))


# --------------------------------------------------------------------------
# 参考实现：改造前的逻辑，一字不改地抄过来（只依赖 config）
# --------------------------------------------------------------------------

def ref_resolution(video):
    coded_w, coded_h = video.coded_width, video.coded_height
    dw, dh = video.display_width, video.display_height
    if dw <= 0 or dh <= 0:
        return 0, 0, False
    short = min(dw, dh)
    target = config.TARGET_SHORT_SIDE
    if short <= target:
        tw, th = dw, dh
    else:
        scale = target / short
        if dw >= dh:
            th = target
            tw = int(round(dw * scale) / 16) * 16
        else:
            tw = target
            th = int(round(dh * scale) / 16) * 16
    tw = (tw + 1) // 2 * 2
    th = (th + 1) // 2 * 2
    sar_square = video.sample_aspect == (1, 1)
    changed = (tw, th) != (coded_w, coded_h) or not sar_square
    return tw, th, changed


def ref_fps(video):
    fps = video.fps or 0.0
    avg = video.avg_fps or fps
    was_vfr = False
    if fps > 0 and avg > 0:
        was_vfr = abs(fps - avg) / max(fps, avg) > 0.05
    if fps <= 0:
        return None
    if fps <= config.FPS_CAP + 0.01:
        if was_vfr and avg > 0:
            return rules._normalize_fps(avg)
        return None
    target = fps
    while target > config.FPS_CAP + 0.01:
        target /= 2.0
    return rules._normalize_fps(target)


# --------------------------------------------------------------------------
print("\n[A] 真实素材：分辨率与帧率")
# --------------------------------------------------------------------------

files = []
if os.path.isdir(VIDEO_DIR):
    files = sorted(
        os.path.join(VIDEO_DIR, n) for n in os.listdir(VIDEO_DIR)
        if os.path.splitext(n)[1].lower() in config.VIDEO_EXTS)

if not files:
    check("找到测试素材", False, "testvideo 里没有视频")
else:
    rule = presets.default_rule()
    print(f"  素材 {len(files)} 个，逐个对比（默认规则 vs 改造前逻辑）")
    for path in files:
        info = probe.probe(path)
        name = os.path.basename(path)
        if info.video is None:
            check(f"{name} 可探测", False, info.probe_error)
            continue

        new_res = rules.plan_resolution(info.video, rule)
        old_w, old_h, old_changed = ref_resolution(info.video)
        ok = (new_res.width, new_res.height, new_res.changed) == \
             (old_w, old_h, old_changed)
        check(f"{name} 分辨率一致 ({new_res.width}x{new_res.height})", ok,
              f"旧 {old_w}x{old_h} changed={old_changed}")

        new_fps = rules.plan_fps(info.video, rule)
        old_fps = ref_fps(info.video)
        # None 表示"不动"，两种表示法要归一后再比
        new_val = new_fps.fps if new_fps.changed else None
        ok = (new_val is None and old_fps is None) or \
             (new_val is not None and old_fps is not None
              and abs(new_val - old_fps) < 1e-6)
        check(f"{name} 帧率一致 ({new_val or '不动'})", ok, f"旧 {old_fps}")

# --------------------------------------------------------------------------
print("\n[B] 跳过判定：1.15 系数逐点对比")
# --------------------------------------------------------------------------

rule = presets.default_rule()


class FakeInfo:
    """只需要 size / duration / gb_per_hour 三个字段的替身。"""

    def __init__(self, size: int, duration: float = 3600.0):
        self.size = size
        self.duration = duration
        self.duration_hours = duration / 3600
        self.gb_per_hour = size / (1024 ** 3) / (duration / 3600)


cases = [
    (1000, 900),    # 只省 10% → 应跳过（不到 13%）
    (1000, 870),    # 省 13% → 临界，跳过
    (1000, 800),    # 省 20% → 压
    (1000, 500),    # 省一半 → 压
    (1000, 1100),   # 压完更大 → 跳过
]
for src, est in cases:
    info = FakeInfo(src * 1024 * 1024)
    new = rules.decide_skip(info, est * 1024 * 1024, rule)
    old_skip = (info.size <= est * 1024 * 1024 * config.SKIP_FACTOR)
    check(f"源 {src} / 预估 {est} → {'跳过' if new.skip else '压'}",
          new.skip == old_skip, f"旧逻辑 {old_skip}")

# 采样无结果时必须照常处理（不能因为没预估就跳过）
info = FakeInfo(700 * 1024 * 1024)
check("采样无结果不跳过", rules.decide_skip(info, 0, rule).skip is False)

# --------------------------------------------------------------------------
print("\n[C] 编码参数与音频")
# --------------------------------------------------------------------------

rule = presets.default_rule()
av1 = config.ENCODER_PROFILES["av1"]
check("默认运行配置解析成 av1", ENC == "av1", f"实际 {ENC}")
check("编码器名一致", config.ENCODER_PROFILES[ENC]["codec"] == av1["codec"])
check("CQ 一致", rule.cq(ENC) == av1["cq"], f"实际 {rule.cq(ENC)}")
check("preset 一致", rule.preset == av1["preset"])
check("tune 一致", rule.tune == av1.get("tune"))
check("CQ 参数名一致", config.CQ_PARAM == "-cq")


class FakeAudio:
    def __init__(self, channels):
        self.channels = channels
        self.bit_rate = 192000
        self.is_mono = (channels == 1)
        self.is_multichannel = (channels > 2)

    def should_copy(self):
        return True


class FakeMedia:
    def __init__(self, video, audios):
        self.video = video
        self.audios = audios
        self.size = 1024 ** 3
        self.duration = 3600.0
        self.subtitles = []
        self.cover = None
        self.probe_error = ""
        self.gb_per_hour = 1.0


if files:
    info = probe.probe(files[0])
    if info.video is not None:
        plan = rules.build_plan(info, 0, rule, encoder=ENC)
        check("计划带上了规则", plan.rule is rule)
        check("计划带上了编码器", plan.encoder == ENC, f"实际 {plan.encoder}")
        check("字幕模式来自规则", plan.subtitle_mode == rule.subtitle)
        check("音频码率来自规则", plan.audio_bitrate == rule.audio_bitrate)

# --------------------------------------------------------------------------
print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(1 if FAIL else 0)

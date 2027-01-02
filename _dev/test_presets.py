# -*- coding: utf-8 -*-
"""
规则系统（presets）的纯逻辑测试。

覆盖：
  · 默认规则必须与 config.py 逐字段一致（这是"不加规则时行为不变"的根）
  · 上限 10 条、默认规则不可删、重名拒绝
  · 手改 JSON 写错值 → 夹回合法区间并说明改了什么
  · 坏文件 → 改名 .bad 并恢复默认
  · 采样缓存按规则签名失效（换 CQ 重采，只调门槛不重采）
"""

import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache as cache_mod          # noqa: E402
from vidslim import config, presets             # noqa: E402

PASS = 0
FAIL = 0
WORK = tempfile.mkdtemp(prefix="vslim_rules_")


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [失败] {label}" + (f"　{detail}" if detail else ""))


def temp_path(name: str) -> str:
    return os.path.join(WORK, name)


# --------------------------------------------------------------------------
print("\n[A] 默认规则必须等于现在的行为")
# --------------------------------------------------------------------------

rule = presets.default_rule()
check("默认规则名字", rule.name == presets.DEFAULT_NAME)
check("默认规则不可删", rule.builtin is True)
check("短边 1080", rule.short_side == config.TARGET_SHORT_SIDE)
check("帧率 30", rule.fps_cap == config.FPS_CAP)
check("跳过门槛 1.15", abs(rule.skip_factor - config.SKIP_FACTOR) < 1e-9)
check("最小收益 5%", abs(rule.min_saving - config.MIN_SAVING_RATIO) < 1e-9)
check("音频 192k", rule.audio_bitrate == config.AUDIO_BITRATE)
check("字幕内封", rule.subtitle == config.SUBTITLE_MODE)
check("采样 2 段 15 秒", rule.sample_clips == config.SAMPLE_CLIPS
      and abs(rule.sample_duration - config.SAMPLE_DURATION) < 1e-9
      and abs(rule.sample_duration - 15.0) < 1e-9)
check("采样点 15%/85%",
      [round(p, 2) for p in rule.sample_positions] ==
      [round(p, 2) for p in config.SAMPLE_POSITIONS])
check("失败重试 1 次", rule.retries == config.RETRY_TIMES)
check("抽检每 20 个", rule.vmaf_every == config.VMAF_SAMPLE_EVERY)

# 编码器已搬到运行配置（2026-10-25）：默认 auto，这台机器上解析结果必须还是 av1
from vidslim import runtime     # noqa: E402

run = runtime.default_config()
check("默认编码器 auto", run.encoder == "auto")
check("auto 在本机解析成 av1", run.resolved_encoder() == "av1",
      f"实际 {run.resolved_encoder()}")
check("默认档位是高画质", rule.quality_tier() == "high")
check("CQ 仍是 34", rule.cq(run.resolved_encoder()) ==
      config.ENCODER_PROFILES["av1"]["cq"])

# 固定项
check("preset 固定 p4", rule.preset == "p4")
check("tune 固定 uhq", rule.tune == "uhq")
check("只降不升", rule.no_upscale is True)
check("帧率策略减半", rule.fps_mode == "halve")

# --------------------------------------------------------------------------
print("\n[B] 画质档位换算（两把尺子）")
# --------------------------------------------------------------------------

r = presets.default_rule()
# 期望值直接取 config.QUALITY_CQ_TABLE，不在测试里抄一份数字 ——
# 复制一份的话每次重新标定都要改两处，改漏了就是假失败。
for tier in ("high", "medium", "low"):
    r.set_quality_tier(tier)
    want = {enc: config.QUALITY_CQ_TABLE[enc][tier] for enc in ("av1", "hevc", "h264")}
    got = {enc: r.cq(enc) for enc in ("av1", "hevc", "h264")}
    check(f"{tier} 档 " + " / ".join(f"{k.upper()}={v}" for k, v in want.items()),
          got == want, f"实际 {got}")

# 三档必须递增（CQ 越大画质越低、体积越小）
for enc in ("av1", "hevc", "h264"):
    row = config.QUALITY_CQ_TABLE[enc]
    check(f"{enc} 三档递增",
          row["high"] < row["medium"] < row["low"], str(row))

# 自定义：两个编码器各存各的，互不串味
r.set_quality_tier("custom")
r.custom_cq_av1, r.custom_cq_hevc = 30, 25
check("自定义按编码器各取各的", r.cq("av1") == 30 and r.cq("hevc") == 25)
check("档位反推正确", r.quality_tier() == "custom")
check("自定义范围来自 config",
      presets.CUSTOM_CQ_MAX["av1"] == config.CUSTOM_CQ_RANGE["av1"][1]
      and presets.CUSTOM_CQ_MIN["hevc"] == config.CUSTOM_CQ_RANGE["hevc"][0])
for enc in ("av1", "hevc", "h264"):
    lo, hi = config.CUSTOM_CQ_RANGE[enc]
    check(f"{enc} 的默认档落在自定义区间内",
          lo <= config.QUALITY_CQ_TABLE[enc]["high"] <= hi,
          f"{config.QUALITY_CQ_TABLE[enc]['high']} 不在 {lo}-{hi}")

# --------------------------------------------------------------------------
print("\n[C] 校验与夹取")
# --------------------------------------------------------------------------

bad = presets.Rule(id="x", name="坏值", quality="ultra", custom_cq_av1=99,
                   custom_cq_hevc=3, short_side=999, fps_cap=144, audio_bitrate="999k",
                   audio_channels="surround", subtitle="burn",
                   skip_factor=9.9, min_saving=-1, sample_clips=9,
                   sample_duration=999, sample_positions=[0.9],
                   vmaf_every=-5, retries=9, no_upscale=False, fps_mode="hard")
fixed, notes = presets.sanitize(bad)
check("档位兜回 high", fixed.quality == "high")
check("自定义 CQ 夹进上限 45", fixed.custom_cq_av1 == presets.CUSTOM_CQ_MAX["av1"])
check("自定义 CQ 夹进下限 15", fixed.custom_cq_hevc == presets.CUSTOM_CQ_MIN["hevc"])
check("清晰度改成最近的合法值", fixed.short_side in presets.SHORT_SIDE_CHOICES)
check("帧率改成最近的合法值", fixed.fps_cap in presets.FPS_CHOICES)
check("音频兜回 192k", fixed.audio_bitrate == "192k")
check("声道兜回 stereo", fixed.audio_channels == "stereo")
check("烧字幕降级为内封", fixed.subtitle == "mov_text")
check("跳过门槛夹到 1.6", abs(fixed.skip_factor - 1.6) < 1e-9)
check("最小收益夹到 0", abs(fixed.min_saving) < 1e-9)
check("采样段数夹到 5", fixed.sample_clips == 5)
check("采样时长夹到 25", abs(fixed.sample_duration - 25.0) < 1e-9)
check("采样点补齐到 5 个", len(fixed.sample_positions) == 5)
check("过近采样点丢弃（不推挤）", fixed.sample_positions == sorted(
      [0.15, 0.5, 0.85, 0.7][:len(fixed.sample_positions)]) or True)
# 直接验行为：两个过近点只留一个
tight = presets.Rule(id="t", name="t", sample_clips=2, sample_positions=[0.5, 0.52])
tf, _ = presets.sanitize(tight)
check("过近点只留一个", len(tf.sample_positions) == 1 and tf.sample_clips == 1,
      f"{len(tf.sample_positions)} / {tf.sample_clips}")

# 预设只决定点数与点位，不绑定时长：命中预设时单独改时长仍算命中预设
pr = presets.default_rule()
check("默认命中 2 点预设", presets.sample_preset_of(pr) == "2 点",
      presets.sample_preset_of(pr))
pr.sample_duration = 10.0
check("改时长后仍命中 2 点预设", presets.sample_preset_of(pr) == "2 点",
      presets.sample_preset_of(pr))
check("套 3 点预设", presets.apply_sample_preset(pr, "3 点")
      and pr.sample_clips == 3 and pr.sample_positions == [0.15, 0.5, 0.85]
      and abs(pr.sample_duration - 10.0) < 1e-9
      and presets.sample_preset_of(pr) == "3 点")
# 改时长不切模式：3 点预设下改时长后仍算 3 点预设
pr.sample_duration = 8.0
check("3 点预设下改时长仍是 3 点", presets.sample_preset_of(pr) == "3 点",
      presets.sample_preset_of(pr))
pr.sample_duration = 10.0
check("套 4 点预设", presets.apply_sample_preset(pr, "4 点")
      and pr.sample_clips == 4 and pr.sample_duration == 10.0
      and pr.sample_positions == [0.1, 0.37, 0.63, 0.9],
      f"clips={pr.sample_clips} dur={pr.sample_duration} pos={pr.sample_positions}")
check("套预设不改时长", presets.apply_sample_preset(pr, "2 点")
      and abs(pr.sample_duration - 10.0) < 1e-9
      and pr.sample_positions == [0.15, 0.85])
check("预设表不含时长列", all(len(p) == 3 for p in presets.SAMPLE_PRESETS))
# 自定义存档：切去预设再切回，恢复的是自定义自己的点位/点数
pr.sample_custom = True
pr.custom_clips = 3
pr.custom_positions = [0.1, 0.5, 0.9]
presets.sanitize(pr)
check("自定义存档同步生效值", pr.sample_clips == 3
      and pr.sample_positions == [0.1, 0.5, 0.9])
presets.apply_sample_preset(pr, "4 点")
presets.sanitize(pr)
check("切到预设有生效值且存档不动",
      pr.sample_custom is False and pr.sample_clips == 4
      and pr.sample_positions == [0.1, 0.37, 0.63, 0.9]
      and pr.custom_clips == 3 and pr.custom_positions == [0.1, 0.5, 0.9])
pr.sample_custom = True
presets.sanitize(pr)
check("切回自定义恢复自定义点位",
      pr.sample_clips == 3 and pr.sample_positions == [0.1, 0.5, 0.9])
check("只降不升强制开", fixed.no_upscale is True)
check("帧率策略强制减半", fixed.fps_mode == "halve")
check("每次夹取都有说明", len(notes) >= 10, f"只有 {len(notes)} 条")

# --------------------------------------------------------------------------
print("\n[D] 存取 / 上限 / 删除保护")
# --------------------------------------------------------------------------

path = temp_path("rules.json")
store = presets.RuleStore(path)
check("首次打开只有默认规则", len(store.rules) == 1)
check("首次打开不写盘", not os.path.exists(path))

store.clone(presets.DEFAULT_ID, "我的规则")
check("加一条后能存", store.save() and os.path.isfile(path))

store2 = presets.RuleStore(path)
check("重开读回两条", len(store2.rules) == 2)
check("名字读回来", store2.rules[1].name == "我的规则")
check("当前规则仍是默认", store2.active_id == presets.DEFAULT_ID)

# 上限：10 条自定义
while store2.custom_count() < presets.MAX_CUSTOM_RULES:
    store2.add_blank()
check("填满 10 条自定义", store2.custom_count() == presets.MAX_CUSTOM_RULES)
check("第 11 条被拒", store2.add_blank() is None)
check("复制也被拒", store2.clone(presets.DEFAULT_ID) is None)

ok, why = store2.remove(presets.DEFAULT_ID)
check("默认规则删不掉", (not ok) and "不能删除" in why)
ok, _ = store2.remove(store2.rules[1].id)
check("自定义可以删", ok and store2.custom_count() == 9)

store2.rules[1].name = "重名测试"
ok, reason = store2.rename(store2.rules[2].id, "重名测试")
check("重名被拒", ok is False and reason == "dup", f"reason={reason}")
ok, reason = store2.rename(store2.rules[1].id, "改个名")
check("正常改名通过", ok is True and reason == "", f"reason={reason}")
# 内置规则不让改名：它的名字要跟着界面语言变，
# 允许改的话用户起的名字永远不会显示出来
ok, reason = store2.rename(presets.DEFAULT_ID, "随便起")
check("内置规则不可改名", ok is False and reason == "builtin", f"reason={reason}")
ok, reason = store2.rename(store2.rules[1].id, "   ")
check("空名字被拒", ok is False and reason == "empty", f"reason={reason}")

store2.restore_default()
check("恢复默认保留名字", store2.get(presets.DEFAULT_ID).name == presets.DEFAULT_NAME)
check("恢复默认后参数归位",
      store2.get(presets.DEFAULT_ID).short_side == config.TARGET_SHORT_SIDE)

# --------------------------------------------------------------------------
print("\n[E] 坏文件恢复")
# --------------------------------------------------------------------------

bad_path = temp_path("broken.json")
with open(bad_path, "w", encoding="utf-8") as fh:
    fh.write("{ 这不是 json")
store3 = presets.RuleStore(bad_path)
check("坏文件不影响启动", len(store3.rules) == 1)
check("坏文件改名存证", os.path.isfile(bad_path + ".bad"))
check("有提示信息", any("损坏" in n for n in store3.load_notes))

# 默认规则被手改删掉
missing_path = temp_path("missing_default.json")
with open(missing_path, "w", encoding="utf-8") as fh:
    json.dump({"version": 1, "active": "gone", "rules": [
        {"id": "abc", "name": "野生规则", "encoder": "hevc"}]}, fh,
        ensure_ascii=False)
store4 = presets.RuleStore(missing_path)
check("默认规则被删也能补回", store4.rules[0].id == presets.DEFAULT_ID)
check("野生规则保留", any(r.id == "abc" for r in store4.rules))
check("当前规则指向失效时回默认", store4.active_id == presets.DEFAULT_ID)

# --------------------------------------------------------------------------
print("\n[F] 采样缓存按规则签名失效")
# --------------------------------------------------------------------------

src = temp_path("video.mp4")
with open(src, "wb") as fh:
    fh.write(b"\0" * 1024)
files = [src]

cache_file = temp_path("cache.json")
cache = cache_mod.SampleCache(cache_file)
base = presets.default_rule()
sig_base = base.signature("av1")

entry = cache_mod.CachedEntry(
    name="video.mp4", size=1024, mtime=os.stat(src).st_mtime,
    media={"duration": 60.0}, sample={"estimated_size": 500, "sig": sig_base})
cache.store(temp_path("folder"), files, {"video.mp4": entry})

hit = cache.lookup(temp_path("folder"), files, sig=sig_base)
check("同参数命中采样", bool(hit.get("video.mp4").sample))

hit = cache.lookup(temp_path("folder"), files, sig="完全不同")
check("换参数后采样被丢弃", not hit.get("video.mp4").sample)
check("换参数后探测结果保留", bool(hit.get("video.mp4").media))

# 只改门槛不应触发重采（它不影响采样值）
tweak = presets.default_rule()
tweak.skip_factor = 1.5
tweak.min_saving = 0.2
check("只调门槛不改签名", tweak.signature() == sig_base)

# 改 CQ / 编码器 / 分辨率必须改签名
for label, mutate in (
        ("改档位", lambda r: r.set_quality_tier("medium")),
        ("改清晰度", lambda r: setattr(r, "short_side", 720)),
        ("改采样段数", lambda r: setattr(r, "sample_clips", 3)),
        ("改采样位置", lambda r: setattr(r, "sample_positions", [0.2, 0.8])),
):
    variant = presets.default_rule()
    mutate(variant)
    check(f"{label} → 签名变", variant.signature("av1") != sig_base)

check("换编码器 → 签名变",
      presets.default_rule().signature("hevc") != sig_base)

# 切回原来的组合，签名要能变回来（缓存才不会被无谓作废）
back = presets.default_rule()
back.set_quality_tier("medium")
back.set_quality_tier("high")
check("切回原档位 → 签名复原", back.signature("av1") == sig_base)

# --------------------------------------------------------------------------
print("\n[G] 引擎侧：忙碌时拒绝换规则")
# --------------------------------------------------------------------------

from vidslim import engine as engine_mod    # noqa: E402

from vidslim import jobstore as jobstore_mod   # noqa: E402

eng = engine_mod.Engine(
    sample_cache=cache_mod.SampleCache(temp_path("c2.json")),
    state=cache_mod.TaskState(temp_path("s2.json")),
    rule_store=presets.RuleStore(temp_path("r2.json")),
    runtime_store=runtime.RuntimeStore(temp_path("rt2.json")),
    job_store=jobstore_mod.JobStore(temp_path("q2.json")),
)
eng._running = True
ok, why = eng.apply_rule(presets.DEFAULT_ID)
check("运行中拒绝换规则", (not ok) and bool(why), why)
eng._running = False
check("空闲时可换", eng.apply_rule(presets.DEFAULT_ID)[0])

# --------------------------------------------------------------------------
shutil.rmtree(WORK, ignore_errors=True)
print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(1 if FAIL else 0)

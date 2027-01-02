# -*- coding: utf-8 -*-
"""
运行配置（runtime）的纯逻辑测试。

覆盖：
  · 默认值必须与 config.py 逐字段一致（"不改设置时行为和以前一样"的根）
  · 编码器 auto 在本机解析成 av1（等价性的前提）
  · 读写 / 夹取 / 坏文件恢复 / 恢复默认
  · apply_runtime：只改并发不重扫、换编码器必须重扫、运行中拒绝
  · 改编码器会让采样缓存作废（否则拿旧尺子量新活）
"""

import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache as cache_mod          # noqa: E402
from vidslim import jobstore as jobstore_mod      # noqa: E402
from vidslim import config, engine as engine_mod, presets, runtime  # noqa: E402

PASS = 0
FAIL = 0
WORK = tempfile.mkdtemp(prefix="vslim_runtime_")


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
print("\n[A] 默认值必须等于现在的运行条件")
# --------------------------------------------------------------------------

cfg = runtime.default_config()
check("编码器 auto", cfg.encoder == "auto")
check("编码并发 = config.CONCURRENCY", cfg.encode_concurrency == config.CONCURRENCY)
check("探测并发 = config.PROBE_CONCURRENCY", cfg.probe_concurrency == config.PROBE_CONCURRENCY)
check("采样并发 = config.SAMPLE_CONCURRENCY", cfg.sample_concurrency == config.SAMPLE_CONCURRENCY)
check("优先级 normal", cfg.priority == "normal")
check("auto 在本机解析成 av1", cfg.resolved_encoder() == "av1",
      f"实际 {cfg.resolved_encoder()}")
check("codec 名正确", cfg.codec_name() == config.ENCODER_PROFILES["av1"]["codec"])
check("摘要含编码器与三路并发",
      "AV1" in cfg.summary() and "4/8/4" in cfg.summary(), cfg.summary())

# --------------------------------------------------------------------------
print("\n[B] 三个并发的取值都在实测范围内")
# --------------------------------------------------------------------------

check("编码默认值在可选项里", cfg.encode_concurrency in runtime.ENCODE_CHOICES)
check("探测默认值在可选项里", cfg.probe_concurrency in runtime.PROBE_CHOICES)
check("采样默认值在可选项里", cfg.sample_concurrency in runtime.SAMPLE_CHOICES)
check("编码上限 8", runtime.ENCODE_RANGE[1] == 8)
check("探测上限 16", runtime.PROBE_RANGE[1] == 16)
check("采样上限 8", runtime.SAMPLE_RANGE[1] == 8)

# --------------------------------------------------------------------------
print("\n[C] 读写 / 夹取 / 坏文件")
# --------------------------------------------------------------------------

path = temp_path("runtime.json")
store = runtime.RuntimeStore(path)
check("首次打开用默认值", store.cfg.summary() == runtime.default_config().summary())
check("首次打开不写盘", not os.path.exists(path))

store.cfg.encoder = "hevc"
store.cfg.encode_concurrency = 6
check("保存成功", store.save() and os.path.isfile(path))

store2 = runtime.RuntimeStore(path)
check("重开读回编码器", store2.cfg.encoder == "hevc")
check("重开读回并发", store2.cfg.encode_concurrency == 6)

# 手改 JSON 写超范围
raw = json.load(open(path, encoding="utf-8"))
raw.update(encode_concurrency=99, probe_concurrency=0, sample_concurrency=-3,
           encoder="vp9", priority="realtime")
json.dump(raw, open(path, "w", encoding="utf-8"), ensure_ascii=False)
store3 = runtime.RuntimeStore(path)
check("编码并发夹到 8", store3.cfg.encode_concurrency == 8)
check("探测并发夹到 1", store3.cfg.probe_concurrency == 1)
check("采样并发夹到 1", store3.cfg.sample_concurrency == 1)
check("非法编码器兜回 auto", store3.cfg.encoder == "auto")
check("非法优先级兜回 normal", store3.cfg.priority == "normal")
check("夹取有说明", len(store3.load_notes) >= 1, str(store3.load_notes))

bad = temp_path("broken.json")
open(bad, "w", encoding="utf-8").write("{ 这不是 json")
store4 = runtime.RuntimeStore(bad)
check("坏文件不影响启动", store4.cfg.encoder == "auto")
check("坏文件改名存证", os.path.isfile(bad + ".bad"))
check("坏文件有提示", any("读不出来" in n for n in store4.load_notes))

check("恢复默认值", (lambda s: (s.restore_default(),
                                s.cfg.encode_concurrency == 4)[1])(store4))

# --------------------------------------------------------------------------
print("\n[D] 引擎：apply_runtime 的重扫判断")
# --------------------------------------------------------------------------


def make_engine(tag: str):
    return engine_mod.Engine(
        sample_cache=cache_mod.SampleCache(temp_path(f"c_{tag}.json")),
        state=cache_mod.TaskState(temp_path(f"s_{tag}.json")),
        rule_store=presets.RuleStore(temp_path(f"r_{tag}.json")),
        runtime_store=runtime.RuntimeStore(temp_path(f"rt_{tag}.json")),
        job_store=jobstore_mod.JobStore(temp_path(f"q_{tag}.json")),
    )


eng = make_engine("a")
check("引擎默认编码器是 av1", eng.encoder == "av1")

# 只改并发 → 不重扫
cfg2 = runtime.RuntimeConfig.from_dict(eng.run.to_dict())
cfg2.encode_concurrency = 2
ok, msg, rescan = eng.apply_runtime(cfg2)
check("保存成功", ok, msg)
check("只改并发 → 不重扫", rescan is False)
check("并发已生效", eng.run.encode_concurrency == 2)

# 编码器 2026-11-29 起归压缩规则 —— 改规则里的编码器要触发重扫。
# （以前在 runtime 里，改 runtime.encoder 才重扫；现在那条路径已不存在）
rule = eng.rules.active()
old_enc = rule.encoder
rule.encoder = "hevc" if old_enc != "hevc" else "av1"
eng.rules.save()
check("改规则编码器后引擎编码器跟着变", eng.encoder == rule.encoder,
      f"engine={eng.encoder} rule={rule.encoder}")

# 采样缓存要被作废：先塞一条采样值，换编码器后应该被清空
folder = temp_path("folder")
src = temp_path("v.mp4")
open(src, "wb").write(b"\0" * 2048)
entry = cache_mod.CachedEntry(
    name="v.mp4", size=2048, mtime=os.stat(src).st_mtime,
    media={"duration": 60.0},
    sample={"estimated_size": 900, "sig": presets.default_rule().signature("av1")})
eng.cache.store(folder, [src], {"v.mp4": entry})

# 编码器参与采样指纹：换编码器后旧签名查不到，等于采样作废
sig_hevc = presets.default_rule().signature("hevc")
sig_av1 = presets.default_rule().signature("av1")
check("不同编码器的采样指纹不同", sig_hevc != sig_av1)
# 缓存里那条采样是按 av1 存进去的；换成 hevc 去查就该查不到采样
hit_hevc = eng.cache.lookup(folder, [src], sig=sig_hevc)
check("换编码器后采样不再命中",
      not (hit_hevc.get("v.mp4").sample
           if hit_hevc.get("v.mp4") else {}), "采样还在")
# 用原编码器查仍然命中，说明缓存没被误删
hit_same = eng.cache.lookup(folder, [src], sig=sig_av1)
check("原编码器仍能命中采样",
      bool(hit_same.get("v.mp4") and hit_same["v.mp4"].sample))
check("探测结果保留", bool(hit_same.get("v.mp4") and hit_same["v.mp4"].media))

# 运行中拒绝
eng._running = True
ok, msg, rescan = eng.apply_runtime(runtime.default_config())
check("运行中拒绝改运行配置", (not ok) and bool(msg), msg)
eng._running = False


# --------------------------------------------------------------------------
print("\n[E] 编码器归压缩规则（2026-11-29 起）")
# --------------------------------------------------------------------------

fields = set(presets.Rule.__dataclass_fields__)
check("Rule 有 encoder", "encoder" in fields)
check("Rule 有 encoder_mode", "encoder_mode" in fields)
check("Rule 没有 cq_av1 / cq_hevc", "cq_av1" not in fields and "cq_hevc" not in fields)
check("Rule 有 quality", "quality" in fields)
check("自定义值各存一份", {"custom_cq_av1", "custom_cq_hevc"} <= fields)
check("编码器三选一都有 CQ 表",
      set(presets.ENCODERS) <= set(presets.QUALITY_CQ))

# 老文件里的 encoder 被忽略并提示
notes = []
presets.Rule.from_dict({"id": "x", "name": "老", "encoder": "hevc",
                        "cq_av1": 34, "cq_hevc": 28}, notes)
check("老 encoder 被忽略并提示",
      any("编码器" in n and "忽略" in n for n in notes), str(notes))

# --------------------------------------------------------------------------
# 「完成后关机」不进配置文件：它是一次性授权，不是长期偏好。
# 存下来会跨启动残留，用户开着它手动关了程序，下次启动等于授权被
# 悄悄延续 —— 违背"每次都要用户当下手点"的前提。
_rc = runtime.RuntimeConfig(auto_shutdown=True)
check("to_dict 不写出 auto_shutdown",
      "auto_shutdown" not in _rc.to_dict(), str(_rc.to_dict().keys()))
_rc2 = runtime.RuntimeConfig.from_dict({"auto_shutdown": True, "encoder": "av1"})
check("老文件里的 auto_shutdown 读回来是关", _rc2.auto_shutdown is False)
check("其它字段照常读", _rc2.encoder == "av1", _rc2.encoder)

# --------------------------------------------------------------------------
shutil.rmtree(WORK, ignore_errors=True)
print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(1 if FAIL else 0)

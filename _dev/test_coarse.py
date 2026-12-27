# -*- coding: utf-8 -*-
"""
验证分级采样：粗算筛掉多少采样？判定是否与"全部精采"一致？

对每个文件先跑 2 段精采拿到可信基准，再模拟两种带宽下的分级判定，
对比判定结果是否与全精采一致。
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vidslim import config, probe, rules, sampler  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "logs", "cache.json")
SRC = os.path.join(ROOT, "testvideo")
SKIP_FACTOR = config.SKIP_FACTOR


def verdict(src, pred):
    return "压" if src > pred * SKIP_FACTOR else "跳过"


def main():
    if not os.path.isfile(CACHE):
        print("没有缓存文件 %s —— 先让程序扫一遍 testvideo（或跑完整流程）再回来测。" % CACHE)
        return
    d = json.load(open(CACHE, encoding="utf-8"))
    rec = (d.get("folders") or {}).get(SRC) or {}
    entries = rec.get("entries") or {}

    rows = []
    for name, e in sorted(entries.items()):
        m = e.get("media") or {}
        v = m.get("video") or {}
        if not v or not m.get("duration"):
            continue
        path = os.path.join(SRC, name)
        if not os.path.isfile(path):
            continue

        info = probe.probe(path)
        plan = rules.build_plan(info, estimated_size=0)

        # 可信基准：2 段精采
        r = sampler.sample_file(info, plan)
        if not r.ok:
            continue
        fine_est = r.estimated_size

        coarse_est = rules.coarse_estimate(info)
        saving = ((info.size - coarse_est) / info.size
                  if coarse_est else None)

        rows.append({
            "name": name, "src": info.size, "dur": info.duration,
            "coarse": coarse_est or 0, "fine": fine_est,
            "saving": saving,
            "v_fine": verdict(info.size, fine_est),
            "v_coarse": verdict(info.size, coarse_est) if coarse_est else "?",
        })

    print(f"{'文件':<24}{'源GB':>7}{'粗算':>7}{'精采':>7}"
          f"{'粗算偏差':>9}{'预测省':>8}{'全精采判定':>10}")
    print("-" * 76)
    devs = []
    for r in rows:
        dev = (r["coarse"] - r["fine"]) / r["fine"] * 100
        devs.append(abs(dev))
        sv = f"{r['saving']*100:.0f}%" if r["saving"] is not None else "?"
        print(f"{r['name'][:23]:<24}{r['src']/2**30:>7.2f}"
              f"{r['coarse']/2**30:>7.2f}{r['fine']/2**30:>7.2f}"
              f"{dev:>+8.1f}%{sv:>8}{r['v_fine']:>10}")
    print("-" * 76)
    if not devs:
        # 没有可比的样本（cache.json 里没采样记录，或素材都不在）
        # 直接报清楚原因，不要抛 ZeroDivisionError —— 那看起来像代码坏了
        print("没有可对比的样本：cache.json 里没有采样记录。")
        print("  先让程序扫一遍 testvideo（或跑完整流程）再回来测。")
        return
    print(f"粗算 vs 精采：平均偏差 {sum(devs)/len(devs):.1f}%  最大 {max(devs):.1f}%")

    # ---- 两种带宽下的分级判定 ----
    for band in (0.55, 0.45, 0.35):
        print()
        print(f"=== 带宽 {band:.0%}（粗算预测节省 ≥ {band:.0%} 直接压，"
              f"< 0 直接跳过，中间才精采）===")
        sampled = 0
        diffs = []
        for r in rows:
            sv = r["saving"]
            if sv is None:
                branch, est = "精采", r["fine"]
            elif sv >= band:
                branch, est = "直接压", r["coarse"]
            elif sv < config.COARSE_BAND_LOW:
                branch, est = "直接跳过", r["coarse"]
            else:
                branch, est = "精采", r["fine"]
            if branch == "精采":
                sampled += 1
            v = verdict(r["src"], est)
            if v != r["v_fine"]:
                diffs.append((r["name"], r["v_fine"], v))
        print(f"  需精采 {sampled}/{len(rows)} 个 "
              f"（省掉 {len(rows)-sampled} 个 = {(len(rows)-sampled)/len(rows):.0%} 采样时间）")
        print(f"  判定与全精采不一致：{len(diffs)}/{len(rows)}")
        for name, want, got in diffs:
            print(f"      ⚠ {name[:23]:<24} 应「{want}」→ 判「{got}」")


if __name__ == "__main__":
    main()

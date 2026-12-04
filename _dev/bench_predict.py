# -*- coding: utf-8 -*-
"""
对照实验：不采样、改用"现成数值"推算，误差有多大？

三种方案对比（全部以真实落地产物为标尺）：
  A 采样（现状）：真压 3 段 × 20 秒实测码率
  B 粗算：源码率 × 全组统一压缩系数
  C 细算：源码率 × 分辨率幂律 × 帧率比 × 编码代次系数

关键指标不只是体积误差，而是**判定错误率** ——
因为采样的真正用途是决定"这个文��压不压"。
"""
import json
import os
import statistics
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CACHE = r"./cache.json"
OUT_DIR = r"./testvideo\已处理视频"
SRC_DIR = r"./testvideo"

# 跳过门槛：源 ≤ 预估 × 1.15 就跳过（即至少得省 13% 才值得压）
SKIP_FACTOR = 1.15

# 编码代次系数（相对 H.264 达到同等画质所需码率，越低越先进）
GEN = {"h264": 1.00, "mpeg4": 1.60, "mpeg2video": 2.20, "vc1": 1.45,
       "hevc": 0.72, "av1": 0.52, "vp9": 0.75}
AV1_GEN = GEN["av1"]


def plan_target(w, h, sar, fps, rot):
    """复刻 rules：短边对齐 1080（只降不升）+ 帧率减半封顶 30。"""
    if rot in (90, 270):
        w, h = h, w
    short = min(w, h)
    if short > 1080:
        scale = 1080 / short
        nw = int(w * scale) // 16 * 16
        nh = int(h * scale) // 2 * 2
        w, h = max(16, nw), max(2, nh)
    if fps > 30.5:
        fps = fps / 2
    return w, h, min(fps, 30.0)


def main():
    data = json.load(open(CACHE, encoding="utf-8"))
    rec = (data.get("folders") or {}).get(SRC_DIR) or {}
    entries = rec.get("entries") or {}

    rows = []
    for name, e in sorted(entries.items()):
        m = e.get("media") or {}
        s = e.get("sample") or {}
        v = m.get("video") or {}
        if not v or not m.get("duration"):
            continue
        est = int(s.get("estimated_size") or 0)
        if not est:
            continue

        src_size = m["size"]
        dur = m["duration"]
        fps = v.get("fps") or 0
        codec = (v.get("codec") or "").lower()
        w, h = v["width"], v["height"]
        rot = v.get("rotation") or 0

        # 真实成品
        stem = os.path.splitext(name)[0]
        real_path = os.path.join(OUT_DIR, stem + ".mp4")
        real = os.path.getsize(real_path) if os.path.isfile(real_path) else 0

        tw, th, tfps = plan_target(w, h, None, fps, rot)
        src_pix = w * h * fps
        tgt_pix = tw * th * tfps

        rows.append({
            "name": name, "src_size": src_size, "dur": dur, "real": real,
            "est": est, "codec": codec,
            "w": w, "h": h, "fps": fps, "tw": tw, "th": th, "tfps": tfps,
            "src_br": src_size * 8 / dur,
            "pix_ratio": tgt_pix / src_pix if src_pix else 1.0,
            "gen_src": GEN.get(codec, 1.0),
        })

    if not rows:
        print("没有可用数据")
        return

    # ---- 真实压缩比（用来给 B 方案定系数）----
    ratios = [r["real"] / r["src_size"] for r in rows if r["real"]]
    k_b = statistics.median(ratios)

    # C 方案：源码率 × 像素比^0.75 × (AV1代次/源代次)
    def pred_b(r):
        return r["src_size"] * k_b

    def pred_c(r):
        gen_gain = AV1_GEN / r["gen_src"]
        return r["src_size"] * (r["pix_ratio"] ** 0.75) * gen_gain

    print("=" * 92)
    print("真实成品 vs 三种预测（单位 GB）")
    print("=" * 92)
    print(f"{'文件':<26}{'源':>7}{'真实成品':>9}{'A采样':>8}{'B粗算':>8}"
          f"{'C细算':>8}   {'A误差':>7}{'B误差':>7}{'C误差':>7}")
    print("-" * 92)

    err_a, err_b, err_c = [], [], []
    for r in rows:
        pa, pb, pc = r["est"], pred_b(r), pred_c(r)
        real = r["real"]
        ea = (pa - real) / real * 100 if real else 0
        eb = (pb - real) / real * 100 if real else 0
        ec = (pc - real) / real * 100 if real else 0
        if real:
            err_a.append(abs(ea)); err_b.append(abs(eb)); err_c.append(abs(ec))
        print(f"{r['name'][:25]:<26}{r['src_size']/2**30:>7.2f}"
              f"{real/2**30:>9.2f}{pa/2**30:>8.2f}{pb/2**30:>8.2f}"
              f"{pc/2**30:>8.2f}   {ea:>+6.1f}%{eb:>+7.1f}%{ec:>+7.1f}%")

    print("-" * 92)
    print(f"{'平均绝对误差':<26}{'':>24}{'':>8}"
          f"{statistics.mean(err_a):>7.1f}%{statistics.mean(err_b):>7.1f}%"
          f"{statistics.mean(err_c):>7.1f}%")
    print(f"{'最大误差':<26}{'':>24}{'':>8}"
          f"{max(err_a):>7.1f}%{max(err_b):>7.1f}%{max(err_c):>7.1f}%")

    # ---- 判定错误率：这是真正要命的指标 ----
    print()
    print("=" * 92)
    print(f"判定对照（门槛：预测能省 ≥ {(1-1/SKIP_FACTOR)*100:.0f}% 才压）")
    print("=" * 92)

    def verdict(src, pred):
        return "压" if src > pred * SKIP_FACTOR else "跳过"

    truth = {r["name"]: verdict(r["src_size"], r["real"]) for r in rows}
    wrong = {"A采样": [], "B粗算": [], "C细算": []}
    for r in rows:
        t = truth[r["name"]]
        for tag, p in (("A采样", r["est"]), ("B粗算", pred_b(r)),
                       ("C细算", pred_c(r))):
            if verdict(r["src_size"], p) != t:
                wrong[tag].append((r["name"], t, verdict(r["src_size"], p)))

    print(f"{'真实该怎么做':<26}{'':>10}")
    for r in rows:
        print(f"  {r['name'][:24]:<26} 源 {r['src_size']/2**30:6.2f} GB → "
              f"成品 {r['real']/2**30:6.2f} GB  "
              f"省 {(r['src_size']-r['real'])/r['src_size']*100:5.1f}%  → {truth[r['name']]}")

    print()
    total = len(rows)
    for tag in ("A采样", "B粗算", "C细算"):
        n = len(wrong[tag])
        print(f"{tag} 判错 {n}/{total} 个 ({n/total*100:.0f}%)")
        for name, t, got in wrong[tag]:
            print(f"      └ {name[:24]:<26} 应「{t}」却判「{got}」")


if __name__ == "__main__":
    main()

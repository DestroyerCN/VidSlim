# -*- coding: utf-8 -*-
"""源码率到底能不能预测压后码率？算相关系数 + 找决定性反例。"""
import json
import os
import statistics
import sys

sys.stdout.reconfigure(encoding="utf-8")

CACHE = r"./cache.json"
OUT = r"./testvideo\已处理视频"
SRC = r"./testvideo"

d = json.load(open(CACHE, encoding="utf-8"))
rec = (d.get("folders") or {}).get(SRC) or {}

rows = []
for name, e in sorted(rec.items() if isinstance(rec, dict) and
                      "size" in next(iter(rec.values()), {})
                      else (rec.get("entries") or {}).items()):
    m = e.get("media") or {}
    s = e.get("sample") or {}
    v = m.get("video") or {}
    if not v or not m.get("duration"):
        continue
    est = s.get("estimated_size") or 0
    p = os.path.join(OUT, os.path.splitext(name)[0] + ".mp4")
    if not os.path.isfile(p) or not est:
        continue
    dur = m["duration"]
    rows.append({
        "name": name, "dur": dur,
        "src_br": m["size"] * 8 / dur / 1e6,
        "est_br": est * 8 / dur / 1e6,
        "real_br": os.path.getsize(p) * 8 / dur / 1e6,
        "codec": (v.get("codec") or "").lower(),
        "wh": f"{v['width']}x{v['height']}",
        "ratio": (os.path.getsize(p) * 8 / dur) / (m["size"] * 8 / dur),
    })


def corr(xs, ys):
    mx, my = statistics.mean(xs), statistics.mean(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5
    return num / den if den else 0.0


print(f"{'文件':<24}{'分辨率':>10}{'编码':>7}{'源码率':>8}"
      f"{'采样预估':>9}{'真实压后':>9}{'压缩比':>7}")
print("-" * 78)
for r in rows:
    print(f"{r['name'][:23]:<24}{r['wh']:>10}{r['codec']:>7}"
          f"{r['src_br']:>8.2f}{r['est_br']:>9.2f}{r['real_br']:>9.2f}"
          f"{r['ratio']:>7.2f}")

src = [r["src_br"] for r in rows]
est = [r["est_br"] for r in rows]
real = [r["real_br"] for r in rows]

print("-" * 78)
print(f"源码率   vs 真实压后码率   相关系数 r = {corr(src, real):+.3f}")
print(f"采样预估 vs 真实压后码率   相关系数 r = {corr(est, real):+.3f}")
print()
ratios = [r["ratio"] for r in rows]
print(f"压缩比跨度：{min(ratios):.2f} ~ {max(ratios):.2f}"
      f"   相差 {max(ratios)/min(ratios):.1f} 倍")
print()
print("决定性反例（源码率几乎相同，压后天差地别）：")
for r in rows:
    peers = [x for x in rows if abs(x["src_br"] - r["src_br"]) < 0.4 and x is not r]
    if peers and r["name"] < min(p["name"] for p in peers):
        print(f"  {r['name'][:22]:<24} 源 {r['src_br']:.2f} Mbps → 压后 {r['real_br']:.2f}")
        for p in peers:
            print(f"  {p['name'][:22]:<24} 源 {p['src_br']:.2f} Mbps → 压后 "
                  f"{p['real_br']:.2f}   ← 源码率相同，差 "
                  f"{p['real_br']/r['real_br']:.2f} 倍")

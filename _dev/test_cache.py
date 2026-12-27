# -*- coding: utf-8 -*-
"""验证缓存机制：序列化往返、指纹稳定性、文件变化后的失效。"""

import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import cache, config, probe  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tutil import Result  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(ROOT, "testvideo")
TMP_CACHE = os.path.join(ROOT, "_dev", "_test_cache.json")


def main():
    files = probe.list_videos(SRC_DIR)
    r = Result("test_cache")
    print(f"目录 {SRC_DIR}，共 {len(files)} 个视频\n")

    # --- 1. 指纹稳定性 ---
    fp1 = cache.folder_fingerprint(files)
    fp2 = cache.folder_fingerprint(list(reversed(files)))  # 顺序不应影响
    print(f"1. 指纹稳定性")
    print(f"   正序 {fp1}")
    print(f"   逆序 {fp2}")
    r.ok("指纹与顺序无关", fp1 == fp2, "受顺序影响")
    print()

    # --- 2. 探测结果序列化往返 ---
    print("2. MediaInfo 序列化往返")
    # 取目录里第一个真能探测出视频流的文件 —— 硬编码文件名会因为
    # 测试素材换了一批而整个崩掉（以前写死 "test (10).mkv" 就是这么坏的）
    sample_path = None
    for candidate in files:
        info = probe.probe(candidate)
        if info and info.video:
            sample_path = candidate
            break
    if sample_path is None:
        r.ok("目录里有可探测的视频", False, SRC_DIR)
        return r.finish()
    print(f"  样本：{os.path.basename(sample_path)}")
    orig = probe.probe(sample_path)
    restored = probe.media_from_dict(sample_path, probe.media_to_dict(orig))

    checks = [
        ("时长", f"{orig.duration:.3f}", f"{restored.duration:.3f}"),
        ("视频编码", orig.video.codec, restored.video.codec),
        ("存储尺寸", f"{orig.video.width}x{orig.video.height}",
         f"{restored.video.width}x{restored.video.height}"),
        ("SAR", str(orig.video.sample_aspect), str(restored.video.sample_aspect)),
        ("帧率", f"{orig.video.fps:.5f}", f"{restored.video.fps:.5f}"),
        ("旋转", str(orig.video.rotation), str(restored.video.rotation)),
        ("显示尺寸", f"{orig.video.display_width}x{orig.video.display_height}",
         f"{restored.video.display_width}x{restored.video.display_height}"),
        ("音轨数", str(len(orig.audios)), str(len(restored.audios))),
        ("字幕数", str(len(orig.subtitles)), str(len(restored.subtitles))),
        ("封面", str(orig.has_cover), str(restored.has_cover)),
        ("GB/小时", f"{orig.gb_per_hour:.3f}", f"{restored.gb_per_hour:.3f}"),
    ]
    all_ok = True
    for label, a, b in checks:
        ok = a == b
        all_ok &= ok
        r.ok(f"往返一致：{label}", ok, f"变成 {b}")
    print(f"   {'✓ 往返无损' if all_ok else '✗ 存在差异'}\n")

    # --- 3. 缓存写入 / 命中 / 失效 ---
    print("3. 缓存行为")
    if os.path.exists(TMP_CACHE):
        os.remove(TMP_CACHE)
    c = cache.SampleCache(TMP_CACHE)

    print(f"   空缓存查询 → {len(c.lookup(SRC_DIR, files))} 条（应为 0）")

    entries = {}
    for path in files:
        info = probe.probe(path)
        name = os.path.basename(path)
        entries[name] = cache.CachedEntry(
            name=name,
            size=info.size,
            mtime=os.stat(path).st_mtime,
            media=probe.media_to_dict(info),
            sample={"estimated_size": 12345, "encode_speed": 15.0, "bitrate_bps": 1000.0},
        )
    c.store(SRC_DIR, files, entries)
    c.save()
    print(f"   写入 {len(entries)} 条 → 文件 {os.path.getsize(TMP_CACHE) / 1024:.0f} KB")

    fresh = cache.SampleCache(TMP_CACHE)
    hit = fresh.lookup(SRC_DIR, files)
    print(f"   重新加载后命中 {len(hit)}/{len(files)} 条 "
          f"{'✓' if len(hit) == len(files) else '✗'}")

    if hit:
        name = "test (10).mkv"
        entry = hit.get(name)
        if entry:
            mi = entry.media_info(os.path.join(SRC_DIR, name))
            print(f"   缓存还原 {name}: {mi.video.width}x{mi.video.height} "
                  f"字幕 {len(mi.subtitles)} 条 "
                  f"{'✓' if mi.video.width == 1920 else '✗'}")

    # 指纹匹配
    print(f"   指纹匹配（目录未变）→ "
          f"{'✓ 是' if fresh.fingerprint_matches(SRC_DIR, files) else '✗ 否'}")

    # 模拟目录变化：去掉一个文件
    partial = files[:-1]
    print(f"   指纹匹配（少一个文件）→ "
          f"{'✓ 否（正确失效）' if not fresh.fingerprint_matches(SRC_DIR, partial) else '✗ 仍命中'}")
    print(f"   但逐个查询仍返回 {len(fresh.lookup(SRC_DIR, partial))} 条可用缓存 ✓")

    # 失效操作
    fresh.invalidate(SRC_DIR)
    print(f"   invalidate 后 → {len(fresh.lookup(SRC_DIR, files))} 条（应为 0）")

    os.remove(TMP_CACHE)
    print("\n清理临时缓存文件完成")
    return r.finish()


if __name__ == "__main__":
    sys.exit(main())

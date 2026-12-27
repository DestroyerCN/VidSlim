# -*- coding: utf-8 -*-
"""
输出目录已有成品的复用逻辑验证。

要证明的是这四类东西不会被搞混：
  1. 完整成品        → 直接复用，不采样
  2. .vidslim_tmp_   → 上次中断的半成品，删掉
  3. 截断的正式名文件 → 不复用、也不删，重做时覆盖
  4. state 记着 failed → 不复用（上次没压成，这次重来）

还要证明两条可信度路径都通：
  · 有 state 记录 → 直接信，连探测都不用
  · 没 state 记录（被删了 / 换机器）→ 探测成品比对时长

用法：python _dev/test_reuse.py
"""

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vidslim import cache as cache_mod          # noqa: E402
from vidslim import config, presets, encoder, engine     # noqa: E402
from vidslim.engine import Status               # noqa: E402

PASS, FAIL = 0, 0
FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_dev", "fixtures")


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [通过] {name}" + (f"　{detail}" if detail else ""))
    else:
        FAIL += 1
        print(f"  [失败] {name}　{detail}")


def first_video(suffix=".mp4"):
    for name in sorted(os.listdir(FIXTURES)):
        if name.lower().endswith(suffix) and os.path.isfile(os.path.join(FIXTURES, name)):
            return os.path.join(FIXTURES, name)
    return None


def make_engine(tmp, tag):
    # rule_store 必须传：不传会用真实的 rules.json，测试一跑就把用户配置改了
    # （2026-11-29 真中招：把真实规则的编码器改成了 h264，导致粗算结果变化、
    #  这条测试连带失败，排查了半天才发现是自己污染了配置）
    return engine.Engine(
        sample_cache=cache_mod.SampleCache(os.path.join(tmp, f"cache_{tag}.json")),
        state=cache_mod.TaskState(os.path.join(tmp, f"state_{tag}.json")),
        rule_store=presets.RuleStore(os.path.join(tmp, f"rules_{tag}.json")),
    )


src_video = first_video()
if not src_video:
    print("找不到 fixtures 里的 mp4，无法测试")
    sys.exit(1)

tmp = tempfile.mkdtemp(prefix="vslim_reuse_")
try:
    src_dir = os.path.join(tmp, "剧集")
    out_dir = os.path.join(src_dir, config.OUTPUT_DIR_NAME)
    os.makedirs(src_dir)

    # 两个源文件（同一个视频复制两份，名字不同）
    a_src = os.path.join(src_dir, "第01集.mp4")
    b_src = os.path.join(src_dir, "第02集.mp4")
    shutil.copy2(src_video, a_src)
    shutil.copy2(src_video, b_src)
    src_bytes = os.path.getsize(a_src)

    # ---- 预置一个"上次处理过"的输出目录 ----
    os.makedirs(out_dir, exist_ok=True)
    a_out = os.path.join(out_dir, "第01集.mp4")
    shutil.copy2(src_video, a_out)                      # 完整成品
    b_out = os.path.join(out_dir, "第02集.mp4")
    with open(b_out, "wb") as fh:                       # 截断的残骸（前 30%）
        with open(src_video, "rb") as src:
            fh.write(src.read(int(src_bytes * 0.3)))
    junk = os.path.join(out_dir, encoder.TEMP_PREFIX + "第03集.mp4")
    with open(junk, "wb") as fh:                        # 上次中断的半成品
        fh.write(b"\x00" * 4096)

    print("=" * 70)
    print("A. 没有 state 记录（state.json 被删 / 换机器）→ 靠探测成品判断")
    print("=" * 70)

    eng = make_engine(tmp, "a")
    job = eng.add_folder(src_dir)
    t0 = time.time()
    eng.scan_job(job)
    cost = time.time() - t0

    check("认出输出目录存在", job.has_output)
    check("完整成品被复用", job.reused_count == 1, f"reused={job.reused_count}")
    check("半成品被清掉", job.temp_removed == 1, f"removed={job.temp_removed}")
    check("半成品文件真的没了", not os.path.exists(junk))

    by_name = {os.path.basename(t.src_path): t for t in job.tasks}
    a_task = by_name["第01集.mp4"]
    b_task = by_name["第02集.mp4"]
    check("成品 → 直接完成",
          a_task.status in (Status.DONE, Status.SKIPPED), a_task.status)
    check("成品 → 不进采样", job.sample_count == 1,
          f"只该剩第02集要采样，实际 {job.sample_count}")
    check("成品 → 体积取真实大小", a_task.out_size == os.path.getsize(a_out),
          f"{a_task.out_size} vs {os.path.getsize(a_out)}")
    check("截断残骸 → 不复用，要重做",
          b_task.status == Status.PENDING, b_task.status)
    check("截断残骸 → 没有被删掉（重做时覆盖）", os.path.exists(b_out))
    check("预计压后体积用真实产物大小", job.estimated_size > 0,
          f"{job.estimated_size}")
    print(f"  扫描耗时 {cost:.1f}s（复用让第01集完全没走采样）")

    print()
    print("=" * 70)
    print("B. 有 state 记录 → 直接信，连探测都不跑")
    print("=" * 70)

    eng2 = make_engine(tmp, "b")
    # 记下规则指纹 —— 换参数的成品不能复用（见 2026-12-06 的修复）。
    # 不传签名等于"不知道当时用的什么参数"，会被判为不确定、要求重做。
    _sig2 = eng2.rules.active().signature(eng2.encoder)
    eng2.state.mark_done(a_src, action="encoded", out_path=a_out,
                         src_size=src_bytes, out_size=os.path.getsize(a_out),
                         rule_sig=_sig2)
    eng2.state.mark_done(b_src, action="encoded", out_path=b_out,
                         src_size=src_bytes, out_size=os.path.getsize(b_out),
                         rule_sig=_sig2)
    job2 = eng2.add_folder(src_dir)
    t0 = time.time()
    eng2.scan_job(job2)
    cost2 = time.time() - t0

    check("两个都复用（有记录就不看文件本身）", job2.reused_count == 2,
          f"reused={job2.reused_count}")
    check("完全没跑采样", job2.sample_count == 0, f"sampled={job2.sample_count}")
    check("比 A 快（省掉了探测成品）", cost2 < cost + 0.5, f"{cost2:.1f}s vs {cost:.1f}s")
    by_name2 = {os.path.basename(t.src_path): t for t in job2.tasks}
    check("复用的标记为已完成",
          by_name2["第01集.mp4"].status == Status.DONE,
          by_name2["第01集.mp4"].status)

    print()
    print("=" * 70)
    print("C. state 记着 failed → 这次重来，不能复用")
    print("=" * 70)

    eng3 = make_engine(tmp, "c")
    eng3.state.mark_done(a_src, action="failed", out_path=a_out,
                         src_size=src_bytes, out_size=os.path.getsize(a_out))
    job3 = eng3.add_folder(src_dir)
    eng3.scan_job(job3)
    check("失败记录不复用", job3.reused_count == 0, f"reused={job3.reused_count}")
    by_name3 = {os.path.basename(t.src_path): t for t in job3.tasks}
    # 2026-09-26 改过：以前是"回到未处理、下次自动重压一遍"，
    # 现在失败要跨重启留着（报告里的失败数不能因为重开软件就变 0），
    # 所以恢复成 FAILED 且定格 —— 想再来一次得右键「重试失败项」。
    check("失败记录跨重启留着（不再是未处理）",
          by_name3["第01集.mp4"].status == Status.FAILED,
          by_name3["第01集.mp4"].status)
    check("是终态，不会自动再压一遍",
          by_name3["第01集.mp4"].final is True)

    print()
    print("=" * 70)
    print("D. 没有输出目录时不该有任何复用痕迹")
    print("=" * 70)

    fresh = os.path.join(tmp, "全新目录")
    os.makedirs(fresh)
    shutil.copy2(src_video, os.path.join(fresh, "第01集.mp4"))
    eng4 = make_engine(tmp, "d")
    job4 = eng4.add_folder(fresh)
    eng4.scan_job(job4)
    check("has_output = False", not job4.has_output)
    check("没有复用", job4.reused_count == 0)
    check("resume_hint 为空", job4.resume_hint == "", repr(job4.resume_hint))

    print()
    print("=" * 70)
    print("E. 提示文案（上次做到哪了）")
    print("=" * 70)

    hint = job2.resume_hint
    check("全部完成时说清楚了", "已全部处理完" in hint, hint)
    check("带上了复用数量", "复用" in hint, hint)

    # 造一个"做了一半"的场景：只复用 1 个，另一个没成品
    half = os.path.join(tmp, "做一半")
    os.makedirs(os.path.join(half, config.OUTPUT_DIR_NAME))
    shutil.copy2(src_video, os.path.join(half, "第01集.mp4"))
    shutil.copy2(src_video, os.path.join(half, "第02集.mp4"))
    shutil.copy2(src_video, os.path.join(half, config.OUTPUT_DIR_NAME, "第01集.mp4"))
    eng5 = make_engine(tmp, "e")
    eng5.state.mark_done(os.path.join(half, "第01集.mp4"), action="encoded",
                         out_path=os.path.join(half, config.OUTPUT_DIR_NAME, "第01集.mp4"),
                         src_size=src_bytes, out_size=os.path.getsize(a_out))
    job5 = eng5.add_folder(half)
    eng5.scan_job(job5)
    hint5 = job5.resume_hint
    check("半截时提示处理到几个", "本次继续" in hint5, hint5)
    check("半截时给出进度", "1/2" in hint5, hint5)

    print()
    print("=" * 70)
    print("F. vsOutput 不算子文件夹问题")
    print("=" * 70)

    check("有 vsOutput 的路径不被标橙", not job.has_subdirs,
          f"subdirs={job.subdir_names}")

    print()
    print("=" * 70)
    print("G. 换了规则参数 → 旧成品不能复用（2026-12-06 修复）")
    print("=" * 70)

    # 场景：路径压过一次（用旧规则），这次换了一套参数再来。
    # 修复前会直接拿旧成品体积当预估，于是"降质量"也全被跳过。
    eng6 = make_engine(tmp, "f")
    src6 = os.path.join(tmp, "g")
    out6_dir = os.path.join(src6, config.OUTPUT_DIR_NAME)
    os.makedirs(out6_dir, exist_ok=True)
    src6_file = os.path.join(src6, "第01集.mp4")
    shutil.copy(a_src, src6_file)
    out6_file = os.path.join(out6_dir, "第01集.mp4")
    shutil.copy(a_out, out6_file)

    # 旧规则的签名（用一个和当前不同的）
    old_rule = eng6.rules.active()
    old_sig = old_rule.signature(eng6.encoder) + "-old"
    eng6.state.mark_done(src6_file, action="encoded", out_path=out6_file,
                         src_size=os.path.getsize(src6_file),
                         out_size=os.path.getsize(out6_file),
                         rule_sig=old_sig)
    job6 = eng6.add_folder(src6)
    eng6.scan_job(job6)
    check("参数变了 → 不复用旧成品", job6.reused_count == 0,
          f"reused={job6.reused_count}")

    # 同参数再来一次应该照旧复用
    eng7 = make_engine(tmp, "g")
    src7 = os.path.join(tmp, "h")
    out7_dir = os.path.join(src7, config.OUTPUT_DIR_NAME)
    os.makedirs(out7_dir, exist_ok=True)
    src7_file = os.path.join(src7, "第01集.mp4")
    shutil.copy(a_src, src7_file)
    out7_file = os.path.join(out7_dir, "第01集.mp4")
    shutil.copy(a_out, out7_file)
    same_sig = eng7.rules.active().signature(eng7.encoder)
    eng7.state.mark_done(src7_file, action="encoded", out_path=out7_file,
                         src_size=os.path.getsize(src7_file),
                         out_size=os.path.getsize(out7_file),
                         rule_sig=same_sig)
    job7 = eng7.add_folder(src7)
    eng7.scan_job(job7)
    check("参数没变 → 照旧复用", job7.reused_count == 1,
          f"reused={job7.reused_count}")

finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("=" * 70)
print(f"结果：通过 {PASS}　失败 {FAIL}")
sys.exit(1 if FAIL else 0)

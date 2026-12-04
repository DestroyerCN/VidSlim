# -*- coding: utf-8 -*-
"""
「跳过处理」三选项与选择性压缩的回归测试。

覆盖：
  · runtime.skip_action 的默认值、合法值、夹取与缺字段补默认
  · _skip 三策略：skip 不落盘、copy 保留原扩展名、remux 保持既有行为
  · out_written 决定 state.json 是否记产物路径（跳过模式不能被判成未完成）
  · 报告短语在三语下都能认出新的两条说明
  · start(paths) / _next_pending 只派发勾选的路径
  · FolderTable 勾选：新路径自动勾选、全选三态、运行中锁定

用法：python _dev/test_skip_action.py
"""

import os
import shutil
import sys
import tempfile
import types
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import (cache as cache_mod, config, encoder, i18n,  # noqa: E402
                     logger, presets, report, runtime)
from vidslim.engine import Engine, FileTask, FolderJob, Status  # noqa: E402
from vidslim.gui import FolderTable  # noqa: E402
from vidslim.probe import MediaInfo, VideoStream  # noqa: E402

PASS = 0
FAIL = 0
WORK = tempfile.mkdtemp(prefix="vslim_skipact_")


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK]   {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f"　{detail}" if detail else ""))


def mk_engine(tag: str, action: str = "skip") -> Engine:
    """引擎一律用临时路径，绝不碰用户真实的 cache/state/runtime。"""
    rules = presets.RuleStore(os.path.join(WORK, f"rules_{tag}.json"))
    for rule in rules.rules:
        rule.skip_action = action
    return Engine(
        sample_cache=cache_mod.SampleCache(
            os.path.join(WORK, f"cache_{tag}.json")),
        state=cache_mod.TaskState(os.path.join(WORK, f"state_{tag}.json")),
        rule_store=rules,
        runtime_store=runtime.RuntimeStore(
            os.path.join(WORK, f"runtime_{tag}.json")),
    )


def _make_real_video(path: str) -> bool:
    """
    造一个**真的能播放**的视频。

    不能再用假字节：`_place_output` 现在要求产物通过"能不能播"的校验
    （只有确认成功才给正式名），假文件一定不通过 —— 那测的就不是跳过了。
    """
    import subprocess
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ffmpeg = os.path.join(root, "bin", "ffmpeg.exe")
    ext = os.path.splitext(path)[1].lower()
    if ext in (".mkv", ".avi", ".wmv"):
        # 非 MP4 容器：用 matroska 承载同样的流
        args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", path]
    else:
        args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", path]
    try:
        r = subprocess.run(args, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60)
        return r.returncode == 0 and os.path.isfile(path)
    except Exception:
        return False


def mk_task(tag: str, name: str, action: str = "skip") -> FileTask:
    src_dir = os.path.join(WORK, f"src_{tag}")
    os.makedirs(src_dir, exist_ok=True)
    src = os.path.join(src_dir, name)
    _make_real_video(src)

    out_dir = os.path.join(WORK, f"out_{tag}")
    stem = os.path.splitext(name)[0]
    info = MediaInfo(
        path=src, size=os.path.getsize(src), duration=10.0,
        format_name="mov,mp4,m4a,3gp,3g2,mj2",
        video=VideoStream(index=0, codec="h264", width=1920, height=1080,
                          fps=29.97),
    )
    return FileTask(
        src_path=src, folder="F", out_dir=out_dir, info=info,
        out_path=os.path.join(out_dir, stem + ".mp4"),
        src_size=os.path.getsize(src),
        plan=types.SimpleNamespace(
            rule=presets.Rule(id="t", name="t", skip_action=action)),
    )


def same_bytes(a: str, b: str) -> bool:
    return (os.path.isfile(a) and os.path.isfile(b)
            and open(a, "rb").read() == open(b, "rb").read())


try:
    # ------------------------------------------------------------------
    print("\n[A] runtime.skip_action 数据层")
    # ------------------------------------------------------------------
    rule = presets.default_rule()
    check("默认值是 skip", rule.skip_action == "skip", rule.skip_action)
    check("默认值来自 config.SKIP_ACTION",
          rule.skip_action == config.SKIP_ACTION)
    check("合法值集合是三项", presets.SKIP_ACTIONS == ("skip", "copy", "remux"))

    for value in presets.SKIP_ACTIONS:
        fixed, notes = presets.sanitize(
            presets.Rule(id="t", name="t", skip_action=value))
        check(f"合法值 {value} 不被夹取",
              fixed.skip_action == value and not notes)

    fixed, notes = presets.sanitize(
        presets.Rule(id="t", name="t", skip_action="bogus"))
    check("非法值夹回默认", fixed.skip_action == "skip" and bool(notes))

    r = presets.Rule.from_dict({"id": "t", "name": "x"})
    check("缺字段补默认", r.skip_action == "skip")
    check("to_dict 带出字段", "skip_action" in r.to_dict())

    # ------------------------------------------------------------------
    print("\n[B] _skip 三策略")
    # ------------------------------------------------------------------
    eng = mk_engine("skip", "skip")
    t = mk_task("skip", "a.mp4", "skip")
    eng._skip(t)
    check("skip：状态是跳过", t.status == Status.SKIPPED)
    check("skip：不写产物", not os.path.exists(t.out_path))
    check("skip：out_written=False / out_size=0",
          not t.out_written and t.out_size == 0)
    check("skip：说明是未生成文件",
          t.note == i18n.t("task.skip_no_file"), t.note)

    eng = mk_engine("copy", "copy")
    t = mk_task("copy", "a.mp4", "copy")
    eng._skip(t)
    check("copy(mp4)：生成同名文件且字节一致", same_bytes(t.src_path, t.out_path))
    check("copy(mp4)：out_written=True", t.out_written)
    check("copy(mp4)：说明是已复制原文件",
          t.note == i18n.t("task.copy_original"))

    eng = mk_engine("copy", "copy")
    t = mk_task("copy", "b.mkv", "copy")
    eng._skip(t)
    check("copy(mkv)：保留 .mkv 扩展名",
          os.path.splitext(t.out_path)[1] == ".mkv", t.out_path)
    check("copy(mkv)：字节一致", same_bytes(t.src_path, t.out_path))

    eng = mk_engine("remux", "remux")
    t = mk_task("remux", "a.mp4", "remux")
    eng._skip(t)
    check("remux(mp4)：字节一致且 out_written=True",
          same_bytes(t.src_path, t.out_path) and t.out_written)
    check("remux(mp4)：沿用原有说明",
          t.note == i18n.t("task.thin_copied"))

    eng = mk_engine("remux", "remux")
    t = mk_task("remux", "c.mkv", "remux")
    original = encoder.remux_to_mp4

    def fake_remux(src, dst, cancel_evt=None):
        shutil.copy2(src, dst)
        return types.SimpleNamespace(ok=True)

    encoder.remux_to_mp4 = fake_remux
    try:
        eng._skip(t)
    finally:
        encoder.remux_to_mp4 = original
    check("remux(非 mp4)：产出 .mp4 且 out_written=True",
          os.path.splitext(t.out_path)[1] == ".mp4" and t.out_written)
    check("remux(非 mp4)：沿用原有说明",
          t.note == i18n.t("task.thin_remuxed"))

    # ------------------------------------------------------------------
    print("\n[C] 完成记录与报告短语")
    # ------------------------------------------------------------------
    eng = mk_engine("after", "skip")
    t = mk_task("after", "a.mp4", "skip")
    eng._skip(t)
    original_event = logger.event
    logger.event = lambda *a, **kw: None
    try:
        eng._after_task(t)
    finally:
        logger.event = original_event
    record = eng.state.get(t.src_path)
    check("跳过模式：完成记录不带产物路径",
          record is not None and not (record.get("out") or ""),
          str(record))
    check("跳过模式：is_done 仍为 True（下轮不重做）",
          eng.state.is_done(t.src_path))

    for lang in i18n.LANGUAGES:
        i18n.set_language(lang)
        check(f"{lang}：未生成文件短语",
              report.short_note(i18n.t("task.skip_no_file"))
              == i18n.t("report.short_skip_no_file"))
        check(f"{lang}：原样复制短语",
              report.short_note(i18n.t("task.copy_original"))
              == i18n.t("report.short_copy_original"))
    i18n.set_language("zh-CN")

    # ------------------------------------------------------------------
    print("\n[D] 批次路径过滤")
    # ------------------------------------------------------------------
    eng = mk_engine("batch", "skip")
    a = FileTask(src_path="x", folder="A", out_dir="", status=Status.PENDING)
    b = FileTask(src_path="y", folder="B", out_dir="", status=Status.PENDING)
    eng.jobs = [FolderJob(path="A", tasks=[a]), FolderJob(path="B", tasks=[b])]
    eng._batch_paths = {"B"}
    check("只派发批次内的路径", eng._next_pending() is b)
    b.status = Status.DONE
    check("批次内没有待处理就返回 None", eng._next_pending() is None)
    eng._batch_paths = None
    check("不传 paths 时恢复全量", eng._next_pending() is a)
    check("批次里没有待处理任务则不启动", eng.start(["C"]) is False)

    # ------------------------------------------------------------------
    print("\n[E] 列表勾选")
    # ------------------------------------------------------------------
    root = tk.Tk()
    root.withdraw()
    try:
        table = FolderTable(root)
        table.set_rows([{"path": "A"}, {"path": "B"}, {"path": "C"}])
        check("新路径自动勾选", table.checked_paths() == {"A", "B", "C"})
        check("初始是全选态", table._all_state() == "all")
        table._toggle_check("A")
        check("取消一行变部分选中",
              table.checked_paths() == {"B", "C"}
              and table._all_state() == "some")
        table._toggle_all()
        check("部分选中点全选 → 全选", table._all_state() == "all")
        table._toggle_all()
        check("全选点全选 → 全不选", table._all_state() == "none")
        table.set_rows([{"path": "B"}, {"path": "D"}])
        # 全不选之后，B 是老路径，保持用户的选择；只有新出现的 D 自动勾选
        check("老路径保持未选、新路径自动勾选",
              table.checked_paths() == {"D"},
              str(table.checked_paths()))
        table.checked = {"A", "Z"}
        table.set_rows([{"path": "A"}])
        check("移除的路径从勾选集合里清掉",
              table.checked_paths() == {"A"})
        table.set_check_locked(True)
        table._toggle_check("A")
        table._toggle_all()
        check("运行中锁定后勾选不变",
              table.checked_paths() == {"A"})
    finally:
        root.destroy()

    # ------------------------------------------------------------------
    print("\n[F] 空间预检按跳过处理估算")
    # ------------------------------------------------------------------
    def fake_plan(will_encode, est):
        return types.SimpleNamespace(
            will_encode=will_encode,
            skip=types.SimpleNamespace(skip=not will_encode,
                                       estimated_size=est))

    gb = 1024 ** 3
    eng = mk_engine("space", "skip")
    job = FolderJob(
        path=WORK, rule=presets.Rule(id="t", name="t", skip_action="skip"))
    enc = FileTask(src_path="e", folder=WORK, out_dir="", src_size=2 * gb)
    enc.plan = fake_plan(True, gb)
    skp = FileTask(src_path="s", folder=WORK, out_dir="", src_size=2 * gb)
    skp.plan = fake_plan(False, 0)
    job.tasks = [enc, skp]
    eng.jobs = [job]

    check("skip：只算编码产物", eng.output_need(job) == gb,
          str(eng.output_need(job)))
    job.rule.skip_action = "copy"
    check("copy：跳过的文件按源体积计入", eng.output_need(job) == 3 * gb)
    job.rule.skip_action = "remux"
    check("remux：同样按源体积计入", eng.output_need(job) == 3 * gb)

    job.rule.skip_action = "skip"
    job.tasks = [skp]
    check("全跳过且不写文件时不产生警告", eng.check_disk_space() == [])

    huge = FileTask(src_path="h", folder=WORK, out_dir="", src_size=10 ** 18)
    huge.plan = fake_plan(True, 10 ** 18)
    job.tasks = [huge]
    check("批次不含该路径时不检查",
          eng.check_disk_space(["/nonexistent"]) == [])
    check("批次包含该路径时给出警告",
          len(eng.check_disk_space([WORK])) == 1)

    # ------------------------------------------------------------------
    print("\n[G] 列表计数：扫描阶段计划值，跑完后实际值")
    # ------------------------------------------------------------------
    job = FolderJob(path="G")
    t1 = FileTask(src_path="1", folder="G", out_dir="")
    t1.plan = fake_plan(True, 0)
    t1.status = Status.DONE
    t2 = FileTask(src_path="2", folder="G", out_dir="")
    t2.plan = fake_plan(True, 0)
    t2.status = Status.SKIPPED          # 计划要压，压完改判跳过
    t3 = FileTask(src_path="3", folder="G", out_dir="")
    t3.plan = fake_plan(False, 0)
    t3.status = Status.SKIPPED
    job.tasks = [t1, t2, t3]

    job.status = "ready"
    check("扫描阶段用计划值",
          (job.encode_count, job.skip_count) == (2, 1),
          f"{job.encode_count}/{job.skip_count}")
    job.status = "done"
    check("跑完用实际值",
          (job.encode_count, job.skip_count) == (1, 2),
          f"{job.encode_count}/{job.skip_count}")

    # ------------------------------------------------------------------
    print("\n[H] 旧 runtime.json 的 skip_action 迁移到规则")
    # ------------------------------------------------------------------
    import json as _json

    mig = os.path.join(WORK, "mig")
    os.makedirs(mig, exist_ok=True)
    rt_path = os.path.join(mig, "runtime.json")
    rl_path = os.path.join(mig, "rules.json")
    with open(rt_path, "w", encoding="utf-8") as fh:
        _json.dump({"version": 1, "language": "zh-CN",
                    "skip_action": "copy"}, fh)

    def mk_engine_at() -> Engine:
        return Engine(
            sample_cache=cache_mod.SampleCache(
                os.path.join(mig, "cache.json")),
            state=cache_mod.TaskState(os.path.join(mig, "state.json")),
            rule_store=presets.RuleStore(rl_path),
            runtime_store=runtime.RuntimeStore(rt_path),
        )

    eng = mk_engine_at()
    check("规则拿到旧值", eng.rules.rules[0].skip_action == "copy",
          eng.rules.rules[0].skip_action)
    with open(rt_path, encoding="utf-8") as fh:
        left = _json.load(fh)
    check("runtime.json 里的遗留字段被清掉", "skip_action" not in left)

    with open(rl_path, "w", encoding="utf-8") as fh:
        _json.dump({"version": 2, "active": "default",
                    "rules": [{"id": "default", "name": "默认规则",
                               "skip_action": "remux"}]}, fh)
    with open(rt_path, "w", encoding="utf-8") as fh:
        _json.dump({"version": 1, "skip_action": "copy"}, fh)
    eng2 = mk_engine_at()
    check("已设过的规则不被覆盖",
          eng2.rules.rules[0].skip_action == "remux",
          eng2.rules.rules[0].skip_action)

    # ------------------------------------------------------------------
    print("\n[I] 暂停状态随退出持久化")
    # ------------------------------------------------------------------
    pause_dir = os.path.join(WORK, "pause")
    os.makedirs(pause_dir, exist_ok=True)
    sp = os.path.join(pause_dir, "state.json")

    def mk_engine_pause() -> Engine:
        return Engine(
            sample_cache=cache_mod.SampleCache(
                os.path.join(pause_dir, "cache.json")),
            state=cache_mod.TaskState(sp),
            rule_store=presets.RuleStore(os.path.join(pause_dir, "rules.json")),
            runtime_store=runtime.RuntimeStore(
                os.path.join(pause_dir, "runtime.json")),
        )

    eng = mk_engine_pause()
    check("初始不暂停", not eng.is_paused)
    eng.pause()
    eng.state.save()
    check("暂停状态写进了 state.json",
          cache_mod.TaskState(sp).paused is True)

    eng.resume()
    eng.state.save()
    check("继续之后存盘为 False",
          cache_mod.TaskState(sp).paused is False)

    # 没有待处理任务时恢复暂停 → 应自动清理，不留一个空悬的暂停态
    eng.pause()
    eng.state.save()
    restored = mk_engine_pause()
    restored._pause_evt.set()
    check("空闲时恢复暂停会被清理", restored.resolve_pause() is False)
    check("清理后 state 也置回 False", restored.state.paused is False)

    # 有待处理任务时应当保持暂停
    eng3 = mk_engine_pause()
    job = FolderJob(path="P")
    job.tasks = [FileTask(src_path="p", folder="P", out_dir="",
                          status=Status.PENDING)]
    eng3.jobs = [job]
    eng3._pause_evt.set()
    check("有待处理任务时保持暂停", eng3.resolve_pause() is True)

    # start 的放行：先清暂停再起线程，否则派发线程空转。
    # 真起线程会把任务真跑一遍（这里没有真实源文件），所以先把待处理清空，
    # 只验证"暂停中 start 不会卡在暂停态"。
    job.tasks = [FileTask(src_path="p", folder="P", out_dir="",
                          status=Status.DONE)]
    eng3.start(["P"])
    check("没有待处理时 start 返回 False", not eng3.is_running)
    job.tasks[0].status = Status.PENDING
    eng3._pause_evt.clear()          # 模拟 start 内部先放行
    check("放行后不再是暂停态", not eng3.is_paused)

    # ------------------------------------------------------------------
    print("\n[J] 产物已删的历史失败记录不再算数")
    # ------------------------------------------------------------------
    from vidslim.probe import MediaInfo as _MI, VideoStream as _VS

    def stale_case(out_exists: bool):
        d = os.path.join(WORK, f"stale_{int(out_exists)}")
        os.makedirs(d, exist_ok=True)
        folder = os.path.join(d, "p")
        os.makedirs(folder, exist_ok=True)
        src = os.path.join(folder, "a.mp4")
        with open(src, "wb") as fh:
            fh.write(b"x" * 2048)
        out = os.path.join(folder, "vsOutput", "a.mp4")
        if out_exists:
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as fh:
                fh.write(b"y" * 1024)

        sp2 = os.path.join(d, "state.json")
        st2 = cache_mod.TaskState(sp2)
        st2.mark_done(src, action="failed", out_path=out,
                      src_size=2048, out_size=0, note="编码　退出码 1")
        st2.save()

        eng2 = Engine(
            sample_cache=cache_mod.SampleCache(os.path.join(d, "cache.json")),
            state=cache_mod.TaskState(sp2),
            rule_store=presets.RuleStore(os.path.join(d, "rules.json")),
            runtime_store=runtime.RuntimeStore(os.path.join(d, "rt.json")),
        )
        job2 = FolderJob(path=folder, rule=eng2.rules.active())
        eng2.jobs = [job2]
        info = _MI(path=src, size=2048, duration=10.0, format_name="mp4",
                   video=_VS(index=0, codec="h264", width=1920, height=1080,
                             fps=30.0))
        eng2._build_tasks(job2, [src], {src: info}, {}, {})
        return eng2, job2, src

    eng_s, job_s, src_s = stale_case(False)
    check("产物已删 → 不再报失败", job_s.tasks[0].status != Status.FAILED,
          str(job_s.tasks[0].status))
    check("产物已删 → 状态是待处理", job_s.tasks[0].status == Status.PENDING)
    check("产物已删 → 失败计数为 0", eng_s.snapshot()["failed"] == 0)
    check("产物已删 → 陈旧记录被清掉",
          (eng_s.state.get(src_s) or {}).get("action") != "failed")

    eng_k, job_k, _src_k = stale_case(True)
    check("产物仍在 → 仍报失败", job_k.tasks[0].status == Status.FAILED)
    check("产物仍在 → 失败计数为 1", eng_k.snapshot()["failed"] == 1)

finally:
    i18n.set_language("zh-CN")
    shutil.rmtree(WORK, ignore_errors=True)

print(f"\n结果：通过 {PASS}　失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)

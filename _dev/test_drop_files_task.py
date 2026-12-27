# -*- coding: utf-8 -*-
"""拖拽文件建任务（2026-12-18）。

核心断言：
  · create_files_task 建一条只含这几个文件的 job + 队列任务
  · 扫描只处理这几个（不是整个目录）
  · 同 path 的普通 job 与文件 job 能并存、互不串
  · 校验：非视频 / 跨文件夹 / 不存在 → 拒绝
"""

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import bridge, cache, engine, jobstore, presets, runtime  # noqa: E402

PASS = 0
FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def main():
    import shutil
    tmp = tempfile.mkdtemp(prefix="ftask_")
    # 用 fixtures 里的真视频文件（拷到临时目录，别动原文件）
    FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_dev", "fixtures")
    src = os.path.join(tmp, "src")
    os.makedirs(src, exist_ok=True)
    for n in ("f_rotate90.mp4", "f_cover_mkv.mkv", "f_cover_mp4.mp4"):
        shutil.copy2(os.path.join(FIX, n), os.path.join(src, n))
    # 再造一个别的文件夹（测跨文件夹）
    src2 = os.path.join(tmp, "src2")
    os.makedirs(src2, exist_ok=True)
    shutil.copy2(os.path.join(FIX, "f_rotate90.mp4"),
                 os.path.join(src2, "x.mp4"))

    js = jobstore.JobStore(os.path.join(tmp, "q.json"))
    eng = engine.Engine(
        sample_cache=cache.SampleCache(os.path.join(tmp, "c.json")),
        state=cache.TaskState(os.path.join(tmp, "s.json")),
        rule_store=presets.RuleStore(os.path.join(tmp, "r.json")),
        runtime_store=runtime.RuntimeStore(os.path.join(tmp, "rt.json")),
        job_store=js)
    b = bridge.Bridge(eng)

    f1 = os.path.join(src, "f_rotate90.mp4")
    f2 = os.path.join(src, "f_cover_mkv.mkv")

    print("=" * 56)
    print("① 校验：拒绝非法输入")
    print("=" * 56)
    check("空列表被拒", b.create_files_task([], "default").get("ok") is False)
    check("跨文件夹被拒",
          b.create_files_task([f1, os.path.join(src2, "x.mp4")],
                              "default").get("ok") is False)
    check("不存在的文件被拒",
          b.create_files_task([os.path.join(src, "nope.mp4")],
                              "default").get("ok") is False)

    print()
    print("=" * 56)
    print("② 正常流程：建一条只含这些文件的 job")
    print("=" * 56)
    r = b.create_files_task([f1, f2], "default")
    check("返回 ok", r.get("ok") is True, str(r))
    # 等扫描完成
    for _ in range(180):
        done = any(not getattr(j, "only_files", None) is None and
                   bool(j.only_files) and j.status in ("ready", "done")
                   for j in eng.jobs_snapshot())
        if done:
            break
        time.sleep(0.5)
    time.sleep(1.0)

    jobs = eng.jobs_snapshot()
    fj = next((j for j in jobs if j.only_files), None)
    check("建了带 only_files 的 job", fj is not None,
          str([j.only_files for j in jobs]))
    if fj is not None:
        names = sorted(os.path.basename(t.src_path) for t in fj.tasks)
        check("只含拖入的 2 个文件", len(fj.tasks) == 2, str(names))
        check("目录里第 3 个文件没进来",
              "f_cover_mp4.mp4" not in names, str(names))

    # 队列任务建出来了
    tasks = [t for t in js.tasks if t.only_files]
    check("队列里建了对应任务", len(tasks) == 1,
          str([(t.id, t.only_files) for t in js.tasks]))
    if tasks:
        check("任务带 only_files", set(tasks[0].only_files) == {f1, f2},
              str(tasks[0].only_files))

    print()
    print("=" * 56)
    print("③ 同 path 的普通 job 与文件 job 并存")
    print("=" * 56)
    # 再为同一个文件夹建一个普通 job
    plain = eng.add_folder(src, scan=False)
    check("普通 job 建出来了", plain is not None)
    check("普通 job 的 only_files 为空",
          plain is not None and not plain.only_files)
    check("两条 job 并存（同 path 不同范围）",
          len([j for j in eng.jobs_snapshot()
               if j.path == os.path.abspath(src)]) == 2)

    # 普通 job 扫描时应处理整个目录的 3 个文件
    eng.enqueue_scan([plain])
    for _ in range(180):
        if plain.status in ("ready", "done"):
            break
        time.sleep(0.5)
    time.sleep(0.5)
    check("普通 job 扫到整个目录（3 个）",
          len(plain.tasks) == 3, str(len(plain.tasks)))

    print()
    print("=" * 56)
    print("③b 文件 job 不走 add_folder（不探查子文件夹）")
    print("=" * 56)
    # 区分度：在 src 下造一个子目录，再用 add_files_job 建一个新 job ——
    # 若走了 add_folder，_probe_subdirs 会把子目录名填进 subdir_names
    os.makedirs(os.path.join(src, "subA"), exist_ok=True)
    fj2 = eng.add_files_job([f1])
    check("文件 job 的 subdir_names 为空（未走 add_folder 的探子目录）",
          fj2 is not None and not getattr(fj2, "subdir_names", None),
          str(getattr(fj2, "subdir_names", None) if fj2 else None))
    check("engine 有 add_files_job", hasattr(eng, "add_files_job"))

    print()
    print("=" * 56)
    print("④ handle_drop 分流")
    print("=" * 56)
    # 没接窗口时 _eval_js 什么都不做，但返回值仍是分布的结论
    r1 = b.handle_drop([src])
    check("拖文件夹 → kind=folders", r1.get("kind") == "folders", str(r1))
    r2 = b.handle_drop([f1, f2])
    check("拖视频文件 → kind=files", r2.get("kind") == "files", str(r2))
    nonvideo = os.path.join(src, "note.txt")
    with open(nonvideo, "w", encoding="utf-8") as fh:
        fh.write("x")
    r3 = b.handle_drop([f1, nonvideo])
    check("混了非视频 → 拒绝 not_video", r3.get("kind") == "not_video", str(r3))
    r4 = b.handle_drop([f1, os.path.join(src2, "x.mp4")])
    check("跨文件夹 → 拒绝 multi-folder",
          r4.get("kind") == "multi-folder", str(r4))
    r5 = b.handle_drop([src, f1])
    check("文件夹+文件混拖 → 拒绝 mixed", r5.get("kind") == "mixed", str(r5))
    check("空输入不崩", b.handle_drop([]).get("ok") is False)

    print()
    print("=" * 56)
    print("⑤ drop_files_info 摘要")
    print("=" * 56)
    info = b.drop_files_info([f1, f2])
    check("返回 ok", info.get("ok") is True)
    check("count 正确", info.get("count") == 2, str(info))
    check("有 size", bool(info.get("size")) and info.get("size") != "—",
          str(info.get("size")))
    check("有 duration", bool(info.get("duration")) and info.get("duration") != "—",
          str(info.get("duration")))

    print()
    print("=" * 56)
    print("⑥ 空文件夹 / 整棵树无视频 → probe_subdirs 返回 empty")
    print("=" * 56)
    empty_dir = os.path.join(tmp, "emptyfolder")
    os.makedirs(empty_dir, exist_ok=True)
    r_empty = b.probe_subdirs(empty_dir)
    check("空文件夹 empty=True", r_empty.get("empty") is True, str(r_empty))
    check("空文件夹 needs_pick=False", r_empty.get("needs_pick") is False)

    # 只有非视频（txt）的目录
    txt_dir = os.path.join(tmp, "txtonly")
    os.makedirs(txt_dir, exist_ok=True)
    with open(os.path.join(txt_dir, "readme.txt"), "w", encoding="utf-8") as fh:
        fh.write("hello")
    r_txt = b.probe_subdirs(txt_dir)
    check("只有 txt 的目录 empty=True", r_txt.get("empty") is True, str(r_txt))

    # 子目录里有视频（但根层没有）→ not empty、needs_pick=True（会弹子目录窗）
    sub_dir = os.path.join(tmp, "withsub")
    os.makedirs(os.path.join(sub_dir, "sub1"), exist_ok=True)
    shutil.copy2(os.path.join(FIX, "f_rotate90.mp4"),
                 os.path.join(sub_dir, "sub1", "s.mp4"))
    r_sub = b.probe_subdirs(sub_dir)
    check("子目录有视频 → needs_pick=True", r_sub.get("needs_pick") is True,
          str({k: v for k, v in r_sub.items() if k != "dirs"}))

    # 根层有视频
    r_root = b.probe_subdirs(src)
    check("有视频的目录 empty=False", r_root.get("empty") is False, str(r_root))

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

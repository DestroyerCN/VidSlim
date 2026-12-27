"""输出目录按需创建（2026-12-13 用户要求）。

用户原话："全跳过的任务也创建了 output，虽然没什么问题，但其实没这必要，
因为全跳过（也没复制）了，就没有输出文件，也就不需要输出文件夹，逻辑能不能
改成要输出文件时才去看有没有文件夹，如果有就直接放，如果没有就创建……这样
有问题吗"

**回答：没问题，而且代码本来就是这么设计的**，只是 `_process_one` 入口
多了一句 `makedirs`，把"什么都没干"的任务也建了空文件夹。

安全性的依据（这条测试要守住）：
1. `_write_output` 里在所有 `_place_output` 分支之前有 `makedirs`
2. `_collect_reusable_outputs` 和清理逻辑本来就用 `isdir` 判断，
   容忍目录不存在
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def main():
    src = io.open(os.path.join(ROOT, "vidslim", "engine.py"),
                  encoding="utf-8").read()

    print("[1] _process_one 不在入口建目录")
    body = src[src.find("def _process_one"):
               src.find("def _encode")]
    # 入口那段（docstring 之后到"每个文件都记一笔开始"）不该有可执行 makedirs
    head = body[:body.find("# 每个文件都记一笔开始")]
    code_lines = [ln.strip() for ln in head.splitlines()
                  if ln.strip() and not ln.strip().startswith("#")
                  and not ln.strip().startswith('"""')]
    check("找到 _process_one", bool(body))
    check("入口无 makedirs",
          not any("makedirs(" in ln for ln in code_lines),
          str([l for l in code_lines if "makedirs" in l]))
    check("有说明为什么不建", "全跳过" in head, head[-80:])

    print("\n[2] 编码前一定建目录（安全性核心）")
    # 分两处：首次进入 _process_one，和自动重试分支。
    # 两处都必须在 _encode 之前 —— 漏一处就是编码失败。
    seg_pe = src[src.find("def _process_one"):]
    seg_pe = seg_pe[:seg_pe.find("def _encode")]
    i1 = seg_pe.find("os.makedirs(task.out_dir")
    i2 = seg_pe.find("self._encode(task)")
    check("首次编码前建目录", 0 < i1 < i2, "makedirs=%d encode=%d" % (i1, i2))
    # 重试分支：第二个 _encode 之前也要有 makedirs
    i3 = seg_pe.find("self._encode(task)", i2 + 1)
    if i3 > 0:
        i4 = seg_pe.find("os.makedirs(task.out_dir", i2 + 1)
        check("重试前也建目录", 0 < i4 < i3, "makedirs=%d encode=%d" % (i4, i3))

    print("\n[3] 纯跳过不建目录（用户要的）")
    seg = src[src.find("def _skip"):]
    seg = seg[:seg.find("def ", 10)]
    i_skip = seg.find('if action == "skip"')
    i_mk = seg.find("os.makedirs")
    check("_skip 里有 skip 分支", i_skip > 0)
    check("skip 先 return 再建目录", 0 < i_skip < i_mk,
          "skip=%d makedirs=%d" % (i_skip, i_mk))
    check("skip 不写文件", "task.out_written = False" in
          seg[i_skip:i_skip + 300])
    # copy / remux 是要产出的，那两条路径在建目录之后
    check("copy 在 makedirs 之后", seg.find('action == "copy"') > i_mk)

    print("\n[4] 依赖 out_dir 的地方仍容忍目录不存在")
    # _collect_reusable_outputs
    seg2 = src[src.find("def _collect_reusable_outputs"):]
    seg2 = seg2[:seg2.find("def ", 10)]
    check("扫成品前先 isdir", "os.path.isdir(out_dir)" in seg2,
          "不判断会在目录不存在时抛异常")
    # 清理旧成品那段
    check("清理前也 isdir", src.count("os.path.isdir(out_dir)") >= 2,
          src.count("os.path.isdir(out_dir)"))

    print("\n[5] 空报告容器撑满（同一次的另一件事）")
    css = io.open(os.path.join(ROOT, "vidslim", "web", "style.css"),
                  encoding="utf-8").read()
    app = io.open(os.path.join(ROOT, "vidslim", "web", "app.js"),
                  encoding="utf-8").read()
    check("有 .rlist.is-empty 规则",
          re.search(r"\.rlist\.is-empty\s*\{[^}]*flex:1 1 auto", css) is not None)
    check("空状态时加类", "box.classList.add('is-empty')" in app)
    check("有内容时移除类", "box.classList.remove('is-empty')" in app)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

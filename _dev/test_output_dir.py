# -*- coding: utf-8 -*-
"""
输出位置（源文件夹 / 指定目录）的回归测试。

  1. 默认是 source，和改造前行为一致
  2. custom 时成品落到「指定目录\vsOutput」，不是直接把目录当输出
  3. 指定目录不存在 → 退回 source（否则压缩时全部失败）
  4. 非法 output_mode → 退回 source
  5. failed_dir 跟着 out_dir 走

用法：python _dev/test_output_dir.py
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vidslim import config  # noqa: E402
from vidslim.engine import FolderJob  # noqa: E402
from vidslim.presets import Rule, sanitize  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [OK]   " + name)
    else:
        FAIL += 1
        print("  [FAIL] " + name + "  " + str(detail))


def main():
    tmp = tempfile.mkdtemp(prefix="vidslim_out_")
    src_dir = os.path.join(tmp, "src")
    out_base = os.path.join(tmp, "chosen")
    os.makedirs(src_dir)
    os.makedirs(out_base)

    try:
        print("[1] 默认：输出到源文件夹（改造前行为）")
        r = Rule(id="r1", name="默认")
        check("output_mode 默认 source", r.output_mode == "source", r.output_mode)
        check("output_dir 默认空", r.output_dir == "", repr(r.output_dir))
        job = FolderJob(path=src_dir, rule=r)
        check("成品目录 = 源\\vsOutput",
              job.out_dir == os.path.join(src_dir, config.OUTPUT_DIR_NAME),
              job.out_dir)
        check("失败目录在成品目录下",
              job.failed_dir.startswith(job.out_dir), job.failed_dir)

        print("\n[2] 指定目录：成品落到「指定目录\\vsOutput」")
        r2 = Rule(id="r2", name="指定", output_mode="custom",
                  output_dir=out_base)
        job2 = FolderJob(path=src_dir, rule=r2)
        expect = os.path.join(out_base, config.OUTPUT_DIR_NAME)
        check("成品目录 = 所选目录\\vsOutput", job2.out_dir == expect,
              job2.out_dir)
        check("没有直接把所选目录当输出（多了一层 vsOutput）",
              job2.out_dir != out_base, job2.out_dir)
        check("源文件夹不受影响",
              job2.out_dir != os.path.join(src_dir, config.OUTPUT_DIR_NAME),
              job2.out_dir)

        print("\n[3] 指定目录但没选过目录 → 用软件安装目录兜底")
        r3 = Rule(id="r3", name="空", output_mode="custom", output_dir="")
        fixed, notes = sanitize(r3)
        check("仍是 custom（不回退）", fixed.output_mode == "custom",
              fixed.output_mode)
        check("目录保持为空（表示用默认）", fixed.output_dir == "",
              repr(fixed.output_dir))
        job3 = FolderJob(path=src_dir, rule=fixed)
        expect3 = os.path.join(config.APP_DIR, config.OUTPUT_DIR_NAME)
        check("落点 = 安装目录\\vsOutput", job3.out_dir == expect3, job3.out_dir)

        print("\n[3b] 指定的目录不存在 → 退回 source")
        r3b = Rule(id="r3b", name="坏", output_mode="custom",
                   output_dir=os.path.join(tmp, "does_not_exist"))
        fixed3b, notes3b = sanitize(r3b)
        check("退回 source", fixed3b.output_mode == "source",
              fixed3b.output_mode)
        check("目录被清空", fixed3b.output_dir == "", repr(fixed3b.output_dir))
        check("有提示说明", bool(notes3b), notes3b)

        print("\n[4] 非法 output_mode → source")
        r4 = Rule(id="r4", name="怪", output_mode="elsewhere")
        fixed4, notes4 = sanitize(r4)
        check("非法值回退 source", fixed4.output_mode == "source",
              fixed4.output_mode)

        print("\n[5] source 模式会把残留的 output_dir 清掉")
        r5 = Rule(id="r5", name="残留", output_mode="source",
                  output_dir=out_base)
        fixed5, _ = sanitize(r5)
        check("source 模式下 output_dir 为空", fixed5.output_dir == "",
              repr(fixed5.output_dir))

        print("\n[6] 没有绑定规则时按源文件夹")
        job6 = FolderJob(path=src_dir)
        check("按源文件夹",
              job6.out_dir == os.path.join(src_dir, config.OUTPUT_DIR_NAME),
              job6.out_dir)

        print("\n[7] 每条规则各存一份，互不影响")
        ra = Rule(id="a", name="A", output_mode="custom", output_dir=out_base)
        rb = Rule(id="b", name="B")
        check("A 用了指定目录",
              FolderJob(path=src_dir, rule=ra).out_dir
              == os.path.join(out_base, config.OUTPUT_DIR_NAME))
        check("B 仍是源文件夹",
              FolderJob(path=src_dir, rule=rb).out_dir
              == os.path.join(src_dir, config.OUTPUT_DIR_NAME))

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

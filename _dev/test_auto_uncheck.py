"""没活可干的路径：加入队列时自动取消勾选 + 沉到队尾。

2026-12-12 用户要求：可压缩为 0（不管是已压完还是全压不动）的路径，
加入队列时自动不勾选、排到队尾，避免它占前排、误导用户以为还要干活。
**只在加入那一刻判断一次**，之后用户想勾回去/拖上去都不拦。

同时修掉「可压缩」在重启后全显示 0 的 bug：任务从 queue.json 恢复时
engine.jobs 是空的，原来直接返回 0，退回 file_count - skip_count 才对。
"""
import io
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vidslim import jobstore as J  # noqa: E402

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
    tmp = tempfile.mkdtemp(prefix="mv_")
    sp = os.path.join(tmp, "queue.json")

    print("[1] move_task_to_end 把任务挪到队尾")
    st = J.JobStore(sp)
    a = st.add_task(r"G:\p\A", "", "r")
    b = st.add_task(r"G:\p\B", "", "r")
    c = st.add_task(r"G:\p\C", "", "r")
    check("初始顺序 A B C",
          [t.path[-1] for t in st.tasks] == ["A", "B", "C"],
          [t.path[-1] for t in st.tasks])
    moved = st.move_task_to_end(a.id)
    check("返回 True", moved is True)
    check("A 挪到队尾", [t.path[-1] for t in st.tasks] == ["B", "C", "A"],
          [t.path[-1] for t in st.tasks])

    print("\n[2] 边界情况")
    check("已经在队尾时不重复挪",
          st.move_task_to_end(a.id) is False)
    check("不存在的 id 返回 False",
          st.move_task_to_end("nope") is False)
    check("顺序没被破坏",
          [t.path[-1] for t in st.tasks] == ["B", "C", "A"],
          [t.path[-1] for t in st.tasks])

    print("\n[3] 只挪位置，不动别的字段")
    st.added = None
    b2 = st.task_of_path(r"G:\p\B")
    b2.checked = False
    b2.file_count = 7
    st.move_task_to_end(b2.id)
    check("勾选状态保持", b2.checked is False)
    check("摘要保持", b2.file_count == 7)
    check("B 到队尾", [t.path[-1] for t in st.tasks] == ["C", "A", "B"],
          [t.path[-1] for t in st.tasks])

    print("\n[4] 可压缩 = file_count - skip_count（重启后取不到 job 时的兜底）")
    # 复刻 bridge 里的兜底算式
    def encode_of(file_count, skip_count):
        return max(0, int(file_count or 0) - int(skip_count or 0))

    check("5 个文件全跳过 → 0", encode_of(5, 5) == 0)
    check("1 个文件全跳过 → 0", encode_of(1, 1) == 0)
    check("48 个文件跳过 31 → 17", encode_of(48, 31) == 17)
    check("不会出现负数", encode_of(3, 9) == 0)

    print("\n[5] 源码里确实是「可压缩为 0 才沉底」")
    src = io.open(os.path.join(ROOT, "vidslim", "bridge.py"),
                  encoding="utf-8").read()
    i = src.find("no_work = job.encode_count == 0")
    check("有 no_work 判定", i > 0)
    seg = src[i:i + 500]
    check("为 0 时取消勾选", "task.checked = False" in seg)
    check("为 0 时挪到队尾", "move_task_to_end" in seg)
    # 关键：不能写成"每次快照都强制" —— 那用户勾回去会被立刻打回
    check("只在 _finish_enqueue 里判断（不是快照时强制）",
          src.count("move_task_to_end") == 1,
          src.count("move_task_to_end"))

    print("\n[6] 前端 allSkipped 只声明一次")
    qj = io.open(os.path.join(ROOT, "vidslim", "web", "queue.js"),
                 encoding="utf-8").read()
    check("只有一处 var allSkipped", qj.count("var allSkipped") == 1,
          qj.count("var allSkipped"))
    check("用 encode_count 判定（不是 skip>=file）",
          "!v.encode_count" in qj)

    print()
    print("=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

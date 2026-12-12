"""加入顺序不能把"有活的任务"挤到"无事可做"后面。

2026-12-12 用户指出：先加无活的 A、B（各自沉底），再加有活的 C，
C 直接 append 就跑到 A、B 后面 —— 真正要干活的排在了无事可做的后面。

修法：有活的任务插到「最后一个有活任务」后面；一个都没有就放最前。
"""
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


def order(st):
    return [t.path.rsplit("\\", 1)[-1] for t in st.tasks]


def main():
    tmp = tempfile.mkdtemp(prefix="ord_")
    sp = os.path.join(tmp, "queue.json")

    print("[1] 用户报的场景：无活A → 无活B → 有活C")
    st = J.JobStore(sp)
    a = st.add_task(r"G:\p\2D", "", "r")
    a.file_count, a.skip_count = 5, 5          # 无活
    a.checked = False
    st.move_task_to_end(a.id)

    b = st.add_task(r"G:\p\音声", "", "r")
    b.file_count, b.skip_count = 1, 1          # 无活
    b.checked = False
    st.move_task_to_end(b.id)

    c = st.add_task(r"G:\p\动画", "", "r")
    c.file_count, c.skip_count = 48, 31        # 有活（17 个）
    st.place_after_last_workable(c.id)

    got = order(st)
    check("有序 = 动画, 2D, 音声", got == ["动画", "2D", "音声"], got)
    check("有活的任务排第一", got[0] == "动画", got)
    print("       实际顺序：%s" % " → ".join(got))

    print("\n[2] 反过来：先有活，再无活")
    st2 = J.JobStore(os.path.join(tmp, "q2.json"))
    d = st2.add_task(r"G:\p\D", "", "r")
    d.file_count, d.skip_count = 10, 2         # 有活
    st2.place_after_last_workable(d.id)
    e = st2.add_task(r"G:\p\E", "", "r")
    e.file_count, e.skip_count = 3, 3          # 无活
    e.checked = False
    st2.move_task_to_end(e.id)
    got2 = order(st2)
    check("有序 = D, E", got2 == ["D", "E"], got2)

    print("\n[3] 多个有活任务：保持加入先后")
    st3 = J.JobStore(os.path.join(tmp, "q3.json"))
    n1 = st3.add_task(r"G:\p\N1", "", "r")
    n1.file_count, n1.skip_count = 4, 4
    n1.checked = False
    st3.move_task_to_end(n1.id)

    h1 = st3.add_task(r"G:\p\H1", "", "r")
    h1.file_count, h1.skip_count = 20, 5       # 有活
    st3.place_after_last_workable(h1.id)

    n2 = st3.add_task(r"G:\p\N2", "", "r")
    n2.file_count, n2.skip_count = 2, 2
    n2.checked = False
    st3.move_task_to_end(n2.id)

    h2 = st3.add_task(r"G:\p\H2", "", "r")
    h2.file_count, h2.skip_count = 30, 10      # 有活
    st3.place_after_last_workable(h2.id)

    got3 = order(st3)
    check("两个有活的排前面且保持顺序 H1,H2",
          got3[:2] == ["H1", "H2"], got3)
    check("两个无活的沉底", got3[2:] == ["N1", "N2"], got3)
    print("       实际顺序：%s" % " → ".join(got3))

    print("\n[4] 唯一一个有活的排在第一位")
    st4 = J.JobStore(os.path.join(tmp, "q4.json"))
    m1 = st4.add_task(r"G:\p\M1", "", "r")
    m1.file_count, m1.skip_count = 9, 9
    m1.checked = False
    st4.move_task_to_end(m1.id)
    m2 = st4.add_task(r"G:\p\M2", "", "r")
    m2.file_count, m2.skip_count = 9, 9
    m2.checked = False
    st4.move_task_to_end(m2.id)
    only = st4.add_task(r"G:\p\ONLY", "", "r")
    only.file_count, only.skip_count = 8, 1     # 唯一有活
    st4.place_after_last_workable(only.id)
    got4 = order(st4)
    check("ONLY 排第一", got4[0] == "ONLY", got4)
    print("       实际顺序：%s" % " → ".join(got4))

    print("\n[5] 边界：无活任务归位不影响勾选")
    check("无活 A 仍未勾选", a.checked is False)
    check("无活 B 仍未勾选", b.checked is False)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

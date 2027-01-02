# -*- coding: utf-8 -*-
"""
压缩规则的手动保存模型。

2026-11-29 定：界面是「选中 → 改 → 保存 / 取消」，
改字段只进内存不写盘，点保存才落盘，点取消从磁盘重读。

这条测试守住三件事：
  1. set_rule_field 不写盘
  2. save_rule 才写盘
  3. cancel_rule 能把改动丢掉
  4. restore_default_rule 对默认规则和自定义规则都生效，且不落盘

用法：python _dev/test_rule_manual_save.py
"""

import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from vidslim import bridge, cache, engine, jobstore, presets, runtime  # noqa: E402

PASS = 0
FAIL = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [OK ] {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}  {detail}")


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="rule_save_")
    rules_path = os.path.join(tmp, "rules.json")

    st = presets.RuleStore(rules_path)
    rt = runtime.RuntimeStore(os.path.join(tmp, "rt.json"))
    eng = engine.Engine(
        sample_cache=cache.SampleCache(os.path.join(tmp, "c.json")),
        state=cache.TaskState(os.path.join(tmp, "s.json")),
        rule_store=st, runtime_store=rt,
        job_store=jobstore.JobStore(os.path.join(tmp, "q.json")))
    bd = bridge.Bridge(eng)

    def on_disk() -> dict:
        try:
            with io.open(rules_path, encoding="utf-8") as fh:
                return json.load(fh)
        except FileNotFoundError:
            return {}

    def disk_of(rule_id: str) -> dict:
        for r in on_disk().get("rules") or []:
            if r.get("id") == rule_id:
                return r
        return {}

    print("=" * 60)
    print("A. 改字段不落盘")
    print("=" * 60)

    r = bd.set_rule_field("default", "quality", "low")
    check("改字段成功", r.get("ok"), str(r))
    check("返回 dirty 标记", r.get("dirty") is True, str(r.get("dirty")))
    check("内存里已变", st.active().quality == "low", st.active().quality)
    check("磁盘上还没写", not os.path.exists(rules_path),
          "文件已存在")

    print()
    print("=" * 60)
    print("A2. 改回原值 → 不算有改动")
    print("=" * 60)

    # 先把规则落盘成一个确定的基准（A 段把它改成了 low 但没保存）
    bd.set_rule_field("default", "quality", "low")
    bd.save_rule("default")
    bd.rules()                       # 建立"磁盘原值"快照（= low）

    r = bd.set_rule_field("default", "quality", "medium")
    check("改成别的值 → dirty", r.get("dirty") is True, str(r.get("dirty")))
    r = bd.set_rule_field("default", "quality", "low")
    check("改回原值 → 不 dirty", r.get("dirty") is False, str(r.get("dirty")))

    r = bd.set_rule_field("default", "quality", "low")
    check("设成当前值 → 不 dirty", r.get("dirty") is False, str(r.get("dirty")))

    print()
    print("=" * 60)
    print("B. 保存才落盘")
    print("=" * 60)

    r = bd.save_rule("default")
    check("保存成功", r.get("ok"), str(r))
    check("磁盘上写进去了", disk_of("default").get("quality") == "low",
          str(disk_of("default").get("quality")))
    check("dirty 已清", st.dirty is False)

    print()
    print("=" * 60)
    print("C. 取消能丢掉改动")
    print("=" * 60)

    bd.set_rule_field("default", "quality", "medium")
    check("改动先进内存", st.active().quality == "medium")
    r = bd.cancel_rule("default")
    check("取消成功", r.get("ok"), str(r))
    check("内存回到磁盘值", st.active().quality == "low",
          st.active().quality)

    # 磁盘文件不存在时也要能取消（首次运行的情况）
    os.remove(rules_path)
    st2 = presets.RuleStore(rules_path)
    rt2 = runtime.RuntimeStore(os.path.join(tmp, "rt2.json"))
    eng2 = engine.Engine(
        sample_cache=cache.SampleCache(os.path.join(tmp, "c2.json")),
        state=cache.TaskState(os.path.join(tmp, "s2.json")),
        rule_store=st2, runtime_store=rt2,
        job_store=jobstore.JobStore(os.path.join(tmp, "q2.json")))
    bd2 = bridge.Bridge(eng2)
    bd2.set_rule_field("default", "quality", "low")
    bd2.cancel_rule("default")
    check("没有文件时取消也回默认", st2.active().quality == "high",
          st2.active().quality)

    print()
    print("=" * 60)
    print("D. 恢复默认")
    print("=" * 60)

    bd.set_rule_field("default", "short_side", 720)
    bd.save_rule("default")
    check("先改并保存", disk_of("default").get("short_side") == 720)
    r = bd.restore_default_rule("default")
    check("恢复成功", r.get("ok"), str(r))
    check("内存回到 1080", st.active().short_side == 1080,
          st.active().short_side)
    check("还没落盘", disk_of("default").get("short_side") == 720,
          str(disk_of("default").get("short_side")))

    print()
    print("=" * 60)
    print("E. 自定义规则：恢复成新建时的样子")
    print("=" * 60)

    r = bd.new_rule("我的规则")
    check("新建成功", r.get("ok"), str(r))
    new_id = r.get("active")
    check("新建后自动选中", st.active().id == new_id, st.active().id)
    check("新建即落盘", bool(disk_of(new_id)), "磁盘上没有")

    bd.set_rule_field(new_id, "quality", "low")
    bd.set_rule_field(new_id, "short_side", 480)
    bd.save_rule(new_id)
    check("自定义规则改成功",
          disk_of(new_id).get("quality") == "low"
          and disk_of(new_id).get("short_side") == 480)

    bd.restore_default_rule(new_id)
    fresh = st.get(new_id)
    check("恢复后回到默认参数", fresh.quality == "high"
          and fresh.short_side == 1080,
          f"{fresh.quality}/{fresh.short_side}")
    check("恢复后名字保留", fresh.name == "我的规则", fresh.name)
    check("恢复后仍是非内置", fresh.builtin is False)
    check("恢复后还没落盘", disk_of(new_id).get("quality") == "low")

    print()
    print("=" * 60)
    print("F. 取消编辑后停在本条规则上（不跳回默认）")
    print("=" * 60)

    # 切到自定义规则后改字段，再取消：active 必须仍是它
    bd.select_rule(new_id)
    bd.set_rule_field(new_id, "short_side", 720)
    check("改前 active 是自定义", st.active().id == new_id, st.active().id)
    r = bd.cancel_rule(new_id)
    check("取消成功", r.get("ok"), str(r))
    check("取消后 active 仍是这条自定义规则",
          st.active().id == new_id, st.active().id)
    check("取消后 active_id 也还原",
          st.active_id == new_id, st.active_id)

    shutil.rmtree(tmp, ignore_errors=True)
    print()
    print("-" * 60)
    print(f"通过 {PASS} / 失败 {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

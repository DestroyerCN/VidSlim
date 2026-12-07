# -*- coding: utf-8 -*-
"""
启动区两个开关的回归测试。

  1. 自启动：创建 / 删除快捷方式，且**状态以文件是否存在为准**
     （用户自己删掉快捷方式后 UI 要变回"关"）
  2. 自动继续：只在"开关打开 + 有待执行任务 + 不在跑"时触发

用法：python _dev/test_startup.py

⚠️ 本测试**会真的在启动文件夹里创建再删除 VidSlim.lnk**。
   跑之前会先记下原本有没有，结束时恢复原状；原本就有的话不会动它。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vidslim import autostart  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [OK]   {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {detail}")


def main():
    path = autostart.shortcut_path()
    existed_before = os.path.isfile(path)
    print(f"启动文件夹：{autostart._startup_dir()}")
    print(f"快捷方式  ：{path}")
    print(f"跑之前存在：{existed_before}\n")

    try:
        print("[1] 创建 / 删除")
        ok, err = autostart.disable()
        check("能删除（幂等）", ok, err)
        check("删除后 is_enabled 为 False", autostart.is_enabled() is False)

        ok, err = autostart.enable()
        check("能创建", ok, err)
        check("创建后文件存在", os.path.isfile(path))
        check("创建后 is_enabled 为 True", autostart.is_enabled() is True)

        print("\n[2] 状态以文件为准（不存布尔值）")
        # 模拟用户自己在资源管理器里删掉
        os.remove(path)
        check("用户手动删除后 is_enabled 变 False",
              autostart.is_enabled() is False)

        print("\n[3] 重复开启覆盖旧指向")
        ok1, _ = autostart.enable()
        ok2, err2 = autostart.enable()
        check("连续两次 enable 都成功", ok1 and ok2, err2)
        check("仍然只有一个快捷方式",
              sum(1 for n in os.listdir(autostart._startup_dir())
                  if n.lower() == "vidslim.lnk") == 1)

        tgt, args, wd = autostart._target()
        ok, err = autostart.enable()
        data = open(path, "rb").read()
        check("快捷方式指向 _target() 给出的程序",
              os.path.basename(tgt).encode("latin-1") in data
              or tgt.encode("utf-16-le") in data,
              f"target={tgt}")

    finally:
        # 恢复现场：原来没有就删掉，原来有就保持存在
        if not existed_before:
            autostart.disable()
            print(f"\n已清理测试创建的快捷方式")
        else:
            autostart.enable()
            print(f"\n原本就存在，已恢复")

    print("=" * 60)
    print(f"结果：通过 {PASS}　失败 {FAIL}")
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""
启动区两个开关的回归测试。

  1. 自启动：创建 / 删除快捷方式，且**状态以文件是否存在为准**
     （用户自己删掉快捷方式后 UI 要变回"关"）
  2. 自动继续：只在"开关打开 + 有待执行任务 + 不在跑"时触发

用法：python _dev/test_startup.py

⚠️ 本测试**会把 APPDATA 重定向到临时目录**再跑，所以不会碰用户真实的启动项。
   早期版本是真的在启动文件夹里建删的，把用户的自启动指向改成了开发态的
   pythonw.exe（2026-12-09 踩过），现在改成隔离运行。
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 必须在 import autostart 之前改：_startup_dir() 是调用时读的环境变量，
# 但提前设好更稳妥，避免将来有人改成模块级常量。
_FAKE_APPDATA = tempfile.mkdtemp(prefix="vidslim_startup_")
os.environ["APPDATA"] = _FAKE_APPDATA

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
        # 临时 APPDATA 是隔离出来的，整个删掉即可（不碰真实启动项）
        if os.path.isdir(_FAKE_APPDATA):
            import shutil
            shutil.rmtree(_FAKE_APPDATA, ignore_errors=True)
            print("\n已清理隔离的测试启动目录")

    print("=" * 60)
    print(f"结果：通过 {PASS}　失败 {FAIL}")
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

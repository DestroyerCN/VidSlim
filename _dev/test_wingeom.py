# -*- coding: utf-8 -*-
"""
窗口几何记忆（vidslim/wingeom.py）的回归测试。

重点在「什么情况该判定不可用」—— 换显示器、改分辨率、窗口跑到屏幕外，
都要回到居中，不能把窗口开在看不见的地方。
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [OK]   " + name)
    else:
        FAIL += 1
        print("  [FAIL] " + name + ("  " + str(detail) if detail else ""))


def main():
    from vidslim import config, wingeom

    print("[1] 读不到就返回 None")
    check("resolve(None)", wingeom.resolve(None) is None)
    check("resolve({})", wingeom.resolve({}) is None)

    print("\n[2] 尺寸不合理要拒绝")
    check("小于最小尺寸",
          wingeom.resolve({"x": 100, "y": 100, "w": 500, "h": 300}) is None)
    check("宽度不够",
          wingeom.resolve({"x": 100, "y": 100,
                           "w": config.MIN_WINDOW_W - 1,
                           "h": config.MIN_WINDOW_H}) is None)
    check("大到离谱",
          wingeom.resolve({"x": 0, "y": 0, "w": 50000, "h": 50000}) is None)

    print("\n[3] 跑到屏幕外要拒绝（换显示器 / 分辨率变小）")
    check("完全在屏幕外",
          wingeom.resolve({"x": -9000, "y": -9000, "w": 1180, "h": 760})
          is None)
    check("几乎在屏幕外",
          wingeom.resolve({"x": -1170, "y": -750, "w": 1180, "h": 760})
          is None)

    print("\n[4] 正常的要接受")
    d = wingeom.centered_default()
    check("居中默认能通过自己的校验", wingeom.resolve(
        {"x": d[0], "y": d[1], "w": d[2], "h": d[3]}) is not None, d)
    got = wingeom.resolve({"x": 120, "y": 90, "w": 1400, "h": 900})
    check("正常几何原样返回", got == (120, 90, 1400, 900), got)

    print("\n[5] 存盘 / 读取往返")
    tmp = tempfile.mkdtemp(prefix="vs_geom_")
    old_app = config.APP_DIR
    try:
        config.APP_DIR = tmp
        check("没有文件时 load 是 None", wingeom.load() is None)
        check("save 成功", wingeom.save(200, 150, 1300, 820))
        back = wingeom.load()
        check("读回一致",
              back == {"x": 200, "y": 150, "w": 1300, "h": 820}, back)
        # 文件坏了要能容忍
        with open(os.path.join(tmp, wingeom.FILE_NAME), "w",
                  encoding="utf-8") as fh:
            fh.write("{不是合法 json")
        check("坏文件返回 None", wingeom.load() is None)
        # 缺字段也要拒绝
        with open(os.path.join(tmp, wingeom.FILE_NAME), "w",
                  encoding="utf-8") as fh:
            fh.write('{"x": 1, "y": 2}')
        check("缺字段返回 None", wingeom.load() is None)
    finally:
        config.APP_DIR = old_app
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n[6] 文件的键名稳定")
    # 键名变了老用户的 window.json 就读不出来，等于每次重置
    src = open(os.path.join(ROOT, "vidslim", "wingeom.py"),
               encoding="utf-8").read()
    for key in ('"x"', '"y"', '"w"', '"h"'):
        check("写出 " + key, key in src)

    print("\n" + "=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

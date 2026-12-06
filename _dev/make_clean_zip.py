# -*- coding: utf-8 -*-
r"""
打一个"发给朋友"的干净 zip —— 只装运行必需的东西，一个多余文件都不带。

用法：
    python _dev/make_clean_zip.py                  # 默认出 %TEMP%\VidSlim_build\VidSlim_纯净版.zip
    python _dev/make_clean_zip.py D:\发给张三.zip    # 指定输出路径

⚠️ 打的是 **. 里已部署的那一份**（不是构建产物）——
   那才是"现在双击能跑"的版本。所以先 build + 部署，再打这个包。

包里只有四样：
    VidSlim.exe      主程序
    _internal\       运行时
    bin\             ffmpeg.exe + ffprobe.exe
    USER_GUIDE.md    给终端用户看的说明

**不装**：cache.json / state.json / logs\ / _dev\ / vidslim\ 源码 / testvideo\。
这些全是运行时才会重新生成的，朋友第一次打开会自己建。

实测（2026-09-27，deflate level 6）：473 MB 原始 → **181 MB**，耗时 19 秒。
"""

import os
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 输出放系统临时目录，项目里不留构建产物（和 build.py 同一个位置）
BUILD_ROOT = os.environ.get("VIDSLIM_BUILD_DIR") or os.path.join(
    tempfile.gettempdir(), "VidSlim_build")

# （源相对路径，是否必须有）
PARTS = [
    ("VidSlim.exe", True),
    ("_internal", True),
    # WebView2 的 .NET 程序集必须和 exe 平铺在一起，pywebview 是照着
    # exe 所在目录找的。少这几个文件的表现是"能开窗但一片空白"，不报错。
    ("Microsoft.Web.WebView2.Core.dll", True),
    ("Microsoft.Web.WebView2.WinForms.dll", True),
    ("WebBrowserInterop.x64.dll", False),
    ("WebBrowserInterop.x86.dll", False),
    ("runtimes", True),           # 里面是 WebView2Loader.dll
    ("bin", True),
    ("USER_GUIDE.md", False),     # 建议带：朋友得知道怎么用、输出到哪
]


def main() -> int:
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        BUILD_ROOT, "VidSlim_纯净版.zip")
    out = os.path.abspath(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)

    t0 = time.time()
    raw = 0
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for rel, required in PARTS:
            full = os.path.join(ROOT, rel)
            if not os.path.exists(full):
                if required:
                    print(f"✗ 缺必需文件：{full}")
                    return 1
                print(f"  跳过（没有）：{rel}")
                continue
            if os.path.isfile(full):
                z.write(full, rel)
                raw += os.path.getsize(full)
                n += 1
            else:
                for dp, _dn, fn in os.walk(full):
                    for f in fn:
                        fp = os.path.join(dp, f)
                        z.write(fp, os.path.relpath(fp, ROOT))
                        raw += os.path.getsize(fp)
                        n += 1

    size = os.path.getsize(out)
    print(f"  文件 {n} 个，原始 {raw / 1048576:.0f} MB")
    print(f"  压缩后 {size / 1048576:.0f} MB（{size / raw * 100:.0f}%），"
          f"耗时 {time.time() - t0:.0f} 秒")
    print(f"  → {out}")
    print()
    print("  发给朋友前确认一件事：")
    print("    编码器默认是「自动按显卡」（2026-10-25 起）：")
    print("      · RTX 40/50 系 → AV1（体积最小）")
    print("      · RTX 20/30 系 → 自动改用 HEVC（体积约多 15%）")
    print("      · 20 系以下 / A 卡 / 核显 → 跑不了（没有软件编码兜底）")
    print()
    print("  打完记得把这个 zip 挪到任务目录归档：")
    print(r"    D:\(工作区)\2026-09-23-23-00-08\VidSlim_devdocs")
    print("    （D:\\VidSlim 是运行目录，不放开发产物）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

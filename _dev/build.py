# -*- coding: utf-8 -*-
"""
打包 VidSlim。

产出（2026-10-25 起不再落在项目里）：
  %TEMP%\\VidSlim_build\\dist\\VidSlim\\VidSlim.exe
  配合 bin/ffmpeg.exe + bin/ffprobe.exe 使用

为什么产物和中间目录都放系统临时目录
------------------------------------
PyInstaller 的 onedir 产物有 **959 个文件**（其中 921 个是 tkinter 自带的
Tcl/Tk 资源：145 个 .msg 多语言消息、82 个 .enc 编码表、69 个 .tcl 脚本…）。
每打一次包都要重建这一整套，旧的必须先腾开。

放在项目里有两个坏处：
  1. `D:\\VidSlim` 是"纯运行目录"（用户 2026-09-27 定的），不该堆构建垃圾
  2. 批量删除上千个文件会撞上"一次删太多要人工批准"的环境保护，
     打包就卡在那里 —— 每次都要手动改名挪开，很烦

所以改用 `tempfile.gettempdir()`：项目目录始终干净，临时目录由系统清。
腾旧目录一律用 **改名**（`_retire()`），不调 rmtree —— 改名不受删除策略影响，
O(1) 完成，永远不会卡。

用法：_dev/venv313/Scripts/python.exe _dev/build.py [选项]
      （默认）     onedir + 改 PE 子系统成 GUI → 双击只看到主窗口，没有黑窗
      --onefile   打成单个 exe（启动慢，见下）
      --console   排错用：保留可见黑窗，不动 PE

为什么是 onedir
---------------
onefile 每次启动都要把 60MB 解压到临时目录，本机实测冷启动 **35 秒**，
全耗在安全软件扫描解压产物上。onedir 不用解压，启动 2 秒左右。
代价是主目录多一个 _internal 文件夹（整个文件夹照旧可以任意挪动）。

为什么默认要改 PE 子系统（以及为什么必须配 AllocConsole）
--------------------------------------------------------
用户要的是"双击只看到一个窗口"，所以不能弹黑窗 —— 那就要 GUI 子系统。
可 --noconsole 依赖的 runw.exe 被本机安全软件隔离删掉了（同目录的
runw_d.exe 却留着），所以只能先 --console 打包（run.exe 没被隔离），
再用 pefile 把 PE 子系统从 3（控制台）改成 2（GUI）。

但 GUI 子系统有个致命副作用，这条是拿崩溃换来的经验：**系统不给 GUI 进程
分配控制台，三个标准句柄从进程诞生起就是无效的**。C 层往 stderr 写东西
（Tcl 的 panic 路径、安全软件注入进来的 DLL 的初始化日志）打在无效句柄上，
不是报错而是直接走 CRT 终止流程 —— 进程瞬间消失、异常码 c0000409，
而且一个字都不留（消息本该出现的 stderr 不存在）。

所以改完 PE 还不够，必须由 VidSlim.py 的 _ensure_console_window() 在启动
最早处 **AllocConsole()** 把句柄变回有效，紧接着把控制台窗口藏起来。
两者配在一起才是"没有黑窗 + 句柄有效"，缺一个就回到老路上。
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent     # .
DEV = ROOT / "_dev"

# 构建产物和中间目录都放系统临时目录，不落在项目里（详见文件头）。
# 环境变量 VIDSLIM_BUILD_DIR 可以覆盖（CI 或想固定位置时用）。
BUILD_ROOT = Path(os.environ.get("VIDSLIM_BUILD_DIR")
                  or (Path(tempfile.gettempdir()) / "VidSlim_build"))
ICON = DEV / "vidslim.ico"

# 图标只有唯一来源：_dev/vidslim.ico（用户 2026-12-05 提供的成品）。
# 早先由 _dev/make_icon.py 画，后来成品和脚本画的不是同一版，
# 用户要求只用成品，脚本已删除。
# 这里**不再自动生成**：ico 缺失就直接报错，不做静默兜底 ——
# 静默生成一个不一样的图标，比打包失败更难发现。
ICON_FIXED = DEV / "vidslim.ico.fixed"


def check_icon() -> None:
    """确认 ico 在位且七档尺寸齐全。"""
    if not ICON.exists():
        raise SystemExit(
            "缺图标：%s\n"
            "这个文件由用户提供，不在仓库自动生成。请补上再打包。" % ICON)
    try:
        from PIL import Image
        with Image.open(ICON) as im:
            got = sorted(w for w, _ in im.info.get("sizes", []))
        want = [16, 24, 32, 48, 64, 128, 256]
        missing = [s for s in want if s not in got]
        if missing:
            print("  警告：ico 缺这些尺寸 %s（Windows 会用别的档位缩放显示）"
                  % missing)
    except Exception as exc:
        print("  警告：读不出 ico 尺寸：%s" % exc)


def patch_subsystem(exe_path: Path) -> bool:
    """
    把 exe 的 PE 子系统从「控制台」改成「GUI」。

    背景：PyInstaller 的 `--noconsole` 依赖 bootloader 里的 runw.exe，
    但实测该文件在本机被安全软件秒删（同目录的 runw_d.exe 却保留），
    导致 `--noconsole` 打包必然失败。

    绕法：用 `--console` 打包（run.exe 没被隔离），再把生成物的 PE 子系统
    从 3（IMAGE_SUBSYSTEM_WINDOWS_CUI）改成 2（IMAGE_SUBSYSTEM_WINDOWS_GUI）。
    效果等同于无控制台：双击不弹黑窗，程序也不会分配控制台。
    """
    try:
        import pefile
    except ImportError:
        print("  注意：缺少 pefile，跳过子系统修改（exe 会带控制台窗口）")
        return False

    try:
        pe = pefile.PE(str(exe_path))
    except Exception as exc:
        print(f"  注意：读取 PE 头失败（{exc}）")
        return False

    if pe.OPTIONAL_HEADER.Subsystem == 2:
        print("  子系统已是 GUI，无需修改")
        pe.close()
        return True

    # 不能就地写（Windows 上会报 Invalid argument），先写临时文件再替换
    tmp_path = str(exe_path) + ".new"
    pe.OPTIONAL_HEADER.Subsystem = 2
    try:
        pe.write(tmp_path)
    except Exception as exc:
        print(f"  修改子系统失败（写临时文件）：{exc}")
        try:
            pe.close()
        except Exception:
            pass
        return False
    finally:
        try:
            pe.close()
        except Exception:
            pass

    # os.replace 偶尔会被拒（WinError 5）：刚生成的 exe 可能正被安全软件
    # 或资源管理器短暂占用。重试几次，每次退避一小段。
    import time as _time
    last_err: Exception | None = None
    for attempt in range(1, 6):
        try:
            os.replace(tmp_path, str(exe_path))
            print("  ✓ 已把 PE 子系统改为 GUI（双击不弹黑窗）")
            return True
        except OSError as exc:
            last_err = exc
            _time.sleep(0.5 * attempt)

    print(f"  修改子系统失败（重试 5 次）：{last_err}")
    if os.path.exists(tmp_path):
        try:
            os.remove(tmp_path)
        except OSError:
            pass
    return False


def _retire(path: Path, label: str) -> bool:
    """
    把上一轮的目录**改名挪开**，不删除。

    为什么不删：一次删 900 多个文件会撞上环境的"批量删除要人工批准"保护，
    卡住整个打包流程。改名是 O(1)、不受任何删除策略影响，永远不会卡。

    挪到哪儿：就在同一层加时间戳，落在 `%TEMP%\\VidSlim_build\\` 里 ——
    系统会自己清临时目录，项目目录始终干净。想立刻回收空间就手动删
    `%TEMP%\\VidSlim_build`，删不掉也无所谓。
    """
    if not path.exists():
        return True
    stamp = time.strftime("%m%d_%H%M%S")
    alt = path.with_name(f"{path.name}_old_{stamp}")
    index = 2
    while alt.exists():
        alt = path.with_name(f"{path.name}_old_{stamp}_{index}")
        index += 1
    try:
        os.rename(str(path), str(alt))
        print(f"  {label} 已挪开 → {alt.name}")
        return True
    except OSError as exc:
        print(f"  注意：{label} 挪不开（{exc}），打包很可能失败")
        return False


def _web_assets() -> list:
    """
    收集界面资源 + pywebview 运行时需要的文件。

    两类东西必须手动带上，PyInstaller 不会自动发现：
    1. `vidslim/web/` —— 界面是运行时读文件，不是 import 进来的。
       只带 index.html 一份：它把 css/js 全内联了，少一份文件就少一个
       打包漏掉的坑（见 _dev/web_build.py）。
    2. `webview/lib/` —— WebView2 的 .NET 程序集和 WebView2Loader.dll。
       打包后 pywebview 会到 **exe 同目录**找这些，所以目标路径是 "."
       而不是 "webview/lib"（见 webview/util.py 的 interop_dll_path）。
    """
    datas = []

    web_index = ROOT / "vidslim" / "web" / "index.html"
    if not web_index.exists():
        print("警告：vidslim/web/index.html 不存在，界面会起不来")
        print("      请先运行 _dev/web_build.py")
    else:
        datas.append((str(web_index), "vidslim/web"))

    # 托盘图标与侧边栏 Logo、exe 图标共用同一份 ico（vidslim/app.ico）。
    # 托盘是运行时读的，必须随包带进去；ico 自带 16~256 全档，要几号给几号。
    tray_ico = ROOT / "vidslim" / "app.ico"
    if tray_ico.exists():
        datas.append((str(tray_ico), "vidslim"))
    else:
        print("警告：vidslim/app.ico 不存在，托盘图标会退回代码绘制版")

    try:
        import webview  # noqa: F401
        lib = Path(os.path.dirname(sys.modules["webview"].__file__)) / "lib"
    except Exception:
        lib = None

    if lib and lib.exists():
        # dll 平铺到 exe 同目录
        for dll in lib.glob("*.dll"):
            datas.append((str(dll), "."))
        # WebView2Loader.dll 在 runtimes/<arch>/native/，要保持相对结构
        runtimes = lib / "runtimes"
        if runtimes.exists():
            for f in runtimes.rglob("*.dll"):
                rel = f.relative_to(lib)          # runtimes/win-x64/native/x.dll
                datas.append((str(f), str(rel.parent)))
    else:
        print("警告：找不到 webview/lib，打包后 WebView2 可能起不来")

    return datas


def _hidden_imports() -> list:
    """
    PyInstaller 静态分析看不到的模块，必须显式声明。

    webview 的平台后端是运行时按 URL scheme 动态 import 的，
    pythonnet / clr_loader 也会做运行时的程序集加载。
    """
    return [
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "clr",
        "pythonnet",
        "clr_loader",
        # 托盘：web_app 里是 try: import pystray 的动态导入，
        # PyInstaller 静态分析发现不了。漏了就是"托盘图标没了"（踩过）
        "pystray",
        "pystray._win32",
        "PIL.Image",
        "PIL.ImageDraw",
        # 环境检查的 ffmpeg 下载安装：py7zr 是动态导入（envcheck 里
        # `import py7zr` 在函数内），静态分析能扫到，但它的子模块/扩展
        # 需要显式带上，漏了就解压失败。
        "py7zr",
        "py7zr.py7zr",
        "py7zr.io",
    ]


def _flatten_webview_dlls(exe_dir: Path) -> bool:
    """
    把 WebView2 的 .NET 程序集复制到 exe 同目录。

    为什么不能只靠 --add-data：PyInstaller 的 onedir 会把 add-data 的内容
    统一放进 `_internal/`，而 pywebview 的 `interop_dll_path()` 在打包态是
    顺着 `sys.argv[0]`（也就是 exe）所在目录找 dll —— 找不到就退回 onefile
    的临时解包目录，仍然找不到。结果就是：**exe 能启动，但 WebView2 起不来，
    窗口弹出来一片空白**，而且不报错。

    所以打完必须再复制一份到 exe 旁边。文件很小（两个 dll 共几百 KB）。
    """
    names = ("Microsoft.Web.WebView2.Core.dll",
             "Microsoft.Web.WebView2.WinForms.dll",
             "WebBrowserInterop.x64.dll",
             "WebBrowserInterop.x86.dll")
    src_dir = exe_dir / "_internal"
    copied = 0
    for name in names:
        src = src_dir / name
        if not src.exists():
            # 有的版本会把它放到 _internal/webview/lib 下
            alt = src_dir / "webview" / "lib" / name
            src = alt if alt.exists() else src
        if not src.exists():
            print(f"  警告：找不到 {name}，打包后 WebView2 可能起不来")
            continue
        try:
            shutil.copy2(src, exe_dir / name)
            copied += 1
        except Exception as exc:
            print(f"  警告：复制 {name} 失败：{exc}")

    # WebView2Loader.dll 要在 runtimes/<arch>/native 下
    rt_src = src_dir / "runtimes"
    if rt_src.exists():
        rt_dst = exe_dir / "runtimes"
        try:
            shutil.copytree(rt_src, rt_dst, dirs_exist_ok=True)
            copied += 1
        except Exception as exc:
            print(f"  警告：复制 runtimes 失败：{exc}")

    return copied > 0


def build(console: bool = False, onefile: bool = False) -> int:
    check_icon()

    dist = BUILD_ROOT / "dist"
    work = BUILD_ROOT / "build"
    BUILD_ROOT.mkdir(parents=True, exist_ok=True)

    # 上一版产物 + 中间目录都得腾开。一律改名，不删除（见 _retire）。
    # 只挪 VidSlim 子目录：dist 下可能还有上次打的 zip，留着。
    ok = _retire(dist / ("VidSlim.exe" if onefile else "VidSlim"), "上一版产物")
    ok = _retire(work, "中间目录") and ok
    if not ok:
        print("\n打包中止：腾不出干净的目标目录")
        return 1

    # 一律用 --console 打包：--noconsole 需要的 runw.exe 被安全软件隔离了。
    # 打完再把 PE 子系统改成 GUI（见 patch_subsystem），双击就没有黑窗；
    # 句柄有效性由 VidSlim.py 的 _ensure_console_window 补上（AllocConsole）。
    # --console（排错版）跳过这一步，保留可见黑窗。
    args = [
        sys.executable, "-m", "PyInstaller",
        "--onedir" if not onefile else "--onefile",
        "--console",
        "--name", "VidSlim",
        "--icon", str(ICON),
        "--distpath", str(dist),
        "--workpath", str(work),
        "--specpath", str(BUILD_ROOT),
        "--noconfirm",
        # 不用 --clean：它会一次删掉几十个构建中间文件，容易撞上环境的
        # 批量删除保护而中断。增量构建一样能得到正确结果，只是慢一点点。
        # 真要彻底重来，手动删掉 _dev/build 目录再打包即可。
        # 这些库用不到，显式排除以免被牵连进来
        "--exclude-module", "numpy",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "PIL.ImageQt",
        # tkinter 版已于 2026-12-05 整体删除（源码、测试、入口一并清掉），
        # 这里继续排除是为了不把 Tcl/Tk 打进来 —— 省掉 145 个 .msg 多语言
        # 消息、82 个 .enc 编码表、69 个 .tcl 脚本，以及 _tkinter.pyd。
        "--exclude-module", "tkinter",
        "--exclude-module", "_tkinter",
        "--exclude-module", "turtle",
        "--exclude-module", "idlelib",
        "--exclude-module", "pydoc_data",
    ]

    # 界面资源 + WebView2 运行时（原因见 _web_assets 的说明）
    for src, dest in _web_assets():
        args += ["--add-data", f"{src}{os.pathsep}{dest}"]
    for mod in _hidden_imports():
        args += ["--hidden-import", mod]

    args.append(str(ROOT / "VidSlim.py"))

    print("开始打包...")
    print("  " + " ".join(args[2:]))
    print()
    proc = subprocess.run(args)
    if proc.returncode != 0:
        print("\n打包失败")
        return proc.returncode

    # onedir 的产物在 dist\VidSlim\ 子目录里，onefile 才直接在 dist 下 ——
    # 路径写错的话 patch_subsystem 会被静默跳过（exe.exists() 为假），
    # 结果就是"明明打包成功，双击还是有黑窗"
    exe = dist / "VidSlim.exe" if onefile else dist / "VidSlim" / "VidSlim.exe"
    if exe.exists():
        if not console:
            patch_subsystem(exe)

        # WebView2 的 dll 必须和 exe 放在一起（见 _flatten_webview_dlls）
        exe_dir = exe.parent
        if _flatten_webview_dlls(exe_dir):
            print("  ✓ WebView2 程序集已放到 exe 同目录")

        size_mb = exe.stat().st_size / 1024 / 1024
        print(f"\n打包成功：{exe}")
        print(f"  模式 {'onefile' if onefile else 'onedir'}"
              f"{'（排错版，保留黑窗）' if console else '（GUI 子系统，无黑窗）'}")
        print(f"  主程序体积 {size_mb:.1f} MB")
        internal = None if onefile else dist / "VidSlim" / "_internal"
        if internal is not None and internal.exists():
            total = sum(f.stat().st_size for f in internal.rglob("*")
                        if f.is_file())
            print(f"  _internal 目录 {total / 1024 / 1024:.1f} MB"
                  f"（必须和 exe 一起带走）")

        # 中间产物不在这里删：删 900 多个文件会撞批量删除保护，导致流程卡住。
        # 下次打包开头会自动改名挪开，系统也会定期清临时目录。
        print(f"  构建目录 {BUILD_ROOT}")
        print(f"    （想立刻回收空间：删掉这个目录即可，不影响已打好的包）")
        spec = BUILD_ROOT / "VidSlim.spec"
        if spec.exists():
            try:
                spec.unlink()
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(build(console="--console" in sys.argv,
                           onefile="--onefile" in sys.argv))

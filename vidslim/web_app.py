"""
VidSlim 主窗口：pywebview + WebView2 承载界面，Python 侧只管数据。

和 tkinter 版的分工
------------------
tkinter 版是"Python 自己画界面"，这个版本是"Python 出数据，浏览器画界面"：
- `Bridge` 负责把 Engine 状态整理成 JSON 推给前端
- 前端 `app.js` 里的 `VS.onSnapshot(data)` 收到后重绘
- 用户操作走 `window.pywebview.api.xxx()` 回到 Python

启动顺序（照抄 tkinter 版的教训）
--------------------------------
1. 单实例守卫
2. 初始化日志（否则第二个实例会冲掉 session.log）
3. 建 Engine
4. 建窗口、挂桥、开推送线程
"""

import os
import sys
import threading
import time
import traceback

import json
from . import bridge as bridge_mod
from . import config
from . import autoshutdown as autoshutdown_mod
from . import engine as engine_mod
from . import logger
from . import i18n
from . import logger
from . import single

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
INDEX = os.path.join(WEB_DIR, "index.html")


def _ensure_sta() -> None:
    """
    在主线程上把 COM 设成 STA（单线程单元）。

    WebView2 的 WinForms 控件要求宿主线程是 STA。如果线程已经被初始化成
    MTA，`EnsureCoreWebView2Async` 会失败，抛：

        COMException (0x80010106 RPC_E_CHANGED_MODE)
        "无法在设置线程模式后对其加以更改"

    而 pywebview 自己的窗口路径恰好会撞上这个（实测初始化直接返回 False，
    然后每次导航都以 ConnectionAborted 收场，看起来像"网页加载不出来"）。

    这一步必须**在所有 .NET 导入之前**做：一旦有人先初始化了 MTA，
    STA 就再也切不回来了。
    """
    import ctypes
    try:
        ole32 = ctypes.windll.ole32
        hr = ole32.CoInitializeEx(None, 2)   # 2 = COINIT_APARTMENTTHREADED
        # S_OK(0) / S_FALSE(1) = 成功或已初始化；0x80010106 = 已经是 MTA，切不了
        if hr in (0, 1):
            return
        if (hr & 0xFFFFFFFF) == 0x80010106:
            logger.warn("COM 已经是 MTA，WebView2 可能无法初始化")
        else:
            logger.warn(f"CoInitializeEx 返回 {hr & 0xFFFFFFFF:#x}")
    except Exception:
        logger.warn("设置 STA 失败：" + traceback.format_exc(limit=2))


def _relax_gpu_sandbox() -> None:
    """
    让 WebView2 的 GPU / 音频子进程不要在受限环境里被直接杀掉。

    症状：窗口能弹出来，但网页永远加载不出来，`NavigationCompleted` 报
    `ConnectionAborted`，事件里能看到 `ProcessFailed: RenderProcessExited`。
    子进程退出码是 -2147483645（0x80000003 STATUS_BREAKPOINT）。

    Chromium 的 GPU 进程在某些安全策略下（Windows 11 较新构建、受限桌面、
    企业 EDR）会被 sandbox 阻断，撞上就是无限重启再崩。加上这几个参数
    可以绕开，官方 issue 里这是已验证的 workaround
    （MicrosoftEdge/WebView2Feedback #5777）。

    注意：
    - 必须**在 create_window 之前**设置，WebView2 启动时才读这个变量。
    - 只关沙箱、不关 GPU（没加 --disable-gpu），渲染性能不受影响。
    - 用户环境里如果已经设了同名变量，不覆盖 —— 那是用户的选择。
    """
    import os
    key = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
    if os.environ.get(key):
        return
    # 注意必须带 --no-sandbox：只关 GPU 沙箱不够（实测仍然起不来），
    # Chromium 的渲染进程本身也被拦。三个参数缺一不可。
    os.environ[key] = ("--no-sandbox "
                       "--disable-gpu-sandbox "
                       "--disable-features=AudioServiceSandbox")


def _webview():
    """延迟导入：只有真要建窗口时才依赖 pywebview。"""
    import webview
    return webview


def _alert(title: str, text: str) -> None:
    """
    启动失败时的兜底提示。日志优先，弹窗是给人看的。

    用 Win32 的 MessageBoxW，不用 tkinter：打包已经不再带 tkinter 了
    （排除之后 `import tkinter` 会直接失败，兜底提示反而弹不出来）。
    """
    try:
        import ctypes
        MB_ICONERROR = 0x00000010
        ctypes.windll.user32.MessageBoxW(0, text, title, MB_ICONERROR)
    except Exception:
        print(f"{title}: {text}")


class WebApp:
    def __init__(self) -> None:
        self.engine = engine_mod.Engine()

        # 「完成后关机」每次启动都必须从关开始。
        #
        # 它保存的是"这一批压完帮我关机"的一次性授权，不是长期偏好 ——
        # 用户开着它把程序手动关掉，下次启动要是还开着，就等于授权被
        # 悄悄延续了，违背"每次都得出于用户当下意愿"这个前提。
        #
        # 只改内存。另外把旧版本留在 runtime.json 里的那个键清掉 ——
        # 它读回来已被强制成 False（见 RuntimeConfig.from_dict），
        # 但留在文件里会让人误以为这项是持久化的。只在确实存在时写一次，
        # 常态下不产生任何写盘。
        try:
            if self.engine.run.auto_shutdown:
                self.engine.run.auto_shutdown = False
            stale = False
            try:
                import json as _json
                with open(self.engine.runtime.path, "r",
                          encoding="utf-8") as _fh:
                    stale = "auto_shutdown" in (_json.load(_fh) or {})
            except Exception:
                stale = False
            if stale:
                self.engine.runtime.save()
        except Exception:
            pass

        # 老版本的路径列表搬进草稿区。队列化之后路径不再是"加了就跑"，
        # 用户要重新选规则、重新加入队列。
        try:
            moved = self.engine.migrate_old_folders()
            if moved:
                logger.event("migrate folders to drafts", count=moved)
        except Exception:
            logger.warn("migrate_old_folders failed")
        # 「全部任务完成后自动关机」。状态机在 autoshutdown.py，
        # 那边只认几个回调（show_status_line / show_autoshutdown_countdown /
        # _shutdown_quietly），本类实现它们即可，不需要界面本身知道细节。
        # **必须在 bridge 之前建**：bridge 每次推快照后要问它一句"跑完了没"。
        self._auto_off = autoshutdown_mod.AutoShutdown(self)
        self._shutdown_quietly_flag = False
        self.bridge = bridge_mod.Bridge(self.engine, self._auto_off)
        self.window = None
        self._tray = None
        # True 时 _on_closing 直接放行（程序化退出用）
        self._force_destroy = False
        # 托盘只在实际运行（main）时启用，测试里不装
        self._want_tray = False
        self._tray_stop = threading.Event()

    def _startup_bg_color(self) -> str:
        """
        窗口底色：按上次保存的配色决定，避免浅色模式下边缘露出一条深色。

        pywebview 的 background_color 只在建窗口时生效，运行中改不了，
        所以这里直接读 runtime.json —— 不能等 bridge 准备好（此刻还没建）。
        读失败一律回深色：那是默认主题，不会出现意外。
        """
        try:
            from . import runtime as runtime_mod
            cfg = runtime_mod.RuntimeStore().cfg
            theme = cfg.theme
            if theme == "light":
                return "#f4f5f7"
            if theme == "custom" and cfg.custom_bg:
                return cfg.custom_bg
            if theme == "system":
                return "#f4f5f7" if self._system_prefers_light() else "#141518"
            # 深色（默认）
            return "#141518"
        except Exception:
            return "#141518"

    @staticmethod
    def _system_prefers_light() -> bool:
        """
        读 Windows 的应用主题偏好（注册表 AppsUseLightTheme）。
        1 = 浅色，0 = 深色。读不到就按深色。
        """
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            try:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            finally:
                winreg.CloseKey(key)
            return bool(int(value))
        except Exception:
            return False

    def create_window(self):
        # 必须在建窗口之前：WebView2 进程启动时才读这个环境变量
        _relax_gpu_sandbox()
        webview = _webview()
        if not os.path.exists(INDEX):
            raise RuntimeError(
                f"界面文件缺失：{INDEX}\n请先运行 _dev/web_build.py 生成。")

        # 窗口几何：上次关在哪就用哪，判断不可用（换显示器、分辨率变了、
        # 窗口跑到屏幕外）就回退到主屏居中。见 wingeom.resolve。
        try:
            from . import wingeom
            geo = wingeom.resolve(wingeom.load()) or wingeom.centered_default()
        except Exception:
            from . import wingeom
            geo = (100, 100, config.WEB_WINDOW_W, config.WEB_WINDOW_H)
        gx, gy, gw, gh = geo
        self._geom = geo

        self.window = webview.create_window(
            "VidSlim",
            url=INDEX,
            js_api=self.bridge,
            width=gw,
            height=gh,
            x=gx,
            y=gy,
            min_size=(config.MIN_WINDOW_W, config.MIN_WINDOW_H),
            background_color=self._startup_bg_color(),
            text_select=False,
            # 无边框：界面自己画标题栏（见 body.html 的 .titlebar）。
            # 不加这个会叠出两排窗口按钮 —— 外层是系统的，内层是界面画的。
            frameless=True,
            # easy_drag 会让**整页任意位置**都能拖窗口，点哪里都像在拖，
            # 非常反直觉。关掉它，改由标题栏上的 pywebview-drag-region
            # 限定拖动热区（见 body.html 的 .titlebar）。
            easy_drag=False,
            shadow=True,
        )
        self.bridge.attach(self.window)

        # 收细窗口四周那圈非客户区（8px 深灰 -> 1px）。
        # 必须挂在 before_show：那个回调在 UI 线程执行，且 window.native
        # 此时已可用。放 on_loaded 里会因为 SetWindowSubclass 跨线程而失败。
        try:
            from . import frameless
            self.window.events.before_show += (
                lambda: frameless.attach(self.window))
        except Exception:
            logger.warn("frameless hook failed: "
                        + traceback.format_exc(limit=2))

        # 位置和大小在 on_loaded 里用 SetWindowPos 再定一次，见
        # _apply_geometry。这里放 before_show 不行 —— 那时窗口还没真正
        # 显示，SetWindowPos 会被随后的显示流程覆盖掉（踩过）。

        # 关窗口时不退出，隐藏到托盘（和老 Tk 版一致）。
        # 只在 main() 里开启：测试会自己 create_window 并 destroy，
        # 装上托盘会让 destroy 被拦截（踩过）。
        self.window.events.closing += self._on_closing
        # 托盘要在 WebView2 初始化**之前**建：WebView2 会在主线程上
        # 起自己的 COM 消息循环，之后再建 pystray 的窗会被卡住
        # （踩过：hwnd=None，Shell_NotifyIcon 返回 0）
        return self.window

    def _tray_alive(self) -> bool:
        """
        托盘图标是否真的挂在托盘区。

        不能只看 _tray 对象是否存在：对象建好了不代表图标挂上了
        （窗口句柄还没建、或者 Shell_NotifyIcon 失败）。图标挂不上时
        如果照样把窗口藏起来，用户会既看不到窗口也找不到托盘，
        只能去任务管理器结束进程。所以这里问系统要一次真实状态。
        """
        t = getattr(self, "_tray", None)
        if t is None:
            return False
        try:
            # pystray 建好消息窗口 = 图标能挂上去；_hwnd 为空说明
            # run() 卡在建窗口那步，图标根本不在托盘区
            hwnd = getattr(t, "_hwnd", None)
            if not hwnd:
                return False
            # 窗口在不算数，得让 Shell_NotifyIcon 确认图标真的在托盘里
            from pystray._win32 import win32
            import ctypes
            data = win32.NOTIFYICONDATAW(
                cbSize=ctypes.sizeof(win32.NOTIFYICONDATAW),
                hWnd=int(hwnd), hID=id(t), uFlags=0)
            return bool(win32.Shell_NotifyIcon(win32.NIM_MODIFY, data))
        except Exception:
            return False

    def _on_closing(self):
        """
        点 × ：隐藏到托盘，不退出。

        真退出只有两条路：托盘菜单的「退出」，或托盘不可用时的原行为。
        托盘没启动起来就直接放行，否则用户会打不开也关不掉（血案）。

        **程序化销毁必须绕过这里**：测试和退出流程会调 window.destroy()，
        被拦下来会卡住（踩过：i18n 测试 160 秒超时后关不掉窗口）。
        """
        if getattr(self, "_force_destroy", False):
            return True
        # 只有托盘图标**真的挂上去了**才拦关闭。
        # 只看 _tray 不为 None 不够：exe 里 pystray 的 run() 会卡住，
        # 对象建好了但图标没出现，这时拦下关闭会让用户既关不掉也找不回来。
        if not self._tray_alive():
            return True
        try:
            self.window.hide()
            if self._tray:
                self._tray.notify("VidSlim 仍在后台运行", "点托盘图标可以重新打开")
        except Exception:
            pass
        return False

    def on_loaded(self) -> None:
        """
        页面加载完再推第一份快照。

        每一步都单独 try：任何一步抛异常都不该拖累后面的 ——
        以前 enable_resize 里一个 logger.info 写错，连托盘和缩放
        一起没了（踩过）。
        """
        # 用户能看到的"界面出现"大致就是这一刻（DOM 已就绪、首屏可绘制）
        logger.boot_mark("page loaded")
        for step in (self.enable_resize,
                     lambda: self.bridge.attach_window(self),
                     # 位置校正必须在 attach_window 之后：那时才拿得到主窗口句柄
                     self._apply_geometry,
                     self._bind_window_drop,
                     self.bridge.push_now,
                     self.bridge.start_push,
                     self.bridge.maybe_resume_on_start):
            try:
                step()
            except Exception:
                logger.warn("on_loaded step failed: "
                            + getattr(step, "__name__", "?")
                            + "\n" + traceback.format_exc(limit=2))

    def _bind_window_drop(self) -> None:
        """
        绑窗口的文件拖放（把文件夹/视频文件从资源管理器拖进窗口）。

        必须用 pywebview 的 DOM API（`window.dom.get_element().on('drop', ...)`）：
        只有它绑的事件，pywebview 才会把 dataTransfer.files 的真实路径
        通过额外对象传给 Python（`file['pywebviewFullPath']`）。
        前端自己 addEventListener('drop') 拿不到路径 —— WebView2 里
        没有 File.path（2026-12-18 核对过 api.js / util.py 的实现）。

        拖进来之后交给 bridge.handle_drop(paths)，由它决定走哪条流程
        （文件夹 → 添加路径；视频文件 → 建任务弹窗）。

        挂在 **window**（document 根）上而不是某个具体元素：拖拽可能落在
        窗口任意位置。前端那边另有 dragover 的 preventDefault 防止浏览器
        默认行为（导航到被拖入的文件），见 web/bridge.js 的 initDropGuard。
        """
        win = getattr(self, "window", None)
        if win is None:
            return
        try:
            dom = getattr(win, "dom", None)
            if dom is None:
                return
            target = dom.get_element("body")
            if target is None:
                return

            def _on_drop(e):
                try:
                    paths = []
                    for f in ((e or {}).get("dataTransfer") or {}).get(
                            "files", []) or []:
                        p = f.get("pywebviewFullPath") or ""
                        if p:
                            paths.append(p)
                    if not paths:
                        return
                    self.bridge.handle_drop(paths)
                except Exception:
                    logger.warn("window drop failed: "
                                + traceback.format_exc(limit=2))

            target.on("drop", _on_drop)
        except Exception:
            logger.warn("bind window drop failed: "
                        + traceback.format_exc(limit=2))


    @staticmethod
    def _make_tray_image(size: int = 64):
        """
        托盘图标：直接用与侧边栏 Logo、exe 图标同一份 ico（vidslim/app.ico）。

        ico 自带 16~256 全档，pystray 要多大就给多大，不用自己画 ——
        手绘版和原图总有偏差（斜边、内槽、弧线都要一条条对），没必要。
        ico 缺失时退回最小可用图形，保证托盘不至于没有图标。
        """
        try:
            from PIL import Image
        except ImportError:
            return None

        # 打包后 ico 在 _MEIPASS/vidslim/ 下；源码运行时就在包目录里
        base = getattr(sys, "_MEIPASS", None)
        path = (os.path.join(base, "vidslim", "app.ico") if base
                else os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "app.ico"))
        if os.path.exists(path):
            try:
                im = Image.open(path)
                im.size = (size, size)      # ico 里挑最接近的一档
                im.load()
                return im.convert("RGBA")
            except Exception:
                logger.warn("托盘图标读取失败，改用简画笔\n"
                            + traceback.format_exc(limit=2))

        # 退路：蓝底圆角 + 白 V，只有形状没有细节
        try:
            from PIL import ImageDraw
        except ImportError:
            return None
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([1, 1, size - 2, size - 2],
                            radius=max(2, int(size * 0.22)), fill="#0e7ff0")
        m = size * 0.04
        w = size * 0.30
        d.polygon([(m + size * 0.10, m + size * 0.10),
                   (size - m - size * 0.10, m + size * 0.10),
                   (size / 2, size * 0.56)], fill="#ffffff")
        d.polygon([(m + size * 0.10 + w, m + size * 0.10),
                   (size - m - size * 0.10 - w, m + size * 0.10),
                   (size / 2, size * 0.44)], fill=(0, 0, 0, 0))
        return img

    def setup_tray(self) -> None:
        """
        常驻系统托盘。关窗口只是隐藏，真退出走托盘菜单。

        关窗口后程序常驻托盘，托盘图标是程序的最小入口。
        菜单回调跑在 pystray 自己的线程里，所以一律用 _ui_call 排回主线程。
        """
        try:
            import pystray
        except Exception:
            logger.warn("pystray 不可用，托盘不启动\n"
                        + traceback.format_exc(limit=3))
            return

        image = self._make_tray_image()
        if image is None:
            logger.warn("托盘图标生成失败（PIL 缺失？）")
            return

        menu = pystray.Menu(
            # 状态行放最上面：一眼能看到现在在干什么，
            # 而不是夹在「显示主界面」和「开始压缩」之间像条分割线。
            # 只读，不可点击。文本由 _tray_status_text 现算 ——
            # pystray 每次弹菜单都会调一次 text，所以不用自己刷新。
            pystray.MenuItem(self._tray_status_text, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(i18n.t("tray.show"), self._tray_show,
                             default=True),
            pystray.MenuItem(i18n.t("toolbar.start"), self._tray_start),
            pystray.MenuItem(i18n.t("tray.pause"), self._tray_pause),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(i18n.t("tray.quit"), self._tray_quit),
        )
        try:
            self._tray = pystray.Icon("VidSlim", image, config.APP_TITLE, menu)
            th = threading.Thread(target=self._run_tray, daemon=True,
                                  name="vidslim-tray")
            th.start()
        except Exception:
            logger.warn("托盘启动失败: " + traceback.format_exc(limit=2))

    def _tray_status_text(self, *_a) -> str:
        """
        托盘菜单里那行只读状态的文本，每次弹菜单时现算。

        三种情况：
          已暂停        引擎处于暂停
          空闲中        没有任务在跑（做完、没开始、或者停了）
          X/Y           正在压，X 是已完成（含失败），Y 是总数

        **不主动定时刷新**：菜单是弹出的，弹出那一刻取的就是最新值，
        再挂个定时器纯属浪费。
        """
        try:
            snap = self.engine.snapshot()
        except Exception:
            return i18n.t("tray.status.idle")
        try:
            if snap.get("paused"):
                return i18n.t("tray.status.paused")
            if not snap.get("running"):
                return i18n.t("tray.status.idle")
            total = int(snap.get("total") or 0)
            done = int(snap.get("done") or 0) + int(snap.get("failed") or 0)
            if total <= 0:
                return i18n.t("tray.status.idle")
            return i18n.t("tray.status.progress", done=done, total=total)
        except Exception:
            return i18n.t("tray.status.idle")

    def _run_tray(self) -> None:
        """
        托盘主循环。

        pystray 的文档要求 run() 在主线程调用，但主线程被 pywebview
        占着（webview.start() 是阻塞的）。所以这里用 run_detached()：
        它自己起线程建消息窗口并跑循环，图标能正常挂到托盘区。

        注意**不要**自己再泵一次消息：run_detached 内部已经起线程跑
        _run()，外面再泵会变成两个消息循环抢同一个图标（踩过：
        _hwnd 为 None → Shell_NotifyIcon 返回 0 → 图标不出现）。
        """
        try:
            self._tray.run()
            logger.warn("tray: run() returned")
        except BaseException:
            logger.warn("托盘循环异常: " + traceback.format_exc(limit=3))

    def _ui_call(self, fn) -> None:
        """把 fn 排进主线程。用窗口的 events 队列最省事：借 bridge 的定时器。"""
        try:
            if self.window:
                self.window.evaluate_js("1")  # 探活，窗口没了就别折腾
            threading.Thread(target=fn, daemon=True).start()
        except Exception:
            pass

    # 托盘菜单回调：跑在 pystray 的线程里，一律转交 _do_* 处理
    def _tray_show(self, *_a) -> None:
        self._ui_call(self._do_show)

    def _tray_start(self, *_a) -> None:
        self._ui_call(self._do_start)

    def _tray_pause(self, *_a) -> None:
        self._ui_call(self._do_pause)

    def _tray_quit(self, *_a) -> None:
        self._ui_call(self._do_quit)

    def _do_show(self) -> None:
        try:
            if self.window:
                self.window.show()
                # 这里**不能**无条件 restore()：它的本意是从"最小化"恢复，
                # 但会把"最大化"也一并还原掉 —— 表现为从托盘打开后窗口
                # 变成原来大小，而界面按钮还画着"最大化"的图标（踩过）。
                # 只在最小化时才还原。
                try:
                    import ctypes
                    hwnd = getattr(self.bridge, "_win_hwnd", 0)
                    if hwnd and ctypes.windll.user32.IsIconic(
                            ctypes.c_void_p(hwnd)):
                        self.window.restore()
                except Exception:
                    pass
                # 窗口重新显示后，把最大化按钮的图标同步成真实状态
                try:
                    self.window.evaluate_js(
                        "window.refreshMaxButton && window.refreshMaxButton()")
                except Exception:
                    pass
        except Exception:
            pass

    def _do_start(self) -> None:
        try:
            self.engine.start()
        except Exception:
            logger.warn("tray start failed")

    def _do_pause(self) -> None:
        try:
            if self.engine.is_paused:
                self.engine.resume()
            else:
                self.engine.pause()
        except Exception:
            logger.warn("tray pause failed")

    def _apply_geometry(self) -> None:
        """
        把 create_window 的尺寸精确落到 Windows 的外部矩形上。

        见 create_window 里的说明：create_window 按客户区算，
        我们要的是 GetWindowRect 那个外部尺寸，两者在无边框窗口上
        也差一圈边框。这里用 SetWindowPos 直接给定 x/y/w/h。
        """
        try:
            geo = getattr(self, "_geom", None)
            if not geo:
                return
            hwnd = self.bridge._hwnd() if self.bridge else 0
            if not hwnd:
                return
            import ctypes
            u32 = ctypes.windll.user32
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            gx, gy, gw, gh = geo
            u32.SetWindowPos(ctypes.c_void_p(hwnd), None,
                             int(gx), int(gy), int(gw), int(gh),
                             SWP_NOZORDER | SWP_NOACTIVATE)
        except Exception:
            pass

    def _remember_geometry(self) -> None:
        """
        退出前把窗口位置和大小记下来，下次开在同一处。

        用 Win32 的 GetWindowRect 而不是 pywebview 的 width/height：
        无边框窗口上后者算的是客户区，和我们 create_window 时传的外部
        尺寸差一圈（见 bridge.window_rect 的说明）。

        最大化时不记 —— 记下来的是"最大化那块屏的尺寸"，下次还原出来
        就是个占满屏幕的普通窗口，比不记还怪。这时候保留上一次的值。
        """
        try:
            hwnd = self.bridge._hwnd() if self.bridge else 0
            if not hwnd:
                return
            import ctypes
            import ctypes.wintypes as wt
            u32 = ctypes.windll.user32
            if u32.IsZoomed(ctypes.c_void_p(hwnd)):
                return
            if u32.IsIconic(ctypes.c_void_p(hwnd)):
                return
            r = wt.RECT()
            if not u32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
                return
            from . import wingeom
            wingeom.save(r.left, r.top,
                         r.right - r.left, r.bottom - r.top)
        except Exception:
            try:
                logger.warn("记住窗口几何失败")
            except Exception:
                pass

    def _do_quit(self) -> None:
        """托盘菜单「退出」：先停托盘，再关窗口。

        也会被 single.py 的「正常退出」口令回调（契约脚本用），
        两条路共用这里的清理步骤：记住窗口几何、停托盘、Destroy 窗口。
        """
        self._remember_geometry()
        try:
            if getattr(self, "_tray_stop", None):
                self._tray_stop.set()
            if getattr(self, "_tray", None):
                self._tray.stop()
        except Exception:
            pass
        try:
            self._force_destroy = True
            if self.window:
                self.window.destroy()
        except Exception:
            pass

    # ---- 自动关机回调（autoshutdown.AutoShutdown 调这些）----
    #
    # 都是"把一句话/一个数字送到界面上"，不做任何判断 ——
    # 什么时候该倒计时、什么时候关机，全在 autoshutdown.py 里。

    def show_status_line(self, text: str) -> None:
        """在界面底部说一句话（倒计时开始 / 已取消 / 正在关机）。"""
        self._send_js("autoshutdownText", text)

    def show_autoshutdown_countdown(self, seconds: int) -> None:
        """把剩余秒数推给界面，界面自己更新倒计时条。"""
        self._send_js("autoshutdownLeft", seconds)

    def _send_js(self, fn: str, arg) -> None:
        """调界面上的 window.VS.<fn>(arg)。窗口没了就静默跳过。"""
        if not self.window:
            return
        try:
            payload = json.dumps(arg, ensure_ascii=False)
            self.window.evaluate_js(
                f"window.VS && VS.{fn} && VS.{fn}({payload})")
        except Exception:
            pass

    def _shutdown_quietly(self) -> None:
        """退出窗口，不等任何确认。自动关机倒计时到点时调这个。

        真正的收尾（停推送线程、释放单实例守卫、写退出日志）在 main() 的
        finally 里，销毁窗口后 webview.start() 返回就会走到那里。
        这里**不要**重复做那些 —— 两处都做会让守卫提前 close，
        新进程抢占时判定出错（历史问题）。
        """
        self._shutdown_quietly_flag = True
        self._remember_geometry()
        try:
            self._force_destroy = True
            if self.window:
                self.window.destroy()
        except Exception:
            pass

    def enable_resize(self) -> None:
        """
        **已停用**：不再给窗口加 WS_THICKFRAME。

        原来加它是为了恢复系统的边缘缩放热区，代价是 Windows 按系统度量
        留一圈非客户区（深灰色带），而且会让 WebView2 子窗口在拖拽时定位
        出错 —— 表现为内容乱画、只渲染一角，反复出现且很难查。

        现在缩放改由页面自绘热区实现（见 app.js 的 bindEdgeResize），
        系统热区用不上，窗口保持干净的 FormBorderStyle.None 即可。
        这个方法保留成空壳，是因为 on_loaded 的步骤列表里还引用着它。
        """
        return None

    def _enable_resize_legacy(self) -> None:
        """旧实现，留档备查，不要调用。"""
        if not self.window:
            return
        try:
            import ctypes
            hwnd = self._hwnd()
            if not hwnd:
                logger.warn("enable_resize: 拿不到窗口句柄")
                return

            user32 = ctypes.windll.user32
            GWL_STYLE = -16
            WS_THICKFRAME = 0x00040000
            WS_MAXIMIZEBOX = 0x00010000

            style = user32.GetWindowLongW(hwnd, GWL_STYLE)
            new_style = style | WS_THICKFRAME | WS_MAXIMIZEBOX
            if new_style == style:
                return
            user32.SetWindowLongW(hwnd, GWL_STYLE, new_style)
            # 改样式后必须让窗口重算边框，否则热区不生效
            SWP_NOSIZE = 0x0001
            SWP_NOMOVE = 0x0002
            SWP_NOZORDER = 0x0004
            SWP_FRAMECHANGED = 0x0020
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                                SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER
                                | SWP_FRAMECHANGED)
            logger.info("frameless 窗口已补上 WS_THICKFRAME（可拖边缩放）")
        except Exception:
            logger.warn("enable_resize failed: " + traceback.format_exc(limit=2))

    def _hwnd(self) -> int:
        """取底层 Win32 窗口句柄。pywebview 没公开，只能顺着内部对象拿。"""
        try:
            return int(self.window.gui.hwnd)   # type: ignore[attr-defined]
        except Exception:
            pass
        try:
            import ctypes
            user32 = ctypes.windll.user32
            # 退路：按标题找
            found = []

            def cb(h, _):
                buf = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(h, buf, 256)
                if buf.value == "VidSlim" and user32.IsWindowVisible(h):
                    found.append(h)
                return 1

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p,
                                             ctypes.c_void_p)
            user32.EnumWindows(WNDENUMPROC(cb), 0)
            return found[0] if found else 0
        except Exception:
            return 0

    def bring_to_front(self) -> None:
        """
        有人又点了启动图标：把这个窗口叫到前面。

        单实例冲突时会从另一个进程的线程调进来，所以不能直接碰窗体，
        要转回 UI 线程执行。
        """
        if not self.window:
            return
        try:
            self.window.restore()
            self.window.show()
        except Exception:
            pass

    def run(self) -> None:
        """窗口已在 create_window() 建好，这里只挂事件并进入消息循环。"""
        webview = _webview()
        self.window.events.loaded += self.on_loaded
        webview.start(debug=config.WEBVIEW_DEBUG)


def _harden_webview2() -> None:
    """
    基础反调试：关掉 WebView2 的开发者工具与右键菜单。

    必须在 **WebView2 创建之前**设置 —— 它只在初始化时读一次环境变量，
    窗口建好再设就无效了。

    关掉的两项：
      · WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS 里的
        --disable-features=... 与 --disable-dev-tools
        让 F12 / Ctrl+Shift+I 打不开检查器
      · AreDevToolsEnabled 由下面的 --disable-dev-tools 覆盖

    说明：这类手段**只能提高门槛，不是安全边界** ——
    有管理员权限的人仍可附调试器、改内存、替换文件。
    真正的保护应放在业务侧（校验产物、不把敏感逻辑放前端），
    这里只是让普通用户不会随手打开控制台改界面。
    """
    if os.environ.get("VIDSLIM_ALLOW_DEVTOOLS", "") == "1":
        return                                  # 排错时可用环境变量放开
    flags = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "")
    extra = "--disable-dev-tools --disable-features=msWebOOUI,msPdfOOUI"
    if "--disable-dev-tools" in flags:
        return                                  # 已经设过，别重复叠加
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
        (flags + " " + extra).strip() if flags else extra)


WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_DOWNLOAD_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124701"


def detect_webview2() -> str:
    """返回已安装的 WebView2 运行时版本号；找不到返回空串。

    检测顺序：注册表（64 位 / 32 位 / 当前用户）→ 安装目录兜底。
    注册表是微软官方推荐的方式（EdgeUpdate 的 pv 值）；路径检查只作兜底，
    覆盖注册表被清理但文件还在的情况。
    """
    try:
        import winreg
    except Exception:
        return ""
    sub = "SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\" + WEBVIEW2_GUID
    sub_wow = ("SOFTWARE\\WOW6432Node\\Microsoft\\EdgeUpdate\\Clients\\"
               + WEBVIEW2_GUID)
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, sub_wow),
                       (winreg.HKEY_LOCAL_MACHINE, sub),
                       (winreg.HKEY_CURRENT_USER, sub)):
        try:
            with winreg.OpenKey(root, path) as key:
                pv, _ = winreg.QueryValueEx(key, "pv")
            pv = str(pv or "").strip()
            if pv and pv != "0.0.0.0":
                return pv
        except OSError:
            continue
        except Exception:
            continue
    for base in (os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("ProgramFiles")):
        if not base:
            continue
        d = os.path.join(base, "Microsoft", "EdgeWebView", "Application")
        try:
            if os.path.isdir(d):
                vers = [x for x in os.listdir(d) if x[:1].isdigit()]
                if vers:
                    return sorted(vers)[-1]
        except OSError:
            continue
    return ""


def _check_webview2_or_explain() -> bool:
    """启动时确认 WebView2 运行时存在。

    缺了它界面会退到 IE 内核（pywebview 的 mshtml 分支）——窗口能开，但
    ES6 脚本跑不动，表现为白窗且没有任何提示（--noconsole 下连日志都看不见）。
    所以必须在建窗口之前用原生 MessageBox 拦下。

    返回 True 表示可以继续建窗口。
    """
    version = detect_webview2()
    if version:
        logger.boot_mark("webview2 ok (%s)" % version)
        return True

    logger.warn("WebView2 运行时未安装")
    _alert(i18n.t("error.webview2_title"),
           i18n.t("error.webview2_body", url=WEBVIEW2_DOWNLOAD_URL))
    return False


def _check_ffmpeg_or_explain() -> bool:
    """
    启动时确认 ffmpeg / ffprobe 真的能跑，不能跑就明确告诉用户怎么办。

    为什么必须在启动时查，而不是等到点「开始」：
    本程序不捆绑 ffmpeg，用户拿到的是一个空 bin 目录。以前没有任何前置
    检查，界面照常打开、路径能加、扫描也行 —— 直到点开始压缩才失败，
    而且错误埋在日志里，用户完全不知道是"少放了两个 exe"
    。

    返回 True 表示可以继续启动。
    """
    import subprocess

    missing = []
    for name, path in (("ffmpeg", config.FFMPEG), ("ffprobe", config.FFPROBE)):
        try:
            res = subprocess.run([path, "-version"], capture_output=True,
                                 timeout=20)
            if res.returncode != 0:
                missing.append(name)
        except Exception:
            missing.append(name)

    if not missing:
        return True

    # 不再弹 MessageBox 退出：界面照常打开，由「应用设置 → 环境检查」卡片
    # 给出下载/安装引导（2026-12-27 起）。这里只记日志。
    logger.warn("ffmpeg 自检未通过：%s" % ", ".join(missing))
    return False


def main() -> int:
    # 单实例：已经有窗口在跑就把那个叫到前面，本进程退出。
    # 两个实例会抢同一份 state.json 和同一个输出目录。
    # 必须在导入 pywebview / .NET 之前把主线程设成 STA，否则 WebView2 初始化失败。
    _ensure_sta()
    logger.boot_mark("sta ready")

    # 反调试要在 WebView2 初始化之前设，放在这里最稳（见函数注释）
    _harden_webview2()
    logger.boot_mark("webview hardened")

    guard = single.SingleInstance()
    if not guard.acquire():
        # acquire() 内部已经通知了已有实例把窗口叫到前面（见 single.py
        # 的 _notify_existing）。本进程直接退出，否则两个实例会抢同一份
        # state.json 和输出目录。
        #
        # 注意顺序：这里必须在 logger.init 之前返回。否则第二个实例会把
        # session.log 冲掉，真正的闪退现场反而没了（原 tkinter 版踩过）。
        return 0

    crash_log = logger.init("web")
    logger.boot_mark("logger ready")

    # WebView2 必须在建窗口之前确认：缺了它界面会退到 IE 内核 → 白窗无提示。
    if not _check_webview2_or_explain():
        guard.close()
        logger.shutdown("webview2 missing")
        return 1

    # ffmpeg 自检不阻塞启动：缺了界面照常开，由「设置 → 环境检查」引导下载。
    # 开始压缩按钮会被禁用（见 bridge.snapshot 的 env.ready）。
    if _check_ffmpeg_or_explain():
        logger.boot_mark("ffmpeg ok")
    else:
        logger.boot_mark("ffmpeg missing (界面已打开，等待安装引导)")

    app = WebApp()
    app._want_tray = True   # 真正运行时才装托盘
    logger.boot_mark("app constructed")

    # 必须早于 create_window：WebView2 初始化之后再建托盘会失败
    app.setup_tray()
    logger.boot_mark("tray ready")
    try:
        app.create_window()
        logger.boot_mark("window created")
    except Exception as exc:
        logger.exception(exc, where="web init")
        guard.close()
        logger.shutdown("startup failed")
        _alert(i18n.t("error.startup"), str(exc))
        return 1

    guard.set_handler(app.bring_to_front)
    # 迭代/测试脚本发「正常退出」口令时走真正的退出流程，而不是被强杀。
    # 回调与托盘「退出」复用同一条路径（_do_quit）。
    guard.set_quit_handler(app._do_quit)
    try:
        app.run()
    except Exception as exc:
        logger.exception(exc, where="web run")
        return 1
    finally:
        app.bridge.stop_push()
        guard.close()
        logger.shutdown("normal exit")
    return 0

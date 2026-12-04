# -*- coding: utf-8 -*-
"""
配置窗口（压缩规则）。

范围：
  - **只做压缩参数**。筛选条件还没定，不做。
  - **全局一套规则**；单路径临时覆盖只在右键菜单留口子，本次不实现逻辑。
  - 并发/性能/编码器不在这里 —— 那属于「应用配置」，是另一个入口。
  - 参数名用**名词短语**（"音频码率"而不是"声音质量"），解释放在 ⓘ 里，
    用陈述句、书面语，只讲这个参数是什么、影响什么（不写口语、不加语气词）。

交互约定：
  - 左边列表选规则，右边改参数；改动**先落在内存对象上**，点「保存」
    才写 rules.json 并触发重新扫描。
  - 「取消」会重新读盘，把所有临时改动丢掉 —— 包括中途新建/删除的规则。
  - 说明文字平时不显示，鼠标悬停在「ⓘ」上才临时展开（见 Tip）。
"""

import time
import tkinter as tk
from tkinter import font as tkfont
from typing import Callable, List, Optional, Tuple

from . import i18n, presets
from .gui import ACCENT, ACCENT_HOVER, BG, BG_HEAD, BG_PANEL, BORDER, FG, FG_DIM, FONT
from .widgets import FlatButton, wrap_text

# 下拉框统一的宽度（字符）
CHOICE_W = 16


class Tip:
    """
    鼠标悬停在「ⓘ」上时弹出的说明框。

    为什么全窗口只用一个浮动窗口（而不是每个图标各建一个 Toplevel）：
    每个各建的话，窗口关闭时很容易漏销毁几个，留下一堆孤儿窗口挂在桌面上；
    共用还能避免快速划过多图标时反复创建、闪烁。

    两个细节：
      · `overrideredirect(True)` + `-topmost`：不占任务栏、不抢焦点，
        模态窗口（grab_set）下也不会把焦点抢走
      · 位置要**夹回屏幕内**：最后一行（跳过/保留门槛）下面的空间可能不够，
        这时改成往上弹
    """

    DELAY_MS = 260      # 悬停多久才弹（太短会在划过时闪）

    # 说明文字的手工换行宽度（像素）。不用 Tk 的 wraplength ——
    # 它只认空格断行，中文会断得长短不齐（见 widgets.wrap_text 的说明）
    WRAP_WIDTH = 340

    def __init__(self, master: tk.Misc):
        self.master = master
        self._win: Optional[tk.Toplevel] = None
        self._label: Optional[tk.Label] = None
        self._after_id: Optional[str] = None
        self._font = tkfont.Font(font=FONT)

    # ---- 对外的挂载 ----

    def attach(self, widget: tk.Widget, text) -> None:
        """text 可以是字符串，也可以是返回字符串的函数（需要动态内容时）。"""
        # 存一份在控件上：截图脚本和排查时可以取到，不用去翻闭包
        try:
            widget.tip_text = text
        except Exception:
            pass
        widget.bind("<Enter>", lambda _e: self._schedule(widget, text), add="+")
        widget.bind("<Leave>", lambda _e: self.hide(), add="+")

    def hide(self) -> None:
        if self._after_id is not None:
            try:
                self.master.after_cancel(self._after_id)
            except (tk.TclError, ValueError):
                pass
            self._after_id = None
        if self._win is not None:
            self._win.withdraw()

    def destroy(self) -> None:
        self.hide()
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None
            self._label = None

    # ---- 内部 ----

    def _schedule(self, widget: tk.Widget, text) -> None:
        self.hide()
        self._after_id = self.master.after(
            self.DELAY_MS, lambda: self._show(widget, text))

    def _ensure_window(self) -> None:
        if self._win is not None:
            return
        self._win = tk.Toplevel(self.master)
        self._win.overrideredirect(True)
        self._win.configure(bg=BORDER)          # 1px 边框靠底色露出来
        self._label = tk.Label(
            self._win, text="", font=self._font, bg=BG_HEAD, fg=FG,
            justify="left", anchor="w", wraplength=0,   # 0 = 关掉 Tk 自动断行
            padx=11, pady=9,
        )
        self._label.pack(padx=1, pady=1)
        try:
            self._win.attributes("-topmost", True)
        except tk.TclError:
            pass

    def _show(self, widget: tk.Widget, text) -> None:
        self._after_id = None
        try:
            content = text() if callable(text) else str(text)
        except Exception:
            return
        if not content:
            return
        if not widget.winfo_exists():
            return

        self._ensure_window()
        assert self._label is not None
        self._label.configure(
            text=wrap_text(content, self._font, self.WRAP_WIDTH))
        self._win.update_idletasks()

        width = self._win.winfo_reqwidth()
        height = self._win.winfo_reqheight()

        # 从图标**侧面**弹出，不从正下方 —— 正下方会盖住这一项自己的控件，
        # 用户一边看说明一边看不到当前选的是什么值。
        anchor_x = widget.winfo_rootx()
        anchor_y = widget.winfo_rooty()
        screen_w = self._win.winfo_screenwidth()
        screen_h = self._win.winfo_screenheight()

        x = anchor_x + widget.winfo_width() + 6
        if x + width > screen_w - 8:
            x = anchor_x - width - 6          # 右边放不下就往左展开
        x = max(8, x)
        y = anchor_y + 2

        if y + height > screen_h - 48:
            y = max(8, screen_h - height - 48)

        self._win.geometry(f"+{x}+{y}")
        self._win.deiconify()
        try:
            self._win.lift()
        except tk.TclError:
            pass


def modal_confirm(parent: tk.Misc, title: str, message: str,
                  ok_text: str = i18n.t("common.ok"),
                  cancel_text: Optional[str] = None) -> bool:
    """
    深色确认框，**居中于 parent**（不是屏幕中央）。

    不用 messagebox 的两个原因：
      · 原生对话框是系统浅色，在这个深色界面里白得刺眼；
      · 它只会相对父窗口左上角摆，窗口被拖到屏幕边上时会离得很远。

    抽成模块级函数是为了让「应用配置」窗口也能用（那边没有
    ConfigWindow 的 _mini_button 和 self.win）。
    """
    dialog = tk.Toplevel(parent)
    dialog.title(title)
    dialog.configure(bg=BG)
    dialog.resizable(False, False)
    dialog.transient(parent)

    answer = {"ok": False}

    tk.Label(dialog, text=wrap_text(message, FONT, 380), font=FONT, bg=BG, fg=FG,
             justify="left", anchor="w", wraplength=0,
             padx=20, pady=18).pack(fill="both", expand=True)

    row = tk.Frame(dialog, bg=BG)
    row.pack(fill="x", padx=20, pady=(0, 16))

    def close(ok: bool) -> None:
        answer["ok"] = ok
        try:
            dialog.grab_release()
        except tk.TclError:
            pass
        dialog.destroy()

    def button(text: str, command, accent: bool = False) -> FlatButton:
        return FlatButton(
            row, text=text, command=command, font=FONT,
            bg=ACCENT if accent else BG_HEAD,
            fg="#ffffff" if accent else FG,
            hover_bg=ACCENT_HOVER if accent else BORDER,
            hover_fg="#ffffff" if accent else FG,
            padx=12, pady=4,
        )

    if cancel_text:
        button(cancel_text, lambda: close(False)).pack(side="right")
    ok_btn = button(ok_text, lambda: close(True), accent=True)
    ok_btn.pack(side="right", padx=(0, 8) if cancel_text else 0)

    dialog.protocol("WM_DELETE_WINDOW", lambda: close(False))
    dialog.bind("<Escape>", lambda _e: close(False))
    dialog.bind("<Return>", lambda _e: close(True))

    dialog.update_idletasks()
    width = dialog.winfo_reqwidth()
    height = dialog.winfo_reqheight()
    win_x, win_y = parent.winfo_rootx(), parent.winfo_rooty()
    win_w, win_h = parent.winfo_width(), parent.winfo_height()
    x = win_x + (win_w - width) // 2
    y = win_y + (win_h - height) // 2
    screen_w = dialog.winfo_screenwidth()
    screen_h = dialog.winfo_screenheight()
    x = max(8, min(x, screen_w - width - 8))
    y = max(8, min(y, screen_h - height - 48))

    # ⚠️ Tk 的 geometry("+x+y") 摆的是**窗口外框**，而 winfo_rootx() 读的是
    # **客户区**，两者差一个标题栏 + 边框（DPI 缩放不同还不一样）。
    # 所以先摆一次、量出偏差、再摆一次 —— 不能靠猜装饰尺寸。
    dialog.geometry(f"+{x}+{y}")
    dialog.deiconify()
    dialog.update()
    real_x, real_y = dialog.winfo_rootx(), dialog.winfo_rooty()
    if (real_x, real_y) != (x, y):
        dialog.geometry(f"+{x - (real_x - x)}+{y - (real_y - y)}")

    dialog.grab_set()
    ok_btn.focus_set()
    try:
        parent.wait_window(dialog)
    finally:
        # Tk 的 grab 是"最后一个生效"，对话框释放后不会自动还原，
        # 这里要把父窗口的模态重新装上，否则它就不是模态的了
        try:
            parent.grab_set()
        except tk.TclError:
            pass
    return answer["ok"]


class Choice(tk.Frame):
    """
    一个"按钮 + 弹出菜单"的下拉框。

    不用 ttk.Combobox 是因为它在深色主题下没法彻底改色（下拉列表那一块
    永远是系统色），在这个界面里会像贴了张白纸。tk.Menu 则完全可控，
    风格和右键菜单一致。
    """

    def __init__(self, parent, options: List[Tuple[str, object]],
                 value, on_change: Optional[Callable[[object], None]] = None,
                 width: int = CHOICE_W):
        super().__init__(parent, bg=BG)

        self._items = list(options)
        self._value = value
        self._on_change = on_change
        self._menu: Optional[tk.Menu] = None

        self._btn = FlatButton(
            self, text=self._label_for(value), command=self._popup,
            font=FONT, bg=BG_HEAD, fg=FG,
            hover_bg=BORDER, hover_fg=FG,
            padx=8, pady=4, width=width, text_anchor="w",
        )
        self._btn.pack(fill="x")

    # ---- 内部 ----

    def _label_for(self, value) -> str:
        for label, val in self._items:
            if val == value:
                return label
        return str(value)

    def _popup(self) -> None:
        menu = tk.Menu(self, tearoff=0, bg=BG_PANEL, fg=FG,
                       activebackground=ACCENT, activeforeground="#ffffff",
                       font=FONT, bd=0)
        # 不加"● / 全角空格"之类的前缀标记：两种前缀的实际宽度不一样，
        # 菜单项的文字起始位置会差几像素，看着就是不齐。
        # 当前选中的值按钮上已经写了，菜单里不需要再标一次。
        for label, val in self._items:
            menu.add_command(label=label,
                             command=lambda v=val: self.set(v))
        self._menu = menu
        try:
            menu.tk_popup(self._btn.winfo_rootx(),
                          self._btn.winfo_rooty() + self._btn.winfo_height())
        finally:
            menu.grab_release()

    # ---- 对外 ----

    def get(self):
        return self._value

    def set(self, value, notify: bool = True) -> None:
        self._value = value
        self._btn.configure(text=self._label_for(value))
        if notify and self._on_change is not None:
            self._on_change(value)


class Segmented(tk.Frame):
    """一排互斥按钮（画质档位用），选中的那个填成主题蓝。"""

    def __init__(self, parent, options: List[Tuple[str, object]], value,
                 on_change: Optional[Callable[[object], None]] = None):
        super().__init__(parent, bg=BG)
        self._items = list(options)
        self._value = value
        self._on_change = on_change
        self._buttons = {}

        for label, val in self._items:
            btn = FlatButton(
                self, text=label, font=FONT, padx=10, pady=4,
                command=lambda v=val: self.set(v),
            )
            btn.pack(side="left", padx=(0, 4))
            self._buttons[val] = btn
        self._paint()

    def _paint(self) -> None:
        for val, btn in self._buttons.items():
            active = (val == self._value)
            btn.configure(bg=ACCENT if active else BG_HEAD,
                          fg="#ffffff" if active else FG)

    def get(self):
        return self._value

    def set(self, value, notify: bool = True) -> None:
        self._value = value
        self._paint()
        if notify and self._on_change is not None:
            self._on_change(value)


class ConfigWindow:
    """压缩规则配置窗口（模态）。"""

    def __init__(self, parent, engine, on_applied: Optional[Callable] = None):
        self.engine = engine
        self.store = engine.rules
        self.on_applied = on_applied

        # 打开时从磁盘重读一次：万一上次是异常退出，内存里的状态不可信
        self.store.load()
        self._original_active = self.store.active_id
        self.rule: presets.Rule = self.store.active()
        self._refreshing = False     # 程序化填控件时，别把值写回规则

        self.win = tk.Toplevel(parent)
        self.win.title(i18n.t("toolbar.rules"))
        self.win.configure(bg=BG)
        self.win.resizable(False, False)
        self.win.transient(parent)
        self.win.geometry(f"760x648+{max(0, parent.winfo_rootx() + 10)}+"
                          f"{max(0, parent.winfo_rooty() + 20)}")

        # 悬停说明框（全窗口共用一个，见 Tip）
        self._tip = Tip(self.win)

        self._build()
        self._refresh_list()
        self._bind_rule(self.rule)

        self.win.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.win.bind("<Escape>", lambda _e: self._on_cancel())
        self.win.grab_set()

    # ==================================================================
    # 界面
    # ==================================================================

    def _build(self) -> None:
        # ---- 标题 ----
        head = tk.Frame(self.win, bg=BG)
        head.pack(fill="x", padx=14, pady=(8, 4))
        tk.Label(head, text=i18n.t("rules.title"), font=FONT, bg=BG, fg=FG,
                 anchor="w").pack(side="left")
        tk.Label(head, text=i18n.t("rules.subtitle"),
                 font=FONT, bg=BG, fg=FG_DIM, anchor="w").pack(side="left", padx=(10, 0))

        # ---- 底部按钮 ----
        # **必须先于 body pack**：body 里参数区比窗口高的时候，后 pack 的
        # 会被直接挤出可见区域。按钮被吞掉是最不能接受的 —— 用户会以为
        # 界面坏了，连保存都没法点。
        foot = tk.Frame(self.win, bg=BG)
        foot.pack(side="bottom", fill="x", padx=14, pady=(6, 12))
        self._mini_button(foot, i18n.t("rules.restore"), self._on_restore).pack(side="left")
        self._mini_button(foot, i18n.t("common.save"), self._on_save,
                          accent=True).pack(side="right")
        self._mini_button(foot, i18n.t("common.cancel"), self._on_cancel).pack(side="right", padx=(0, 8))
        self._hint = tk.Label(foot, text="", font=FONT, bg=BG, fg=FG_DIM, anchor="w")
        self._hint.pack(side="left", padx=(12, 0), fill="x", expand=True)

        body = tk.Frame(self.win, bg=BG)
        body.pack(fill="both", expand=True, padx=14)

        # ---- 左：规则列表 ----
        left = tk.Frame(body, bg=BG, width=186)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)

        tk.Label(left, text=i18n.t("rules.list"), font=FONT, bg=BG, fg=FG_DIM,
                 anchor="w").pack(fill="x", pady=(0, 4))

        list_wrap = tk.Frame(left, bg=BORDER, padx=1, pady=1)
        list_wrap.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(
            list_wrap, font=FONT, bg=BG_PANEL, fg=FG,
            selectbackground=ACCENT, selectforeground="#ffffff",
            relief="flat", bd=0, highlightthickness=0,
            activestyle="none", exportselection=False,
        )
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", self._on_pick)

        btns = tk.Frame(left, bg=BG)
        btns.pack(fill="x", pady=(8, 0))
        self._mini_button(btns, i18n.t("rules.new"), self._on_new).pack(side="left", padx=(0, 4))
        self._mini_button(btns, i18n.t("rules.duplicate"), self._on_clone).pack(side="left", padx=(0, 4))
        self._mini_button(btns, i18n.t("rules.delete"), self._on_delete).pack(side="left")
        self._count_label = tk.Label(left, text="", font=FONT, bg=BG, fg=FG_DIM,
                                     anchor="w")
        self._count_label.pack(fill="x", pady=(6, 0))

        # ---- 右：参数 ----
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(16, 0))

        name_row = tk.Frame(right, bg=BG)
        name_row.pack(fill="x", pady=(0, 8))
        tk.Label(name_row, text=i18n.t("rules.name"), font=FONT, bg=BG, fg=FG,
                 anchor="w").pack(side="left")
        self.name_var = tk.StringVar()
        self.name_entry = tk.Entry(
            name_row, textvariable=self.name_var, font=FONT, width=18,
            bg=BG_HEAD, fg=FG, insertbackground=FG,
            relief="flat", bd=0, highlightthickness=0,
        )
        self.name_entry.pack(side="left", padx=(10, 0), ipady=4)
        self.name_entry.bind("<KeyRelease>", self._on_name_edit)

        grid = tk.Frame(right, bg=BG)
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1, uniform="col")
        grid.columnconfigure(1, weight=1, uniform="col")

        # ---------- 第 1 行：画质档位（跨两列）----------
        # 编码器不在这个窗口：它跟机器有关，属于应用配置。
        # 但档位对应的实际 CQ 取决于编码器，所以要常显一行"当前编码器 + CQ"，
        # 否则用户不知道这个档位是按哪把尺子算的。
        box = self._fld(
            grid, 0, i18n.t("rules.quality"), span=True,
            hint=i18n.t("rules.quality.hint"))
        self.quality = Segmented(box, [
            (i18n.t("rules.quality.high"), "high"),
            (i18n.t("rules.quality.medium"), "medium"),
            (i18n.t("rules.quality.low"), "low"),
            (i18n.t("rules.quality.custom"), "custom"),
        ], self.rule.quality_tier(), self._on_quality)
        self.quality.pack(anchor="w", pady=(2, 0))

        # ---- 自定义 CQ 输入行（只在选中「自定义」时显示）----
        self.custom_row = tk.Frame(box, bg=BG)
        tk.Label(self.custom_row, text=i18n.t("rules.custom_cq"), font=FONT, bg=BG, fg=FG,
                 anchor="w").pack(side="left")
        self.custom_var = tk.StringVar(value=str(self.rule.cq(self._encoder())))
        self.custom_entry = tk.Entry(
            self.custom_row, textvariable=self.custom_var, font=FONT, width=6,
            bg=BG_HEAD, fg=FG, insertbackground=FG,
            relief="flat", bd=0, highlightthickness=0,
        )
        self.custom_entry.pack(side="left", padx=(10, 6), ipady=4)
        self.custom_entry.bind("<Return>", self._on_custom_commit)
        self.custom_entry.bind("<FocusOut>", self._on_custom_commit)
        self.custom_range = tk.Label(
            self.custom_row, text="", font=FONT, bg=BG, fg=FG_DIM, anchor="w")
        self.custom_range.pack(side="left")

        # 当前编码器 + 实际 CQ（常显，属于状态不属于说明）
        self.enc_note = tk.Label(box, text="", font=FONT, bg=BG, fg=FG_DIM,
                                 anchor="w")
        self.enc_note.pack(fill="x", pady=(3, 0))

        # ---------- 第 3 行：清晰度 / 帧率 ----------
        box = self._fld(
            grid, 1, i18n.t("rules.resolution"),
            hint=i18n.t("rules.resolution.hint"))
        self.side_choice = Choice(box, [
            (i18n.t("rules.resolution.keep"), 0),
            ("2160p (4K)", 2160), ("1440p (2K)", 1440),
            ("1080p", 1080), ("720p", 720), ("480p", 480),
        ], self.rule.short_side, self._on_side)
        self.side_choice.pack(fill="x", pady=(2, 0))

        box = self._fld(
            grid, 1, i18n.t("rules.fps"), column="right",
            hint=i18n.t("rules.fps.hint"))
        self.fps_choice = Choice(box, [
            (i18n.t("rules.fps.keep"), 0.0),
            (i18n.t("rules.fps.60"), 60.0), (i18n.t("rules.fps.50"), 50.0),
            (i18n.t("rules.fps.30"), 30.0), (i18n.t("rules.fps.25"), 25.0),
            (i18n.t("rules.fps.24"), 24.0),
        ], self.rule.fps_cap, self._on_fps)
        self.fps_choice.pack(fill="x", pady=(2, 0))

        # ---------- 第 4 行：音频码率 / 声道 ----------
        box = self._fld(
            grid, 2, i18n.t("rules.audio"),
            hint=i18n.t("rules.audio.hint"))
        self.audio_choice = Choice(box, [
            (i18n.t("rules.audio.copy"), "copy"),
            ("256 kbps", "256k"),
            (i18n.t("rules.audio.192"), "192k"),
            ("128 kbps", "128k"),
            ("96 kbps", "96k"),
        ], self.rule.audio_bitrate, self._on_audio)
        self.audio_choice.pack(fill="x", pady=(2, 0))

        box = self._fld(
            grid, 2, i18n.t("rules.channels"), column="right",
            hint=i18n.t("rules.channels.hint"))
        self.channel_choice = Choice(box, [
            (i18n.t("rules.channels.stereo"), "stereo"),
            (i18n.t("rules.channels.keep"), "keep"),
        ], self.rule.audio_channels, self._on_channels)
        self.channel_choice.pack(fill="x", pady=(2, 0))

        # ---------- 第 4 行：字幕 / 画质抽检 ----------
        box = self._fld(
            grid, 3, i18n.t("rules.subtitle_label"),
            hint=i18n.t("rules.subtitle.hint"))
        self.sub_choice = Choice(box, [
            (i18n.t("rules.subtitle.embed"), "mov_text"),
            (i18n.t("rules.subtitle.drop"), "drop"),
        ], self.rule.subtitle, self._on_subtitle)
        self.sub_choice.pack(fill="x", pady=(2, 0))

        box = self._fld(
            grid, 3, i18n.t("rules.vmaf"), column="right",
            hint=i18n.t("rules.vmaf.hint"))
        self.vmaf_choice = Choice(box, [
            (i18n.t("rules.vmaf.20"), 20), (i18n.t("rules.vmaf.10"), 10),
            (i18n.t("rules.vmaf.all"), 1), (i18n.t("rules.vmaf.none"), 0),
        ], self.rule.vmaf_every, self._on_vmaf_every)
        self.vmaf_choice.pack(fill="x", pady=(2, 0))

        # ---------- 分隔 + 两道门槛 ----------
        sep = tk.Frame(right, bg=BORDER, height=1)
        sep.pack(fill="x", pady=(4, 6))
        tk.Label(right, text=i18n.t("rules.gates"), font=FONT, bg=BG, fg=FG,
                 anchor="w").pack(fill="x", pady=(0, 6))

        gates = tk.Frame(right, bg=BG)
        gates.pack(fill="x")
        gates.columnconfigure(0, weight=1, uniform="col")
        gates.columnconfigure(1, weight=1, uniform="col")

        box = self._fld(
            gates, 0, i18n.t("rules.skip_action"),
            hint=i18n.t("rules.skip_action.hint"), span=True)
        self.action_choice = Choice(box, [
            (i18n.t("rules.skip_action.skip"), "skip"),
            (i18n.t("rules.skip_action.copy"), "copy"),
            (i18n.t("rules.skip_action.remux"), "remux"),
        ], self.rule.skip_action, self._on_skip_action)
        self.action_choice.pack(fill="x", pady=(2, 0))

        box = self._fld(
            gates, 1, i18n.t("rules.min_est"),
            hint=i18n.t("rules.min_est.hint"))
        self.skip_choice = Choice(box, [
            (i18n.t("common.unlimited"), 1.0), ("5%", 1.0526), ("10%", 1.1111),
            (i18n.t("rules.min_est.13"), 1.15), ("20%", 1.25), ("33%", 1.5),
        ], self._near_skip(self.rule.skip_factor), self._on_skip)
        self.skip_choice.pack(fill="x", pady=(2, 0))

        box = self._fld(
            gates, 1, i18n.t("rules.min_actual"), column="right",
            hint=i18n.t("rules.min_actual.hint"))
        self.saving_choice = Choice(box, [
            (i18n.t("common.unlimited"), 0.0),
            (i18n.t("rules.min_actual.5"), 0.05),
            ("10%", 0.10), ("20%", 0.20),
        ], self.rule.min_saving, self._on_saving)
        self.saving_choice.pack(fill="x", pady=(2, 0))

    # ---- 参数格子的骨架 ----

    def _fld(self, parent, row: int, label: str, hint: str = "",
             column: str = "left", span: bool = False) -> tk.Frame:
        """
        一格参数：标题（+ 说明图标）在上，控件由调用方 pack。

        说明文字**不常显**，收进 ⓘ 里 —— 悬停才展开，移开消失。
        常显的话六行说明会把窗口撑高一大截，而且每次看参数都要跨过
        一段解释文字。
        """
        box = tk.Frame(parent, bg=BG)
        col = 0 if column == "left" else 1
        box.grid(row=row, column=col, sticky="ew",
                 padx=(0, 18) if col == 0 else 0, pady=(0, 8),
                 columnspan=2 if span else 1)

        head = tk.Frame(box, bg=BG)
        head.pack(fill="x")
        tk.Label(head, text=label, font=FONT, bg=BG, fg=FG,
                 anchor="w").pack(side="left")
        if hint:
            mark = tk.Label(head, text="ⓘ", font=FONT, bg=BG, fg=FG_DIM,
                            cursor="hand2", padx=2)
            mark.pack(side="left", padx=(2, 0))
            mark.bind("<Enter>", lambda _e: mark.configure(fg=FG), add="+")
            mark.bind("<Leave>", lambda _e: mark.configure(fg=FG_DIM), add="+")
            self._tip.attach(mark, hint)
        return box

    def _mini_button(self, parent, text, command, accent=False) -> FlatButton:
        return FlatButton(
            parent, text=text, command=command, font=FONT,
            bg=ACCENT if accent else BG_HEAD,
            fg="#ffffff" if accent else FG,
            hover_bg=ACCENT_HOVER if accent else BORDER,
            hover_fg="#ffffff" if accent else FG,
            padx=12, pady=4,
        )

    def _confirm(self, title: str, message: str) -> bool:
        """二选一确认框（确定 / 取消）。"""
        return self._dialog(title, message, cancel_text=i18n.t("common.cancel"))

    def _notice(self, title: str, message: str) -> None:
        """单纯提示（只有一个按钮）。"""
        self._dialog(title, message, ok_text=i18n.t("common.got_it"))

    def _dialog(self, title: str, message: str, ok_text: str = i18n.t("common.ok"),
                cancel_text: Optional[str] = None) -> bool:
        """居中于本窗口的深色确认框（实现见模块级 modal_confirm）。"""
        return modal_confirm(self.win, title, message, ok_text, cancel_text)

    # ==================================================================
    # 列表
    # ==================================================================

    def _refresh_list(self) -> None:
        self.listbox.delete(0, "end")
        active_id = self.store.active_id
        for index, rule in enumerate(self.store.rules):
            mark = "● " if rule.id == active_id else "　 "
            suffix = i18n.t("rules.default_tag") if rule.builtin else ""
            self.listbox.insert("end", f"{mark}{rule.name}{suffix}")
            if rule.id == self.rule.id:
                self.listbox.selection_clear(0, "end")
                self.listbox.selection_set(index)
                self.listbox.activate(index)
        self._count_label.configure(
            text=i18n.t("rules.custom_count",
                        n=self.store.custom_count(),
                        max=presets.MAX_CUSTOM_RULES))

    def _on_pick(self, _event=None) -> None:
        selection = self.listbox.curselection()
        if not selection:
            return
        rule = self.store.rules[selection[0]]
        if rule.id == self.rule.id:
            return
        self.rule = rule
        self._bind_rule(rule)

    # ==================================================================
    # 控件 ↔ 规则
    # ==================================================================

    def _bind_rule(self, rule: presets.Rule) -> None:
        """把规则的字段填进控件（填的时候不要再写回规则）。"""
        self._refreshing = True
        try:
            self.name_var.set(rule.name)
            self.quality.set(rule.quality_tier(), notify=False)
            self.side_choice.set(rule.short_side, notify=False)
            self.fps_choice.set(rule.fps_cap, notify=False)
            self.audio_choice.set(rule.audio_bitrate, notify=False)
            self.channel_choice.set(rule.audio_channels, notify=False)
            self.sub_choice.set(rule.subtitle, notify=False)
            self.vmaf_choice.set(self._near_vmaf(rule.vmaf_every), notify=False)
            self.action_choice.set(rule.skip_action, notify=False)
            self.skip_choice.set(self._near_skip(rule.skip_factor), notify=False)
            self.saving_choice.set(self._near_saving(rule.min_saving), notify=False)
            self._refresh_quality_ui()
            self._set_hint("")
        finally:
            self._refreshing = False

    def _encoder(self) -> str:
        """
        当前编码器（av1 / hevc）。

        编码器归应用配置，但压缩配置窗口也要知道它 —— 档位对应的实际 CQ、
        自定义输入框的上下限都跟着编码器走。这里问引擎，保证两个窗口看到
        的是同一个值（不各存一份）。
        """
        try:
            return self.engine.encoder
        except Exception:
            return presets.fallback_encoder()

    def _refresh_quality_ui(self) -> None:
        """
        重刷画质档位相关的三样：自定义输入行的显隐、范围文字、编码器状态行。

        切换档位 / 换规则 / 保存后都要调 —— 否则会出现"选了自定义但
        输入框不在"或者"编码器明明换了、括号里还是旧的"。
        """
        rule = self.rule
        enc = self._encoder()
        tier = rule.quality_tier()

        # 1) 自定义输入行：只在这一档显示
        if tier == "custom":
            if not self.custom_row.winfo_ismapped():
                self.custom_row.pack(fill="x", pady=(4, 0), anchor="w")
            self.custom_var.set(str(rule.cq(enc)))
            low = presets.CUSTOM_CQ_MIN.get(enc, 20)
            high = presets.CUSTOM_CQ_MAX.get(enc, 45)
            self.custom_range.configure(
                text=i18n.t("rules.custom_range",
                            enc=enc.upper(), low=low, high=high))
        else:
            if self.custom_row.winfo_ismapped():
                self.custom_row.pack_forget()

        # 2) 状态行：当前编码器 + 实际 CQ（常显）
        try:
            from . import gpu
            info = gpu.detect()
            if enc == "av1" and not info.get("av1"):
                text = i18n.t("rules.no_av1_warning")
            else:
                auto = (i18n.t("settings.auto_suffix")
                        if self.engine.run.encoder == "auto" else "")
                text = i18n.t("rules.current_encoder",
                              enc=enc.upper(), auto=auto, cq=rule.cq(enc))
        except Exception:
            text = i18n.t("rules.current_encoder",
                          enc=enc.upper(), auto="", cq=rule.cq(enc))
        self.enc_note.configure(text=text)

    @staticmethod
    def _near_skip(value: float):
        return min((1.0, 1.0526, 1.1111, 1.15, 1.25, 1.5),
                   key=lambda v: abs(v - value))

    @staticmethod
    def _near_saving(value: float):
        return min((0.0, 0.05, 0.10, 0.20), key=lambda v: abs(v - value))

    @staticmethod
    def _near_vmaf(value: int):
        return min((0, 1, 10, 20), key=lambda v: abs(v - value))

    def _set_hint(self, text: str) -> None:
        self._hint.configure(text=text)

    def _touch(self) -> None:
        """改动落到内存里的规则对象（还没写盘）。"""
        if not self._refreshing:
            self._set_hint(i18n.t("rules.unsaved"))

    # ---- 各字段 ----

    def _on_name_edit(self, _event=None) -> None:
        self.rule.name = self.name_var.get()[:24]
        self._touch()

    def _on_quality(self, value) -> None:
        self.rule.set_quality_tier(value)
        self._refresh_quality_ui()
        self._touch()

    def _on_custom_commit(self, _event=None) -> None:
        """
        提交自定义 CQ：只认整数，超范围当场夹回边界并说明。

        不静默改成"别的数" —— 用户填 50 就该看到"已改为 45"，
        而不是发现压出来还是 45 却不知道为什么。
        """
        if self._refreshing:
            return
        enc = self._encoder()
        low = presets.CUSTOM_CQ_MIN.get(enc, 20)
        high = presets.CUSTOM_CQ_MAX.get(enc, 45)
        text = self.custom_var.get().strip()

        try:
            value = int(text)
        except (TypeError, ValueError):
            # 非数字：退回当前值，不报错（他可能只是点了别处）
            self.custom_var.set(str(self.rule.cq(enc)))
            self._set_hint(i18n.t("rules.custom_not_int"))
            return

        fixed = max(low, min(high, value))
        if fixed != value:
            self._set_hint(i18n.t("rules.custom_clamped", value=fixed,
                                  enc=enc.upper(), low=low, high=high))
        else:
            self._touch()

        if enc == "av1":
            self.rule.custom_cq_av1 = fixed
        else:
            self.rule.custom_cq_hevc = fixed
        self.custom_var.set(str(fixed))
        self._refresh_quality_ui()

    def _on_side(self, value) -> None:
        self.rule.short_side = int(value)
        self._touch()

    def _on_fps(self, value) -> None:
        self.rule.fps_cap = float(value)
        self._touch()

    def _on_audio(self, value) -> None:
        self.rule.audio_bitrate = value
        self._touch()

    def _on_channels(self, value) -> None:
        self.rule.audio_channels = value
        self._touch()

    def _on_subtitle(self, value) -> None:
        self.rule.subtitle = value
        self._touch()

    def _on_vmaf_every(self, value) -> None:
        self.rule.vmaf_every = int(value)
        self._touch()

    def _on_skip_action(self, value) -> None:
        self.rule.skip_action = value
        self._touch()

    def _on_skip(self, value) -> None:
        self.rule.skip_factor = float(value)
        self._touch()

    def _on_saving(self, value) -> None:
        self.rule.min_saving = float(value)
        self._touch()

    # ==================================================================
    # 增删改
    # ==================================================================

    def _on_new(self) -> None:
        rule = self.store.add_blank()
        if rule is None:
            self._set_hint(i18n.t("rules.limit", n=presets.MAX_CUSTOM_RULES))
            return
        self.rule = rule
        self._refresh_list()
        self._bind_rule(rule)
        self._set_hint(i18n.t("rules.created", name=rule.name))

    def _on_clone(self) -> None:
        rule = self.store.clone(self.rule.id)
        if rule is None:
            self._set_hint(i18n.t("rules.limit", n=presets.MAX_CUSTOM_RULES))
            return
        self.rule = rule
        self._refresh_list()
        self._bind_rule(rule)
        self._set_hint(i18n.t("rules.copied", name=rule.name))

    def _on_delete(self) -> None:
        if self.rule.builtin:
            self._set_hint(i18n.t("rules.cannot_delete"))
            return
        name = self.rule.name
        if not self._confirm(i18n.t("rules.delete_title"),
                             i18n.t("rules.delete_body", name=name)):
            return
        ok, why = self.store.remove(self.rule.id)
        if not ok:
            self._set_hint(why)
            return
        self.rule = self.store.active()
        self._refresh_list()
        self._bind_rule(self.rule)
        self._set_hint(i18n.t("rules.deleted", name=name))

    def _on_restore(self) -> None:
        if not self._confirm(
                i18n.t("rules.restore"),
                i18n.t("rules.restore_body", name=self.rule.name)):
            return
        fresh = presets.default_rule()
        rule = self.rule
        # 只覆盖参数，id / 名字 / builtin 保持不变
        for field_name in presets.Rule.__dataclass_fields__:
            if field_name in ("id", "name", "builtin", "updated"):
                continue
            setattr(rule, field_name, getattr(fresh, field_name))
        rule.updated = time.strftime("%Y-%m-%d %H:%M:%S")
        self._bind_rule(rule)
        self._set_hint(i18n.t("rules.restored"))

    # ==================================================================
    # 保存 / 取消
    # ==================================================================

    def _on_save(self) -> None:
        # 重名检查：两条同名规则，列表里就分不出谁是谁了
        name = self.name_var.get().strip()[:24]
        if not name:
            self._set_hint(i18n.t("rules.name_empty"))
            self.name_entry.focus_set()
            return
        if any(r.id != self.rule.id and r.name == name for r in self.store.rules):
            self._set_hint(i18n.t("rules.name_dup", name=name))
            self.name_entry.focus_set()
            return

        # 逐条夹取，把被改过的值告诉用户（手改 JSON 写错的情况）
        notes: List[str] = []
        for rule in self.store.rules:
            rule.name = rule.name.strip()[:24] or i18n.t("rules.unnamed")
            _, fixed = presets.sanitize(rule)
            if fixed:
                notes.append(i18n.t("rules.corrected_item",
                                    name=rule.name,
                                    detail="；".join(fixed)))

        if not self.store.save():
            self._notice(i18n.t("rules.save_failed_title"),
                         i18n.t("rules.save_failed_body"))
            return

        ok, warning = self.engine.apply_rule(self.store.active_id)
        if not ok:
            self._notice(i18n.t("rules.apply_failed_title"), warning)
            return

        if self.on_applied is not None:
            try:
                self.on_applied(self.store.active().name)
            except Exception:
                pass

        # 提示必须在窗口销毁**之前**弹：对话框要拿配置窗口当父窗口居中
        if notes:
            self._notice(i18n.t("rules.corrected_title"),
                         i18n.t("rules.corrected_body") + "\n".join(notes))

        self._tip.destroy()          # 必须先销毁浮动说明框，否则会留在桌面上
        self.win.grab_release()
        self.win.destroy()

    def _on_cancel(self) -> None:
        # 重新读盘 = 丢掉本次所有临时改动（含新建/删除的规则）
        self.store.load()
        self._tip.destroy()
        self.win.grab_release()
        self.win.destroy()

    def run(self) -> None:
        self.win.wait_window()


def open_config(parent, engine, on_applied: Optional[Callable] = None) -> None:
    """打开配置窗口（阻塞到关闭）。"""
    window = ConfigWindow(parent, engine, on_applied=on_applied)
    window.run()

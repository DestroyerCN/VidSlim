# -*- coding: utf-8 -*-
"""
应用配置窗口。

**这里放跟"这台机器 / 这个人"有关的应用级设置**：
    界面语言、编码器、并行编码数、扫描并发数、采样并发数、进程优先级

判断标准：换一份完全不同的素材，这个参数还该是同一个值吗？是 → 这里。
（"压成什么样"那类在压缩配置里，见 gui_rules.py）

和压缩配置的区别：
  - **只有一份设置**：没有列表、没有新建/复制/删除/改名
  - 改动直接落在工作副本上，点「保存」才写 runtime.json
  - 保存后**只有编码器变了才重新扫描**（并行数只影响速度，不影响产物）
  - **语言变了要重启**：Tk 的文字是创建时写死的，运行中重刷容易漏，
    所以提示重启并提供「重启」按钮 —— 提示本身用**目标语言**写
"""

import tkinter as tk
from typing import Callable, Optional

from . import datafiles, i18n, runtime
from .gui import (ACCENT, ACCENT_HOVER, BG, BG_HEAD, BG_PANEL, BORDER,
                  FG, FG_DIM, FONT)
from .gui_rules import Choice, Tip, modal_confirm
from .widgets import FlatButton

WIN_W = 560
WIN_H = 560


class SettingsWindow:
    """应用配置窗口。模态，运行中不允许打开（由主窗口判断）。"""

    def __init__(self, parent: tk.Misc, engine,
                 on_applied: Optional[Callable[[bool, str], None]] = None,
                 on_restart: Optional[Callable[[], None]] = None):
        self.engine = engine
        self.on_applied = on_applied
        self.on_restart = on_restart

        # 工作副本：改动先落在它身上，点保存才写回引擎
        self.cfg = runtime.RuntimeConfig.from_dict(engine.run.to_dict())

        self.win = tk.Toplevel(parent)
        self.win.title(i18n.t("settings.title"))
        self.win.configure(bg=BG)
        self.win.resizable(False, False)
        self.win.transient(parent)

        self._refreshing = False
        self._tip = Tip(self.win)

        self._build()
        self._refresh_encoder_note()
        self._fit_window(parent)

        self.win.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.win.bind("<Escape>", lambda _e: self._on_cancel())
        self.win.grab_set()

    def _fit_window(self, parent) -> None:
        """
        按两页内容里**较高的那一页**定窗口高度。

        以前高度写死 560：再加一项就超出、底部被裁掉（2026-11-27 加
        「完成后自动关机」时正好差 15px，最后一行看不全）。
        改成按需求高度算，以后加项不会再撞这个坑。
        """
        # 两页都要布局一遍才能量出各自需求（只 pack 当前页，另一页量不到）
        heights = []
        for page in (self._page_general, self._page_data):
            for other in (self._page_general, self._page_data):
                other.pack_forget()
            page.pack(fill="both", expand=True)
            self.win.update_idletasks()
            heights.append(page.winfo_reqheight())
        for page in (self._page_general, self._page_data):
            page.pack_forget()
        # 恢复：页签行 + 当前页（原先显示哪页就还显示哪页）
        self._tabs.pack(fill="x", pady=(0, 8))
        self._page_general.pack(fill="both", expand=True)
        self.win.update_idletasks()

        # 直接问窗口"按内容你最少要多少高"，比自己去减 chrome 可靠 ——
        # 少减一项就会被裁掉，而且加控件时不用再改这里。
        need = self.win.winfo_reqheight()
        height = max(WIN_H, need)
        self.win.geometry(f"{WIN_W}x{height}+"
                          f"{max(0, parent.winfo_rootx() + 30)}+"
                          f"{max(0, parent.winfo_rooty() + 40)}")

    # ==================================================================
    # 界面
    # ==================================================================

    def _build(self) -> None:
        head = tk.Frame(self.win, bg=BG)
        head.pack(fill="x", padx=16, pady=(12, 2))
        tk.Label(head, text=i18n.t("settings.title"), font=FONT, bg=BG, fg=FG,
                 anchor="w").pack(side="left")
        tk.Label(head, text=i18n.t("settings.subtitle"), font=FONT, bg=BG,
                 fg=FG_DIM, anchor="w").pack(side="left", padx=(10, 0))

        body = tk.Frame(self.win, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(6, 0))

        self._tabs = tk.Frame(body, bg=BG)
        self._tabs.pack(fill="x", pady=(0, 8))
        self._tab_buttons = {}
        for key in ("general", "data"):
            btn = self._button(self._tabs, i18n.t(f"settings.tab.{key}"),
                               lambda k=key: self._show_tab(k))
            btn.pack(side="left", padx=(0, 6))
            self._tab_buttons[key] = btn

        # 两页都建好，只显示当前那页 —— 切回常规页时控件状态还在
        self._page_general = tk.Frame(body, bg=BG)
        self._page_data = tk.Frame(body, bg=BG)
        self._build_general(self._page_general)
        self._build_data(self._page_data)
        self._show_tab("general")

        # ---------- 底部按钮 ----------
        foot = tk.Frame(self.win, bg=BG)
        foot.pack(side="bottom", fill="x", padx=16, pady=(0, 12))

        self._button(foot, i18n.t("settings.restore"),
                     self._on_restore).pack(side="left")
        self._button(foot, i18n.t("common.save"), self._on_save,
                     accent=True).pack(side="right")
        self._button(foot, i18n.t("common.cancel"),
                     self._on_cancel).pack(side="right", padx=(0, 8))

        self._hint = tk.Label(foot, text="", font=FONT, bg=BG, fg=FG_DIM,
                              anchor="w")
        self._hint.pack(side="left", padx=(12, 0), fill="x", expand=True)

    def _show_tab(self, key: str) -> None:
        """切换页签。当前页的按钮高亮，另一页收起。"""
        for name, btn in self._tab_buttons.items():
            active = name == key
            btn.configure(bg=ACCENT if active else BG_HEAD,
                          fg="#ffffff" if active else FG)
        self._page_general.pack_forget()
        self._page_data.pack_forget()
        (self._page_general if key == "general" else self._page_data).pack(
            fill="both", expand=True)
        if key == "data":
            self._refresh_data_counts()

    # ==================================================================
    # 第 1 页：常规设置
    # ==================================================================

    def _build_general(self, body) -> None:

        # ---------- 语言（置于最顶端）----------
        box = self._fld(body, i18n.t("settings.language"),
                        hint=i18n.t("settings.language.hint"))
        self.lang_choice = Choice(
            box,
            [(i18n.label_of(code), code) for code in i18n.LANGUAGES],
            self.cfg.language, self._on_language)
        self.lang_choice.pack(fill="x", pady=(2, 0))
        self.lang_note = tk.Label(box, text=i18n.t("settings.language.note"),
                                  font=FONT, bg=BG, fg=FG_DIM, anchor="w")
        self.lang_note.pack(fill="x", pady=(3, 0))

        # ---------- 编码器 ----------
        box = self._fld(body, i18n.t("settings.encoder"),
                        hint=i18n.t("settings.encoder.hint"))
        self.enc_choice = Choice(box, [
            (i18n.t("settings.encoder.auto"), "auto"),
            (i18n.t("settings.encoder.av1"), "av1"),
            (i18n.t("settings.encoder.hevc"), "hevc"),
        ], self.cfg.encoder, self._on_encoder)
        self.enc_choice.pack(fill="x", pady=(2, 0))
        self.enc_note = tk.Label(box, text="", font=FONT, bg=BG, fg=FG_DIM,
                                 anchor="w")
        self.enc_note.pack(fill="x", pady=(3, 0))

        # ---------- 三个并发 ----------
        box = self._fld(body, i18n.t("settings.parallel"),
                        hint=i18n.t("settings.parallel.hint"))
        self.encode_choice = Choice(
            box,
            [(str(n) + (i18n.t("settings.recommended") if n == 4 else ""), n)
             for n in runtime.ENCODE_CHOICES],
            self.cfg.encode_concurrency, self._on_encode_concurrency)
        self.encode_choice.pack(fill="x", pady=(2, 0))

        box = self._fld(body, i18n.t("settings.scan_conc"),
                        hint=i18n.t("settings.scan_conc.hint"))
        self.probe_choice = Choice(
            box,
            [(str(n) + (i18n.t("settings.recommended") if n == 8 else ""), n)
             for n in runtime.PROBE_CHOICES],
            self.cfg.probe_concurrency, self._on_probe_concurrency)
        self.probe_choice.pack(fill="x", pady=(2, 0))

        box = self._fld(body, i18n.t("settings.sample_conc"),
                        hint=i18n.t("settings.sample_conc.hint"))
        self.sample_choice = Choice(
            box,
            [(str(n) + (i18n.t("settings.recommended") if n == 4 else ""), n)
             for n in runtime.SAMPLE_CHOICES],
            self.cfg.sample_concurrency, self._on_sample_concurrency)
        self.sample_choice.pack(fill="x", pady=(2, 0))

        # ---------- 优先级 ----------
        box = self._fld(body, i18n.t("settings.priority"),
                        hint=i18n.t("settings.priority.hint"))
        self.priority_choice = Choice(box, [
            (i18n.t("settings.priority.normal"), "normal"),
            (i18n.t("settings.priority.below"), "below_normal"),
        ], self.cfg.priority, self._on_priority)
        self.priority_choice.pack(fill="x", pady=(2, 0))

        # 完成后自动关机不在这里：它在主窗口底部，随时可勾
        # （这个窗口忙时打不开，放这儿等于压缩中改不了）

    # ==================================================================
    # 第 2 页：数据清理
    # ==================================================================

    def _build_data(self, body) -> None:
        head = tk.Frame(body, bg=BG)
        head.pack(fill="x", pady=(0, 6))
        tk.Label(head, text=i18n.t("settings.data.intro"), font=FONT, bg=BG,
                 fg=FG_DIM, anchor="w", justify="left",
                 wraplength=WIN_W - 40).pack(fill="x")

        # 勾选行：自绘成两列（左 = 勾选框 + 名称，右 = 条数）
        self._data_rows: Dict[str, Dict] = {}
        self._data_checked: set = set()
        self._data_counts: Dict[str, int] = {}
        # 刚清理完的类别：这一屏显示「已清理」而不是真实条数。
        # 运行日志这类清完立刻重建（当前会话还在写），如实报数会显示"还有 2 条"，
        # 看起来像没清干净。下次进入本页时清空，恢复如实显示。
        self._data_cleared: set = set()

        listbox = tk.Frame(body, bg=BG)
        listbox.pack(fill="x", pady=(2, 6))

        for kind in datafiles.kinds():
            row = tk.Frame(listbox, bg=BG, height=24)
            row.pack(fill="x")
            row.pack_propagate(False)

            tick = tk.Canvas(row, width=16, height=16, bg=BG,
                             highlightthickness=0, bd=0)
            tick.pack(side="left", pady=4)
            count = tk.Label(row, text="", font=FONT, bg=BG, fg=FG_DIM,
                             anchor="e", width=8)
            count.pack(side="right")
            name = tk.Label(row, text=i18n.t(f"settings.data.kind.{kind}"),
                            font=FONT, bg=BG, fg=FG, anchor="w")
            name.pack(side="left", padx=(8, 0))

            # 每个类型后面跟一个 ⓘ，说明它是什么、清掉会怎样
            info = tk.Label(row, text="ⓘ", font=FONT, bg=BG, fg=FG_DIM,
                            cursor="hand2", padx=2)
            info.pack(side="left", padx=(2, 0))
            info.bind("<Enter>",
                      lambda _e, lb=info: lb.configure(fg=FG), add="+")
            info.bind("<Leave>",
                      lambda _e, lb=info: lb.configure(fg=FG_DIM), add="+")
            self._tip.attach(
                info, i18n.t(f"settings.data.kind.{kind}.hint"))

            for widget in (row, tick, name, count):
                widget.bind("<Button-1>",
                            lambda _e, k=kind: self._toggle_data(k))
            self._data_rows[kind] = {"frame": row, "tick": tick,
                                     "name": name, "count": count,
                                     "info": info}

        total = tk.Label(body, text="", font=FONT, bg=BG, fg=FG_DIM,
                         anchor="w")
        total.pack(fill="x", pady=(0, 8))
        self._data_total = total

        # 直接留返回的对象，别用 winfo_children()[-1] 去猜：
        # 以后这一格再加别的控件就会指错
        self._clear_btn = self._button(body, i18n.t("settings.data.clear"),
                                       self._on_clear_data)
        self._clear_btn.pack(anchor="w")

    def _toggle_data(self, kind: str) -> None:
        """点一行切换勾选。0 条的类型不可勾选。"""
        if not self._data_counts.get(kind):
            return
        if kind in self._data_checked:
            self._data_checked.discard(kind)
        else:
            self._data_checked.add(kind)
        self._redraw_data()

    def _refresh_data_counts(self, just_cleared=None) -> None:
        """
        重新数一遍各类条数（切到本页时、清理完成后调用）。

        `just_cleared` 是刚清掉的类别集合：这些类别**这一屏**显示「已清理」。
        为什么不是一直显示真实条数：运行日志由当前进程持有句柄，删完立刻
        重建，条数永远是 2，用户会以为没清干净。这里只在清理后那一下显示
        结果，下次进本页就恢复如实计数 —— 既不骗人，也不给人留疙瘩。
        """
        self._data_counts = datafiles.counts()
        self._data_cleared = set(just_cleared or ())
        # 勾选状态清理：目录被删空的、以及**刚清过的**都要踢出去。
        # 后者留着会算成"已选 1 类，可释放约 0 KB"——已清理的类别没有东西可清了。
        self._data_checked = {k for k in self._data_checked
                              if self._data_counts.get(k)
                              and k not in self._data_cleared}
        self._redraw_data()

    def _redraw_data(self) -> None:
        for kind, widgets in self._data_rows.items():
            n = self._data_counts.get(kind, 0)
            was_cleared = kind in self._data_cleared
            # 刚清完的类别：显示「已清理」，并置灰不可再勾
            enabled = n > 0 and not was_cleared
            checked = kind in self._data_checked

            if was_cleared:
                widgets["count"].configure(
                    text=i18n.t("settings.data.cleared"), fg=FG_DIM)
            else:
                widgets["count"].configure(
                    text=i18n.t("settings.data.count", n=n),
                    fg=FG if enabled else FG_DIM)
            widgets["name"].configure(fg=FG if enabled else FG_DIM)
            # 说明图标始终可悬停 —— 0 条的时候更需要知道这一项是什么
            widgets["info"].configure(fg=FG_DIM)

            tick = widgets["tick"]
            tick.delete("all")
            tick.create_rectangle(1, 1, 13, 13, outline=FG_DIM,
                                  fill=BG_PANEL if enabled else BG, width=1)
            if checked:
                tick.create_line(3, 7, 6, 10, 11, 4, fill=ACCENT, width=2)

        size = sum(datafiles.size_of(k) for k in self._data_checked)
        if self._data_checked:
            self._data_total.configure(
                text=i18n.t("settings.data.selected",
                            n=len(self._data_checked), size=_mb(size)),
                fg=FG)
        else:
            self._data_total.configure(
                text=i18n.t("settings.data.none_selected"), fg=FG_DIM)

        # 没勾选就点不了：避免"点了没反应"的困惑
        self._clear_btn.configure(
            state="normal" if self._data_checked else "disabled")

    def _on_clear_data(self) -> None:
        if not self._data_checked:
            return
        # 处理中不能清：缓存与进度正被扫描/编码线程读写，删了会读到半截
        if self.engine.is_busy():
            self._set_hint(i18n.t("settings.data.busy"))
            return
        picked = [k for k in datafiles.kinds() if k in self._data_checked]
        names = i18n.t("common.list_sep").join(
            i18n.t(f"settings.data.kind.{k}") for k in picked)
        if not modal_confirm(
                self.win, i18n.t("settings.data.confirm_title"),
                i18n.t("settings.data.confirm_body", names=names),
                ok_text=i18n.t("settings.data.clear"),
                cancel_text=i18n.t("common.cancel")):
            return
        done = datafiles.clear(picked)
        total = sum(done.values())
        self._data_checked.clear()
        # 把**实际清过的**类别传进去，这一屏显示「已清理」
        self._refresh_data_counts(
            just_cleared=[k for k, v in done.items() if v])
        # 缓存与进度清空后，界面上的路径也要跟着重扫，否则旧方案还在内存里
        if "cache" in picked or "state" in picked:
            try:
                self.engine.reload_after_clear()
            except Exception:
                pass
        self._set_hint(i18n.t("settings.data.done", n=total))

    def _fld(self, parent, label: str, hint: str = "") -> tk.Frame:
        """
        一格设置：标题（+ ⓘ）在上，控件由调用方 pack。

        说明收进 ⓘ 悬停才展开 —— 五项说明常显会把窗口撑高一倍。
        """
        box = tk.Frame(parent, bg=BG)
        box.pack(fill="x", pady=(0, 7))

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

    def _button(self, parent, text: str, command,
                accent: bool = False) -> FlatButton:
        return FlatButton(
            parent, text=text, command=command, font=FONT,
            bg=ACCENT if accent else BG_HEAD,
            fg="#ffffff" if accent else FG,
            hover_bg=ACCENT_HOVER if accent else BORDER,
            hover_fg="#ffffff" if accent else FG,
            padx=12, pady=4,
        )

    # ==================================================================
    # 交互
    # ==================================================================

    def _set_hint(self, text: str) -> None:
        self._hint.configure(text=text)

    def _refresh_encoder_note(self) -> None:
        """编码器状态行：当前会自动选中哪个、这台机器能不能硬编。"""
        from . import gpu
        try:
            enc = self.cfg.resolved_encoder()
            info = gpu.detect()
            name = (info.get("name") or "").replace(
                "NVIDIA GeForce ", "").strip()
            if self.cfg.encoder == "auto":
                text = i18n.t("settings.encoder_note_auto", enc=enc.upper(),
                              name=f"（{name}）" if name else "")
            elif enc == "av1" and not info.get("av1"):
                text = i18n.t("settings.no_av1_warning")
            else:
                text = i18n.t("settings.encoder_note", enc=enc.upper(),
                              name=f"（{name}）" if name else "")
        except Exception:
            text = ""
        self.enc_note.configure(text=text)

    def _on_language(self, value) -> None:
        self.cfg.language = value
        # 选完立刻把提示换成目标语言 —— 这句是给"重启后才生效"做预告的，
        # 用当前语言写会让用户以为没切成功。
        self.lang_note.configure(text=i18n.t("settings.language.note", lang=value))
        if value != i18n.get_language():
            self._set_hint(i18n.t("settings.language.restart_needed", lang=value))
        else:
            self._set_hint(i18n.t("settings.unsaved"))

    def _on_encoder(self, value) -> None:
        self.cfg.encoder = value
        self._refresh_encoder_note()
        self._set_hint(i18n.t("settings.unsaved"))

    def _on_encode_concurrency(self, value) -> None:
        self.cfg.encode_concurrency = int(value)
        self._set_hint(i18n.t("settings.unsaved"))

    def _on_probe_concurrency(self, value) -> None:
        self.cfg.probe_concurrency = int(value)
        self._set_hint(i18n.t("settings.unsaved"))

    def _on_sample_concurrency(self, value) -> None:
        self.cfg.sample_concurrency = int(value)
        self._set_hint(i18n.t("settings.unsaved"))

    def _on_priority(self, value) -> None:
        self.cfg.priority = value
        self._set_hint(i18n.t("settings.unsaved"))

    # ==================================================================
    # 保存 / 取消 / 恢复
    # ==================================================================

    def _on_restore(self) -> None:
        if not modal_confirm(
                self.win, i18n.t("settings.restore"),
                i18n.t("settings.restore_body"),
                cancel_text=i18n.t("common.cancel")):
            return
        keep_lang = self.cfg.language
        self.cfg = runtime.default_config()
        # 恢复默认值不动语言 —— 用户刚选的界面语言不该被"恢复默认"顶掉，
        # 那和"我以为只是把并发调回 4"的预期差太远。
        self.cfg.language = keep_lang
        self._bind()
        self._set_hint(i18n.t("settings.restored"))

    def _bind(self) -> None:
        """把工作副本里的值填回控件（填的时候不要再写回副本）。"""
        self._refreshing = True
        try:
            self.lang_choice.set(self.cfg.language, notify=False)
            self.enc_choice.set(self.cfg.encoder, notify=False)
            self.encode_choice.set(self.cfg.encode_concurrency, notify=False)
            self.probe_choice.set(self.cfg.probe_concurrency, notify=False)
            self.sample_choice.set(self.cfg.sample_concurrency, notify=False)
            self.priority_choice.set(self.cfg.priority, notify=False)
            self._refresh_encoder_note()
        finally:
            self._refreshing = False

    def _on_save(self) -> None:
        old_language = i18n.get_language()
        new_language = self.cfg.language
        language_changed = new_language != old_language and new_language in i18n.LANGUAGES

        # 压缩中只允许保存「完成后自动关机」这一项 —— 它不碰正在跑的东西。
        # 其它项（编码器、并发）改了就影响在跑的批次，忙时照旧拒绝。
        ok, message, need_rescan = self.engine.apply_runtime(self.cfg)
        if not ok:
            modal_confirm(self.win, i18n.t("settings.save_failed"),
                          message, ok_text=i18n.t("common.got_it"))
            return

        self._close()

        if language_changed:
            # 提示必须用**目标语言**写：用户选了英文，就该看到英文提示 ——
            # 否则他无法确认"我选的这个语言到底生效了没有"。
            self._ask_restart(new_language)
            return

        if self.on_applied:
            self.on_applied(need_rescan, message)

    def _ask_restart(self, language: str) -> None:
        """
        语言已保存，提示重启。

        文案和按钮全部用 `lang=language` 取 —— 见上面 _on_save 的说明。
        放在窗口关闭之后弹，避免"两个窗口叠在一起"。
        """
        root = self.win.master or self.win
        confirmed = modal_confirm(
            root,
            i18n.t("settings.restart_title", lang=language),
            i18n.t("settings.restart_body", lang=language),
            ok_text=i18n.t("settings.restart_now", lang=language),
            cancel_text=i18n.t("settings.restart_later", lang=language),
        )
        if confirmed and self.on_restart is not None:
            self.on_restart()
        elif self.on_applied:
            # 选了"稍后"：界面还是旧语言，告诉用户怎么再触发
            self.on_applied(False, i18n.t("settings.language.restart_needed_later"))

    def _on_cancel(self) -> None:
        self._close()

    def _close(self) -> None:
        try:
            self._tip.destroy()     # 浮动说明框不是子窗口，不销毁会留在桌面上
        except Exception:
            pass
        try:
            self.win.grab_release()
        except tk.TclError:
            pass
        try:
            self.win.destroy()
        except tk.TclError:
            pass

    def run(self) -> None:
        """阻塞到窗口关闭（和压缩配置窗口的 open_config 一致）。"""
        try:
            self.win.wait_window()
        except tk.TclError:
            pass


def _mb(size: int) -> str:
    """字节换算成人看的体积（清理页的"可释放多少"用）。"""
    if size >= 1024 ** 2:
        return f"{size / 1024 ** 2:.1f} MB"
    return f"{size / 1024:.0f} KB"


def open_settings(parent, engine, on_applied=None, on_restart=None) -> None:
    """打开应用配置窗口（阻塞到关闭）。"""
    SettingsWindow(parent, engine, on_applied=on_applied,
                   on_restart=on_restart).run()

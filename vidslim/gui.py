# -*- coding: utf-8 -*-
"""
主界面（tkinter，固定 780 × 512，不可缩放）。

界面按商业软件的常规做法：信息完整但不重复，操作就地放在它作用的对象上。
  - 列表每一行末尾带「源」「输出」两个打开按钮 —— 各行管各行，不用先去选行
  - 底部有合计行
  - 右上角 × 是**隐藏到托盘**，不是退出；退出只能走托盘右键菜单

界面文案一律简洁、准确、中性：只说"是什么 / 怎么做"，
不写维护者的判断依据（实测值、标定过程、性能推测），也不加语气词。

所有界面更新都在主线程的定时器里做（每 500ms 拉一次引擎快照），
后台线程只改引擎状态、不碰控件 —— 避免 tkinter 的线程安全问题。
"""

import os
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog as _filedialog
from tkinter import font as tkfont
from tkinter import messagebox as _messagebox
from tkinter import ttk
from typing import Dict, List, Optional

from . import (autoshutdown, config, engine, hwstats, i18n, logger, power,
               procstat, report, single, windrop)
from .engine import Status
from .widgets import FlatButton


class _ModalGuard:
    """
    给 messagebox / filedialog 套一层"进出前后卸掉拖放登记"的保护。

    模态对话框会进入 C 层的嵌套消息循环，此时主线程的 Python 线程状态还
    挂着；Windows 照旧派发消息，撞上窗口过程回调就是
    `_PyThreadState_Attach: non-NULL old thread state` → c0000409，
    进程瞬间消失、连 traceback 都留不下。卸掉子类后这段时间没有回调被
    调用，问题不会发生（详见开发记录 §5）。

    做成包装对象而不是改所有调用点：只要这两个名字还叫 messagebox /
    filedialog，调用点自动受保护，以后新加的也是。
    """

    def __init__(self, module):
        self._module = module

    def __getattr__(self, name):
        fn = getattr(self._module, name)
        if not callable(fn):
            return fn

        def call(*args, **kwargs):
            windrop.suspend_drop()
            try:
                return fn(*args, **kwargs)
            finally:
                windrop.resume_drop()

        return call


messagebox = _ModalGuard(_messagebox)
filedialog = _ModalGuard(_filedialog)

# ---- 配色（深色） ----
BG = "#1e1e1e"
BG_PANEL = "#252526"
BG_HEAD = "#2d2d30"
FG = "#d4d4d4"
FG_DIM = "#9d9d9d"
FG_GOOD = "#4ec9b0"
FG_WARN = "#dcdcaa"
FG_ERR = "#f48771"
ACCENT = "#0e639c"
ACCENT_HOVER = "#1177bb"
BORDER = "#3c3c3c"
SEL_BG = "#094771"

# ---- 列表里路径文字的颜色 = 这个路径的状态（四种状态一眼分清） ----
FG_PENDING = "#e6e6e6"   # 未处理：接近白
FG_DONE = "#8a8a8a"      # 已处理：灰
FG_RUNNING = FG_GOOD     # 正在处理：绿
FG_SUBDIR = "#e0a24a"    # 路径内还有子文件夹：橙（原先的鲜红太刺眼）
# 四种状态不能同时成立，颜色按这个优先级取（前两个是"有问题"，优先暴露）
#   出错 > 正在处理 > 有子文件夹 > 已处理 > 未处理

FONT_FAMILY = "Microsoft YaHei UI"

# 字号：原先是 9/8，读起来偏小，整体上调一档
UI_FONT_SIZE = 11
UI_FONT_SMALL_SIZE = 9

TITLE_FONT = (FONT_FAMILY, UI_FONT_SIZE, "bold")
# Canvas 自绘文字的统一上移量。
# 字体度量 ascent=16 / descent=4，而中文字形几乎不占 descent（只有括号、
# 逗号会往下伸一点）。Tk 按"整行高度居中"摆，字形就整体落到中线以下
# 2~3px —— 在深色背景上肉眼能看出来。所有 create_text 的 y 都减这个值。
TEXT_LIFT = 1

FONT = (FONT_FAMILY, UI_FONT_SIZE)
FONT_SMALL = (FONT_FAMILY, UI_FONT_SMALL_SIZE)

# 操作提示顶掉硬件占用条的时长（秒）。硬件是长期信息、提示是瞬时的，
# 你刚点完按钮那几秒本来也不在看 CPU，所以让提示先占一会儿。
HINT_SECONDS = 5.0
# 硬件占用刷新间隔（秒）。只在跑任务时才采；空闲直接显示 "-"。
# 5 秒是用户定的：nvidia-smi 启动要几百毫秒，太勤了没意义还白费资源。
HW_SAMPLE_SECONDS = 5.0

# 列表斑马纹
ROW_ODD = "#2a2a2b"
MONO_FAMILY = "Consolas"
MONO_SIZE = 11        # 报告正文（等宽，方便对齐表格）

# 报告格子的底色：状态格按状态变色，其余格子统一比面板亮一档。
# 别调得太暗 —— 和面板（#252526）差不出肉眼可辨的一档，格子就"消失"了。
CELL_BG = "#303032"
CELL_RULE = "#4a4a4a"      # 卡片之间的分隔线（比标题线亮，不然在深色下看不见）
CELL_COLORS = {
    "ok": ("#24413b", FG_GOOD, True),
    "skip": ("#333335", FG_DONE, False),
    "bad": ("#3d2724", FG_ERR, True),
    "cancelled": ("#3a3220", FG_SUBDIR, False),
    "pending": ("#303032", FG_PENDING, False),
}


def _report_cell_tag(row, kind: str, tone: str) -> str:
    """
    一个格子该用哪个 tag。

    状态格按状态变色；其余格子看色标 —— 绿=压小了、红=变大了或失败。
    """
    if kind == report.C_STATUS:
        return f"cell_{row.flag}"
    if tone == report.GOOD:
        return "cell_good"
    if tone == report.BAD:
        return "cell_bad"
    return "cell"


def _define_report_tags(widget: tk.Text) -> None:
    """报告用到的全部 tag：文字配色 + 格子底色。"""
    mono = (MONO_FAMILY, MONO_SIZE)
    bold = (MONO_FAMILY, MONO_SIZE, "bold")
    widget.tag_configure("plain", foreground=FG, font=mono)
    widget.tag_configure("head", foreground=FG, font=bold)
    widget.tag_configure("folder", foreground=FG, font=bold)
    widget.tag_configure("rule", foreground=BORDER, font=mono)
    widget.tag_configure("rule_soft", foreground=CELL_RULE, font=mono)
    widget.tag_configure("bad", foreground=FG_ERR, font=bold)
    # 长失败原因整行占满，折行后缩进一格，看得出是上一条的延续
    widget.tag_configure("why_long", foreground=FG_ERR, font=mono,
                         lmargin1=0, lmargin2=18)
    widget.tag_configure("name", foreground=FG, font=mono,
                         lmargin1=0, lmargin2=16, spacing1=6, spacing3=2)
    widget.tag_configure("name_bad", foreground=FG_ERR, font=mono,
                         lmargin1=0, lmargin2=16, spacing1=6, spacing3=2)
    widget.tag_configure("gap", background=BG_PANEL)
    widget.tag_configure("cell", background=CELL_BG, foreground=FG, font=mono)
    widget.tag_configure("cell_good", background=CELL_BG, foreground=FG_GOOD,
                         font=mono)
    for flag, (bg, fg, is_bold) in CELL_COLORS.items():
        widget.tag_configure(f"cell_{flag}", background=bg, foreground=fg,
                             font=bold if is_bold else mono)

STATUS_TEXT = {
    "new": i18n.t("state.not_scanned"),
    "scanning": i18n.t("state.scanning"),
    "ready": i18n.t("state.waiting"),
    "running": i18n.t("state.running"),
    "done": i18n.t("state.done"),
    "error": i18n.t("state.error"),
}

TASK_STATUS_TEXT = {
    Status.PENDING: i18n.t("state.waiting"),
    Status.ENCODING: i18n.t("state.processing"),
    Status.DONE: i18n.t("state.ok"),
    Status.SKIPPED: i18n.t("state.skipped"),
    Status.FAILED: i18n.t("state.failed"),
    Status.CANCELLED: i18n.t("state.cancelled"),
}


class MarqueeLabel(tk.Canvas):
    """
    单行文字：放不下就自己横向滚动（跑马灯）。

    为什么不用 tk.Label：Label 超宽的部分被直接裁掉，末尾永远看不到，
    而合计行恰好是「又长又重要」——复用数、预计压后体积都排在最后。
    自绘之后还能把「要不要滚」算准：放得下就老老实实静态显示。

    滚动细节：每轮跑到尾会停一下（HOLD 秒）再从头来，不然读不全开头；
    速度按真实经过时间累加，不受定时器抖动影响，走起来是匀速的。
    """

    GAP = 56          # 一轮跑完，首尾之间的间隔（像素）
    SPEED = 34.0      # 滚动速度（像素 / 秒）
    FRAME_MS = 33     # 动画帧间隔（约 30fps，比列表的 80ms 细，不然一格一格跳）
    HOLD = 1.0        # 每轮回头的停顿（秒）

    def __init__(self, parent, bg=BG_HEAD, fg=FG_DIM, font=None,
                 padx=8, height=20):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0,
                         height=height, takefocus=0)
        self.text = ""
        self._fg = fg
        self._font = font or tkfont.Font(family=FONT_FAMILY,
                                         size=UI_FONT_SMALL_SIZE)
        self._pad = padx
        self._offset = 0.0
        self._last_t = time.monotonic()
        self._hold_until = 0.0
        self._alive = True
        self._after_id: Optional[str] = None
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Destroy>", self._on_destroy)
        self._after_id = self.after(self.FRAME_MS, self._tick)

    # ---- 对外 ----

    def set_text(self, text: str, fg: Optional[str] = None) -> None:
        if fg is not None:
            self._fg = fg
        # 文字变了**不重置**滚动位置：扫描阶段数字每 500ms 就变一次，
        # 一重置就永远停在开头，反而看不到后面。放得下了才归零（见 _draw）。
        self.text = text
        self._draw()

    # ---- 内部 ----

    def _on_destroy(self, _event=None) -> None:
        """
        控件销毁时停掉自循环。

        只置 `_alive=False` 不够：**已经排进 after 队列的那一次**在窗口销毁后
        仍会被 Tcl 取出，报 invalid command name `_tick`（`_alive` 检查发生在
        Python 层，比 Tcl 取名字晚）。所以必须显式 after_cancel。
        """
        self._alive = False
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except (tk.TclError, ValueError):
                pass
            self._after_id = None

    def _tick(self) -> None:
        if not self._alive:
            return
        try:
            self._advance()
        except Exception:
            pass
        try:
            self._after_id = self.after(self.FRAME_MS, self._tick)
        except tk.TclError:
            self._alive = False
            self._after_id = None

    def _advance(self) -> None:
        now = time.monotonic()
        dt = min(0.25, max(0.0, now - self._last_t))  # 防休眠唤醒后跳一大截
        self._last_t = now
        if not self.text:
            return
        tw = self._font.measure(self.text)
        if tw <= self._view_w() - self._pad * 2:
            return                     # 放得下，不滚
        if now < self._hold_until:
            return
        self._offset += self.SPEED * dt
        if self._offset >= tw + self.GAP:
            self._offset = 0.0
            self._hold_until = now + self.HOLD
        self._draw()

    def _view_w(self) -> int:
        return max(0, self.winfo_width())

    def _draw(self) -> None:
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1 or not self.text:
            return
        tw = self._font.measure(self.text)
        if tw <= w - self._pad * 2:
            self._offset = 0.0
            self.create_text(self._pad, h / 2 - TEXT_LIFT, text=self.text, anchor="w",
                             fill=self._fg, font=self._font)
            return
        x = self._pad - self._offset
        self.create_text(x, h / 2 - TEXT_LIFT, text=self.text, anchor="w",
                         fill=self._fg, font=self._font)
        if x + tw < w:                 # 尾巴露出来了才画第二份（首尾相接）
            self.create_text(x + tw + self.GAP, h / 2 - TEXT_LIFT, text=self.text,
                             anchor="w", fill=self._fg, font=self._font)


class SlimScrollbar(tk.Canvas):
    """
    极简滚动条（Canvas 自绘），替代 ttk.Scrollbar。

    样子：10 像素粗，正中一条 1px 细轨，两端各一个小三角，滑块是圆头药丸；
    平时深灰，鼠标移上去变浅灰，按住拖动更亮。

    为什么要自己画：clam 主题的滚动条底色写死为浅灰，深色界面里是一道亮条。
    列表没有 scrollregion，Canvas 的 yscrollcommand 不会触发，可见区间由
    FolderTable._sync_ybar 自己算、自己喂。

    接口按 Tk 滚动条协议走：set(first, last) + command("moveto"/"scroll", ...)，
    所以 Canvas、Text 这些控件的 yscrollcommand 直接接上就能用。
    """

    THICK = 10         # 粗细（垂直=宽，水平=高）
    ARROW_W = 7        # 两端小三角的宽
    ARROW_H = 5        # 小三角的高
    THUMB_W = 5        # 滑块粗细（圆头，所以看着是个药丸）
    MIN_THUMB = 26     # 滑块最短（内容特别长时别缩成一根线）

    TRACK = "#333333"
    THUMB = "#434343"
    HOVER_TRACK = "#565656"
    HOVER_THUMB = "#9a9a9a"
    DRAG_THUMB = "#b6b6b6"

    def __init__(self, parent, orient="vertical", command=None, bg=BG_PANEL):
        vertical = orient == "vertical"
        if vertical:
            super().__init__(parent, width=self.THICK, height=1, bg=bg,
                             highlightthickness=0, bd=0, takefocus=0)
        else:
            super().__init__(parent, width=1, height=self.THICK, bg=bg,
                             highlightthickness=0, bd=0, takefocus=0)
        self._vertical = vertical
        self._command = command
        self._first = 0.0
        self._last = 1.0
        self._hover = False
        self._dragging = False
        self._grab = 0.0          # 按下点与滑块起点的距离（拖动时用）
        # 按下瞬间的几何快照（拖动期间保持不变，见 _on_press 的说明）
        self._drag_head = 0.0
        self._drag_span = 1.0
        self._drag_room = 1.0
        self._drag_frac = 1.0
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_motion)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_wheel)

    # ---- Tk 滚动条协议 ----

    def set(self, first, last, *_extra) -> None:
        try:
            f, l = float(first), float(last)
        except (TypeError, ValueError):
            return
        if not (l > f):               # 空区间（没有内容）→ 当成不可滚动
            f, l = 0.0, 1.0
        if abs(f - self._first) > 1e-6 or abs(l - self._last) > 1e-6:
            self._first, self._last = f, l
            self._draw()

    # ---- 几何 ----

    def _span(self):
        """(轴长, 轴心, 三角占位, 滑块起点, 滑块长度) —— 不可滚动时起止为 None。"""
        if self._vertical:
            length, thick = self.winfo_height(), self.winfo_width() or self.THICK
        else:
            length, thick = self.winfo_width(), self.winfo_height() or self.THICK
        axis = thick / 2.0
        head = float(self.ARROW_H + 1)
        span = max(1.0, length - head * 2)
        frac = min(1.0, max(0.0, self._last - self._first))
        if frac >= 0.999:
            return length, axis, head, None, 0.0
        thumb = min(span, max(float(self.MIN_THUMB), frac * span))
        room = max(0.0, span - thumb)
        pos = self._first / max(1e-6, 1.0 - frac) if frac < 1.0 else 0.0
        return length, axis, head, head + min(1.0, pos) * room, thumb

    # ---- 画 ----

    def _draw(self) -> None:
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1:
            return
        length, axis, head, t0, th = self._span()
        if self._dragging:
            thumb = self.DRAG_THUMB
        elif self._hover:
            thumb = self.HOVER_THUMB
        else:
            thumb = self.THUMB
        track = self.HOVER_TRACK if self._hover else self.TRACK

        if self._vertical:
            self.create_line(axis, 0, axis, h, fill=track)
            self._arrow(axis, head, "up")
            self._arrow(axis, h - head, "down")
            if t0 is not None and th > 0:
                self._pill(axis, t0, th, thumb, True)
        else:
            self.create_line(0, axis, w, axis, fill=track)
            self._arrow(axis, head, "left")
            self._arrow(axis, w - head, "right")
            if t0 is not None and th > 0:
                self._pill(axis, t0, th, thumb, False)

    def _pill(self, axis: float, t0: float, th: float, color: str,
              vertical: bool) -> None:
        """滑块：一段圆头粗线，两端自带半圆，看着就是个药丸。"""
        r = self.THUMB_W / 2.0
        a, b = t0 + r, max(t0 + r, t0 + th - r)   # 圆头会往外鼓 r，先缩回来
        if vertical:
            self.create_line(axis, a, axis, b, fill=color,
                             width=self.THUMB_W, capstyle="round")
        else:
            self.create_line(a, axis, b, axis, fill=color,
                             width=self.THUMB_W, capstyle="round")

    def _arrow(self, axis: float, at: float, direction: str) -> None:
        """在轴心 axis、距端头 at 处画一个小三角。"""
        k = self.ARROW_W / 2.0
        if direction == "up":
            pts = (axis - k, at, axis + k, at, axis, at - self.ARROW_H)
        elif direction == "down":
            pts = (axis - k, at, axis + k, at, axis, at + self.ARROW_H)
        elif direction == "left":
            pts = (at, axis - k, at, axis + k, at - self.ARROW_H, axis)
        else:
            pts = (at, axis - k, at, axis + k, at + self.ARROW_H, axis)
        self.create_polygon(*pts, fill=self.HOVER_THUMB if self._hover
                            else self.THUMB, outline="")

    # ---- 交互 ----

    def _coord(self, event) -> float:
        return float(event.y if self._vertical else event.x)

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._draw()

    def _on_wheel(self, event) -> None:
        """滚轮在滚动条上也管用（很多人习惯先挪到条上再滚）。"""
        if self._command:
            self._command("scroll", -1 if event.delta > 0 else 1, "units")

    def _page(self, direction: int) -> None:
        if self._command:
            self._command("scroll", direction, "pages")

    def _unit(self, direction: int) -> None:
        if self._command:
            self._command("scroll", direction, "units")

    def _on_press(self, event) -> None:
        if not self._command:
            return
        c = self._coord(event)
        length, _axis, head, t0, th = self._span()
        if t0 is None:                      # 全部可见 → 没得滚
            return
        if t0 <= c <= t0 + th:              # 抓住滑块 → 准备拖
            self._dragging = True
            self._grab = c - t0
            # 把**按下瞬间**的几何记死。拖动过程中列表会不停回喂新的
            # first/last 来重画滑块，如果拿实时值去换算，滑块就追着自己跑：
            # 鼠标挪几像素，算出来的目标值已经翻倍，一冲到底。
            self._drag_head = head
            self._drag_span = max(1.0, length - head * 2)
            self._drag_room = max(1e-6, self._drag_span - th)
            self._drag_frac = min(1.0, max(0.0, self._last - self._first))
            self._draw()
        elif c < head + 2:                  # 两端的三角 = 单步
            self._unit(-1)
        elif c > length - head - 2:         # （判定放宽 2px，小三角本来就难点中）
            self._unit(1)
        else:                               # 轨道的空档 = 翻页
            self._page(-1 if c < t0 else 1)

    def _length(self) -> float:
        return float(self.winfo_height() if self._vertical
                     else self.winfo_width())

    def _on_motion(self, event) -> None:
        if not self._dragging or not self._command:
            return
        # 换算成"滑块顶端该落在整条内容的百分之几"——moveto 要的就是这个
        # 绝对值（0=顶端，1-可见比例=底端）。别在这里再叠加当前的 first/last，
        # 那是相对量，叠上去就成了自我累积。
        pos = min(self._drag_room,
                  max(0.0, self._coord(event) - self._grab - self._drag_head))
        top = (pos / self._drag_room) * (1.0 - self._drag_frac)
        self._command("moveto", min(1.0, max(0.0, top)))

    def _on_release(self, _event=None) -> None:
        if self._dragging:
            self._dragging = False
            self._draw()


class FolderTable(tk.Frame):
    """
    路径列表（Canvas 自绘）。

    为什么不用 Treeview：Treeview 只能**整体**横向滚动，做不到
    「路径列自己横向滚动、其余列位置固定」，而这正是需求要求的。
    自绘之后还有一个好处：列宽完全按内容算，不会被用户拖歪。

    绘制顺序讲究：路径文本先画（允许向右溢出），随后用固定列的底色
    把溢出部分盖掉 —— 效果等同于"路径列被裁剪"，而 Canvas 本身不提供裁剪。
    """

    HEADER_H = 29
    ROW_H = 26
    SUB_H = 22            # 文件子行的高度（比路径行矮，才看得出主从关系）
    PAD = 8
    CHECK_W = 28          # 最左侧勾选区的固定宽度
    ARROW_W = 14          # 路径行前的展开三角占位（收起时也占，避免文字左右跳）

    # (键, 标题, 宽度, 对齐)  宽度 None = 弹性列（路径）
    # 宽度按「字号 11」下的实际内容量过：标题中文字宽 + 内容 + 内边距
    COLUMNS = (
        ("path", i18n.t("table.path"), None, "w"),
        ("encode", i18n.t("table.to_encode"), 68, "center"),
        ("skip", i18n.t("state.skipped"), 52, "center"),
        ("duration", i18n.t("table.duration"), 80, "center"),
        ("size", i18n.t("table.size"), 96, "center"),
        ("progress", i18n.t("state.done"), 86, "center"),
    )

    FIXED_W = sum(w for _, _, w, _ in COLUMNS if w)
    MIN_PATH_W = 150

    def __init__(self, parent, on_select=None, on_context=None, on_activate=None,
                 on_check_changed=None):
        # 底色用 BG_PANEL：右下角那格空着（两条滚动条交汇处），
        # 用面板色才和滚动条连成一片，不会露出一个深色小方块
        super().__init__(parent, bg=BG_PANEL)

        self._on_select = on_select
        self._on_context = on_context
        self._on_activate = on_activate
        self._on_check_changed = on_check_changed
        # 展开状态变化后要重建数据（明细是外部喂的），由主窗口挂上
        self._on_expand_changed = None
        self.rows: List[Dict] = []
        self.selected_path: Optional[str] = None
        # 勾选状态按路径存：列表每 500ms 全量重建，不能挂在 rows 上
        self.checked: set = set()
        # 展开状态同样按路径存，理由同上。
        # 默认全部收起 —— 一个路径几十个文件，全展开会把列表撑得很长，
        # 想核对细节时才点开（2026-11-28 用户定的）。
        self._expanded: set = set()
        self._check_locked = False

        self._x_offset = 0.0      # 路径列的横向偏移（像素）
        self._first_row = 0       # 首个可见行号（由 _scroll_y 推出，不要直接改）
        # 滚动位置用**像素**而不是行号：按行滚会让"展开 + 5 个路径"这种
        # 内容只够滚几步，看着像卡住（2026-11-28 用户报的）。
        self._scroll_y = 0.0
        self._max_x = 0.0         # 横向可滚动上限
        self._spin_angle = 0      # 扫描中转圈的当前角度（度）

        self._font = tkfont.Font(family=FONT_FAMILY, size=UI_FONT_SIZE)
        self._font_small = tkfont.Font(family=FONT_FAMILY, size=UI_FONT_SMALL_SIZE)
        self._font_mono = tkfont.Font(family=MONO_FAMILY, size=UI_FONT_SIZE)

        self.canvas = tk.Canvas(self, bg=BG_PANEL, highlightthickness=0, bd=0)
        self.xbar = SlimScrollbar(self, orient="horizontal",
                                  command=self._on_xscroll)
        self.ybar = SlimScrollbar(self, orient="vertical",
                                  command=self._on_yscroll)

        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.ybar.grid(row=0, column=1, sticky="ns")
        self.xbar.grid(row=1, column=0, sticky="ew")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Button-3>", self._on_right_click)
        self.canvas.bind("<Double-1>", self._on_double_click)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Shift-MouseWheel>", self._on_shift_wheel)

    # ================= 尺寸 =================

    def _path_width(self) -> int:
        return max(self.MIN_PATH_W,
                   self.canvas.winfo_width() - self.FIXED_W - self.CHECK_W)

    def _visible_count(self) -> int:
        """
        可见行数。**故意按最多的行数（全展开）估算**：
        这样可见行数和展开状态无关，滚动范围算错时不会把内容锁死。

        真正的停止位置由 `_max_first()` 按实际高度决定。
        """
        avail = self.canvas.winfo_height() - self.HEADER_H
        return max(1, avail // self.ROW_H)

    def _row_height(self, row: Dict) -> int:
        """这一行在屏幕上占多高：路径行 = ROW_H，展开的话还要加上子行。"""
        height = self.ROW_H
        if row.get("path") in self._expanded:
            height += self.SUB_H * len(row.get("files") or [])
        return height

    def _total_height(self) -> int:
        """所有行加起来的像素高度（含已展开的子行）。"""
        return sum(self._row_height(r) for r in self.rows)

    def _row_offsets(self) -> List[int]:
        """
        每一行顶端的 y 偏移（相对表头下方），按累积高度算。

        子行让行高不再相等，`idx * ROW_H` 这种算法就失效了 ——
        点击命中、绘制、滚动都必须走这张表。
        """
        offsets = []
        y = 0
        for row in self.rows:
            offsets.append(y)
            y += self._row_height(row)
        return offsets

    def _max_first(self) -> int:
        """
        第一个可见行的最大索引（滚到底时停在哪一行）。

        判据：**让最后一行刚好出现在视口底部**。即取最大的 idx，
        使 `total - offsets[idx] < avail`（从这一行画下去已经装不下整个视口，
        所以最后一行必然落在视口内）。

        ⚠️ 不能写成 `total - offsets[idx] >= avail`：那个条件下最靠后的
        满足项永远偏小，滚到底时底部会空出一截，最后几行根本看不到
        （2026-11-28 用户报的"滚不到最下面"就是这个）。
        """
        avail = self.canvas.winfo_height() - self.HEADER_H
        if avail <= 0:
            return 0
        total = self._total_height()
        if total <= avail:
            return 0
        offsets = self._row_offsets()
        best = 0
        for idx in range(len(offsets)):
            if total - offsets[idx] < avail:
                best = idx
        return best

    # ================= 数据 =================

    def set_rows(self, rows: List[Dict]) -> None:
        old = {r.get("path") for r in self.rows}
        new = {r.get("path") for r in rows}
        self.checked &= new
        if not self._check_locked:
            self.checked |= (new - old)
        self.rows = rows
        self._clamp()
        self._redraw()

    def checked_paths(self) -> set:
        return set(self.checked)

    def set_check_locked(self, locked: bool) -> None:
        if self._check_locked == locked:
            return
        self._check_locked = locked
        self._redraw()

    def _all_state(self) -> str:
        paths = [r.get("path") for r in self.rows]
        if not paths:
            return "none"
        n = sum(1 for p in paths if p in self.checked)
        if n == 0:
            return "none"
        return "all" if n == len(paths) else "some"

    def _toggle_check(self, path: str) -> None:
        if self._check_locked:
            return
        if path in self.checked:
            self.checked.discard(path)
        else:
            self.checked.add(path)
        self._redraw()
        if self._on_check_changed:
            self._on_check_changed()

    def _toggle_all(self) -> None:
        if self._check_locked:
            return
        if self._all_state() == "all":
            self.checked.clear()
        else:
            self.checked = {r.get("path") for r in self.rows}
        self._redraw()
        if self._on_check_changed:
            self._on_check_changed()

    def select(self, path: Optional[str]) -> None:
        self.selected_path = path
        self._redraw()

    def selected(self) -> Optional[str]:
        return self.selected_path

    # ================= 滚动 =================

    def _longest_path_w(self) -> int:
        if not self.rows:
            return 0
        return max(self._font.measure(r.get("path", "")) for r in self.rows) \
            + self.PAD * 2

    def _clamp(self) -> None:
        self._max_x = max(0.0, float(self._longest_path_w() - self._path_width()))
        self._x_offset = max(0.0, min(self._x_offset, self._max_x))

        # 滚动位置按**实际高度**夹住：展开/收起会让总高度变
        self._apply_scroll()
        self._sync_xbar()
        self._sync_ybar()

    def _sync_xbar(self) -> None:
        view = self._path_width()
        if self._max_x <= 0:
            self.xbar.set(0, 1)
        else:
            total = view + self._max_x
            self.xbar.set(self._x_offset / total, (self._x_offset + view) / total)

    def _sync_ybar(self) -> None:
        """
        自己算可见区间喂给滚动条。

        列表用的是普通 item 而不是 scrollregion，Canvas 的 yscrollcommand
        不会触发；可见行由 _first_row / _visible_count 算，直接喂。
        """
        total = len(self.rows)
        if total <= 0:
            self.ybar.set(0, 1)
            return
        avail = max(1, self.canvas.winfo_height() - self.HEADER_H)
        full = max(1, self._total_height())
        # 直接用像素位置喂，和 _on_yscroll 的 moveto 换算正好互逆
        top = min(self._scroll_y, max(0.0, full - avail))
        self.ybar.set(top / full, min(1.0, (top + avail) / full))

    def _on_xscroll(self, *args) -> None:
        if args[0] == "moveto":
            self._x_offset = float(args[1]) * (self._path_width() + self._max_x)
        elif args[0] == "scroll":
            step = int(args[1])
            if len(args) > 2 and args[2] == "pages":
                step *= max(1, self._path_width() // 40)
            self._x_offset += step * 28
        self._x_offset = max(0.0, min(self._x_offset, self._max_x))
        self._sync_xbar()
        self._redraw()

    def _max_scroll(self) -> float:
        """滚动位置的上限（像素）。内容不足一屏时为 0。"""
        avail = self.canvas.winfo_height() - self.HEADER_H
        return max(0.0, float(self._total_height() - max(0, avail)))

    def _apply_scroll(self) -> None:
        """把像素位置夹到合法范围，并推出首个可见行号。"""
        self._scroll_y = max(0.0, min(self._scroll_y, self._max_scroll()))
        offsets = self._row_offsets()
        if not offsets:
            self._first_row = 0
            return
        # 二分找第一行满足 offset + 行高 > scroll_y（这一行还露出一部分）
        lo, hi = 0, len(offsets) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if offsets[mid] + self._row_height(self.rows[mid]) <= self._scroll_y:
                lo = mid + 1
            else:
                hi = mid
        self._first_row = lo

    def _on_yscroll(self, *args) -> None:
        full = max(1.0, float(self._total_height()))
        avail = max(1, self.canvas.winfo_height() - self.HEADER_H)
        if args[0] == "moveto":
            # 滚动条给的是 0~1 的比例（按整块内容的像素比例）
            self._scroll_y = float(args[1]) * full
        elif args[0] == "scroll":
            step = int(args[1])
            if len(args) > 2 and args[2] == "pages":
                # 翻页：整屏高度，留一点重叠好找回原来的位置
                self._scroll_y += step * max(1, avail - self.ROW_H)
            else:
                # 滚轮一格 = 3 行的高度（Windows 的常见手感），
                # 但不小于 1 行，免得行高特别小时滚不动
                self._scroll_y += step * max(self.ROW_H, self.ROW_H * 3)
        self._apply_scroll()
        self._sync_ybar()
        self._redraw()

    def _on_wheel(self, event) -> None:
        # 一次滚多少由 _on_yscroll 决定；这里只把方向换算成 ±1
        self._on_yscroll("scroll", -1 if event.delta > 0 else 1)

    def _on_shift_wheel(self, event) -> None:
        self._on_xscroll("scroll", -1 if event.delta > 0 else 1)

    # ================= 交互 =================

    def _row_index_at(self, y: int) -> Optional[int]:
        """
        y 坐标落在哪一行。

        ⚠️ 坐标口径必须和绘制**完全一致**：绘制用的是
        `HEADER_H + (offsets[idx] - offsets[first_row])`，即**相对首行**的位移，
        这里也必须先减掉 `offsets[first_row]` 再比。
        直接拿 `y - HEADER_H` 去比绝对偏移，滚动之后就整体差了一个
        `offsets[first_row]` —— 表现是"点这行选中上面那行"、
        "点三角没反应、点下面的空白反而折叠"（2026-11-28 用户报的）。
        """
        if y < self.HEADER_H:
            return None
        offsets = self._row_offsets()
        if not offsets:
            return None
        # 换算回**内容坐标**再比：画布上这一点的内容位置是 scroll_y + (y - 表头)
        target = self._scroll_y + (y - self.HEADER_H)
        first = self._first_row if self._first_row < len(offsets) else 0
        for idx in range(first, len(offsets)):
            start = offsets[idx]
            end = start + self._row_height(self.rows[idx])
            if start <= target < end:
                return idx
        return None

    def _pick(self, index: int) -> None:
        self.selected_path = self.rows[index]["path"]
        self._redraw()
        if self._on_select:
            self._on_select(self.selected_path)

    def _toggle_expand(self, path: str) -> None:
        """展开/收起这条路径的文件列表。展开状态按路径记，重建列表不会丢。"""
        if path in self._expanded:
            self._expanded.discard(path)
        else:
            self._expanded.add(path)
        self._after_expand()

    def expand_all(self, on: bool = True) -> None:
        """全部展开 / 全部收起（右键菜单用）。"""
        if on:
            self._expanded = {r.get("path") for r in self.rows
                              if r.get("file_count") or r.get("files")}
        else:
            self._expanded.clear()
        self._scroll_y = 0.0
        self._after_expand()

    def set_on_expand_changed(self, callback) -> None:
        """
        展开状态变了要通知外面**重建数据**。

        表格里的 `files` 是 `_refresh_list` 喂进来的（收起时不构造明细），
        所以只翻转 `_expanded` 再重画是不够的 —— 那样展开出来是空的，
        必须让主窗口重新跑一次 `_refresh_list`。
        """
        self._on_expand_changed = callback

    def _after_expand(self) -> None:
        """
        展开状态变了：先让外面重建数据（明细要重新构造），再重画。

        顺序不能反：直接 `_redraw()` 时 `files` 还是旧的（收起时是空的），
        画出来就是一条空的展开行。
        """
        callback = getattr(self, "_on_expand_changed", None)
        if callback:
            try:
                callback()
            except Exception:
                pass
        self._redraw()

    def _on_click(self, event) -> None:
        if event.x < self.CHECK_W:
            if event.y < self.HEADER_H:
                self._toggle_all()
                return
            idx = self._row_index_at(event.y)
            if idx is not None:
                self._toggle_check(self.rows[idx]["path"])
            return
        idx = self._row_index_at(event.y)
        if idx is None:
            return
        # 点在三角那一列**且落在路径行本体上** → 只切换展开，不改选中。
        #
        # ⚠️ 必须连路径行的高度一起判：子行在命中上归属路径行，
        # 只看 x 的话，点子行左侧那片区域也会折叠 ——
        # 用户看到的三角明明在上面一行，点它没反应、点下面的空白反而折叠
        # （2026-11-28 用户报的）。
        # 行顶在画布上的位置，口径同绘制：内容偏移 - 滚动量
        row_top = self.HEADER_H + self._row_offsets()[idx] - self._scroll_y
        on_path_row = row_top <= event.y < row_top + self.ROW_H
        if (self.CHECK_W <= event.x < self.CHECK_W + self.ARROW_W
                and on_path_row
                and (self.rows[idx].get("file_count")
                     or self.rows[idx].get("files"))):
            self._toggle_expand(self.rows[idx]["path"])
            return
        self._pick(idx)

    def _on_double_click(self, event) -> None:
        idx = self._row_index_at(event.y)
        if idx is None:
            return
        # 双击路径行 = 展开/收起（比"打开文件夹"更常用），
        # 原来双击是"打开源文件夹"，挪到右键菜单，那条还在
        self._pick(idx)
        path = self.rows[idx]["path"]
        if (self.rows[idx].get("file_count")
                or self.rows[idx].get("files")):
            self._toggle_expand(path)
            return
        if self._on_activate:
            self._on_activate(self.selected_path)

    def _on_right_click(self, event) -> None:
        idx = self._row_index_at(event.y)
        if idx is None:
            return
        self._pick(idx)
        if self._on_context:
            self._on_context(event)

    # ================= 绘制 =================

    def tick_spin(self) -> None:
        """推进转圈一帧（只在有行处于扫描中时才需要调用）。"""
        self._spin_angle = (self._spin_angle + 24) % 360
        self._redraw()

    def _draw_checkbox(self, canvas, x: int, y: int,
                       state, locked: bool = False) -> None:
        """勾选框用几何线画勾，不依赖字体里有没有对应字形。"""
        mark = FG_DIM if locked else ACCENT
        canvas.create_rectangle(x, y, x + 12, y + 12,
                                outline=FG_DIM,
                                fill=BG_HEAD if locked else BG_PANEL,
                                width=1)
        if state is True or state == "all":
            canvas.create_line(x + 2, y + 6, x + 5, y + 9,
                               x + 10, y + 3, fill=mark, width=2)
        elif state == "some":
            canvas.create_line(x + 3, y + 6, x + 9, y + 6,
                               fill=mark, width=2)

    def _redraw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")

        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width <= 1 or height <= 1:
            return

        self._clamp()
        path_w = self._path_width()

        self._draw_header(width, path_w)

        # 按像素偏移画：`offsets[idx] - scroll_y` 是这一行顶端在画布上的 y。
        # 不用"相对首行"的算法 —— 那样只能整行跳动，展开后的内容滚动起来
        # 会一顿一顿的（2026-11-28 用户报的"不像一个整体往下滚"）。
        offsets = self._row_offsets()
        view_h = height - self.HEADER_H
        scroll = self._scroll_y
        for idx in range(self._first_row, len(self.rows)):
            top = offsets[idx] - scroll
            if top >= view_h + self.ROW_H + self.SUB_H * 64:
                # 只挡住"离视口还远"的行，省绘制量。
                # 必须留够余量：溢出的内容要被下面的擦除带盖掉，
                # 但它们得先画出来，否则擦出来的底色和旁边对不上。
                break
            y = self.HEADER_H + top
            self._draw_row(idx, y, self.rows[idx], path_w, width)

        canvas.create_line(0, self.HEADER_H, width, self.HEADER_H,
                           fill=BORDER, width=1)

        # ---- 视口之外的内容擦掉 ----
        # Canvas 没有裁剪区，所以采取"画完再盖"：
        # 顶部用表头盖、底部用面板底色盖。这样路径行和子行都是**同样地**
        # 露出半截，底部不会再随滚动一跳一跳。
        if width > 1 and height > 0:
            canvas.create_rectangle(0, self.HEADER_H + view_h,
                                    width, height + 4,
                                    fill=BG_PANEL, outline="")

        # 表头最后画一遍盖在最上面（滚动时列表首行会露出半截到表头里）
        self._draw_header(width, path_w)

        if not self.rows:
            canvas.create_text(width / 2, self.HEADER_H + 40 - TEXT_LIFT,
                               text=i18n.t("summary.empty_drag"),
                               fill=FG_DIM, font=self._font)

    def _draw_header(self, width: int, path_w: int) -> None:
        canvas = self.canvas
        canvas.create_rectangle(0, 0, width, self.HEADER_H, fill=BG_HEAD, outline="")
        mid = self.HEADER_H / 2 - TEXT_LIFT

        self._draw_checkbox(canvas, self.PAD + 4, int(mid - 6),
                            self._all_state(), locked=self._check_locked)

        x = self.PAD + self.CHECK_W
        for _key, title, col_w, _align in self.COLUMNS:
            if col_w is None:
                canvas.create_text(x, mid, text=title, anchor="w",
                                   fill=FG_DIM, font=self._font_small)
                x += path_w
            else:
                canvas.create_text(x + col_w / 2, mid, text=title, anchor="center",
                                   fill=FG_DIM, font=self._font_small)
                x += col_w
        fixed_x = self.CHECK_W + path_w
        canvas.create_line(fixed_x, 0, fixed_x, self.HEADER_H,
                           fill=BORDER, width=1)

    def _draw_arrow(self, canvas, x: float, y: float, expanded: bool,
                    color: str) -> None:
        """
        展开三角：收起画 ▸（朝右），展开画 ▾（朝下）。

        用多边形画，不依赖字体里有没有这两个字形 —— 换字体时不会变成方框。
        """
        mid = y + self.ROW_H / 2 - TEXT_LIFT
        if expanded:
            points = (x, mid - 2, x + 8, mid - 2, x + 4, mid + 3)
        else:
            points = (x, mid - 4, x + 8, mid, x, mid + 4)
        canvas.create_polygon(*points, fill=color, outline="")

    def _draw_row(self, idx: int, y: int, row: Dict, path_w: int, total_w: int) -> None:
        canvas = self.canvas
        selected = row.get("path") == self.selected_path
        base = SEL_BG if selected else (ROW_ODD if idx % 2 else BG_PANEL)
        mid = y + self.ROW_H / 2 - TEXT_LIFT
        expanded = row.get("path") in self._expanded
        files = row.get("files") or []
        # 用 file_count 而不是 files：收起时明细是空的，但三角照样要画，
        # 否则用户根本不知道这一行能点开
        has_files = bool(row.get("file_count") or files)

        canvas.create_rectangle(0, y, total_w, y + self.ROW_H, fill=base, outline="")
        fixed_x = self.CHECK_W + path_w

        # 路径：绘制在可能为负的 x 上，右侧溢出由后面的固定列底色盖掉。
        # 颜色就是这个路径的状态（白/灰/绿/橙），由 _refresh_list 决定
        canvas.create_text(self.PAD + self.CHECK_W + self.ARROW_W - self._x_offset,
                           mid,
                           text=row.get("path", ""), anchor="w",
                           fill=row.get("path_color") or FG_PENDING,
                           font=self._font)

        # 勾选区底色盖住路径文字横向滚动后溢出到左侧的部分，再画勾选框
        canvas.create_rectangle(0, y, self.CHECK_W, y + self.ROW_H,
                                fill=base, outline="")
        self._draw_checkbox(canvas, self.PAD + 4, int(mid - 6),
                            row.get("path") in self.checked,
                            locked=self._check_locked)

        # 展开三角也盖一层底色：路径横向滚动时不能压在勾选框上
        if has_files:
            canvas.create_rectangle(self.CHECK_W, y,
                                    self.CHECK_W + self.ARROW_W,
                                    y + self.ROW_H, fill=base, outline="")
            self._draw_arrow(canvas, self.CHECK_W + 3, y, expanded,
                             FG_DIM if not expanded else FG)

        x = fixed_x
        for key, _title, col_w, align in self.COLUMNS[1:]:
            canvas.create_rectangle(x, y, x + col_w, y + self.ROW_H,
                                    fill=base, outline="")
            value = row.get(key, "")

            # 扫描中的行：在「完成」列左侧画一个转圈（Canvas 画弧，不依赖字体，
            # 避免某些字体缺字形时显示成方框）
            spinning = (key == "progress" and row.get("spinning"))
            if spinning:
                cx = x + 12
                canvas.create_arc(cx - 5, mid - 5, cx + 5, mid + 5,
                                  start=self._spin_angle, extent=280,
                                  style="arc",
                                  outline=row.get("progress_color") or FG_WARN,
                                  width=2)

            if value:
                font = self._font_mono if key in ("duration", "size", "progress") else self._font
                if align == "center":
                    tx = x + col_w / 2 + (8 if spinning else 0)
                    canvas.create_text(tx, mid, text=value,
                                       anchor="center",
                                       fill=row.get(f"{key}_color") or FG_DIM, font=font)
                else:
                    canvas.create_text(x + self.PAD, mid, text=value, anchor="w",
                                       fill=row.get(f"{key}_color") or FG_DIM, font=font)
            x += col_w

        canvas.create_line(0, y + self.ROW_H, total_w, y + self.ROW_H,
                           fill=BORDER, width=1)
        canvas.create_line(fixed_x, y, fixed_x, y + self.ROW_H,
                           fill=BORDER, width=1)

        if expanded and files:
            self._draw_files(y + self.ROW_H, row, path_w, total_w)

    def _draw_files(self, top: int, row: Dict, path_w: int, total_w: int) -> None:
        """
        画展开后的文件子行。

        只写三样：**文件名 / 体积 / 状态**。其余列留空 ——
        这些是文件级信息，路径行那几列（可压缩/跳过/时长）对单个文件
        没有对应含义，填进去只会让人以为又有四个数字在变。

        子行不参与勾选：勾选是"整条路径压不压"，不是挑单个文件。
        """
        canvas = self.canvas
        # 子行底色比路径行暗一档，形成视觉上的"从属"关系。
        # 同一组内不再逐行交替：文件属于同一条路径，交替反而像两组数据。
        sub_bg = BG_HEAD
        size_x = self.CHECK_W + path_w + self._col_x_offset("size")
        size_w = self._col_w("size")
        prog_x = self.CHECK_W + path_w + self._col_x_offset("progress")
        prog_w = self._col_w("progress")

        for i, item in enumerate(row.get("files") or []):
            y = top + i * self.SUB_H
            # `top` 是**画布坐标**（已含表头高度），所以只按 0 判断。
            # 下方不提前 break：溢出的部分由 _redraw 结尾统一擦掉，
            # 让子行和路径行一样能露出半截（2026-11-28 用户报的底部跳动）。
            if y + self.SUB_H <= self.HEADER_H:
                continue
            mid = y + self.SUB_H / 2 - TEXT_LIFT
            canvas.create_rectangle(0, y, total_w, y + self.SUB_H,
                                    fill=sub_bg, outline="")
            # 左侧缩进：对齐路径文字（勾选区 + 三角 + 一格），让人看出层级
            x = self.CHECK_W + self.ARROW_W - self._x_offset
            canvas.create_text(x + self.PAD, mid,
                               text=item.get("name", ""), anchor="w",
                               fill=item.get("name_color") or FG_DIM,
                               font=self._font)

            # 固定列（体积/状态）底色要盖住左侧溢出的文件名，
            # 否则长文件名会横穿数字
            if item.get("size"):
                canvas.create_rectangle(size_x, y, size_x + size_w,
                                        y + self.SUB_H, fill=sub_bg, outline="")
                canvas.create_text(size_x + size_w / 2, mid,
                                   text=item["size"], anchor="center",
                                   fill=FG_DIM, font=self._font_mono)

            if item.get("state"):
                canvas.create_rectangle(prog_x, y, prog_x + prog_w,
                                        y + self.SUB_H, fill=sub_bg, outline="")
                canvas.create_text(prog_x + prog_w / 2, mid,
                                   text=item["state"], anchor="center",
                                   fill=item.get("state_color") or FG_DIM,
                                   font=self._font_small)

            # 子行之间的细线用更淡的颜色：太重会和路径行分隔线打架
            if i < len(row.get("files") or []) - 1:
                canvas.create_line(self.CHECK_W + self.ARROW_W, y + self.SUB_H,
                                   total_w, y + self.SUB_H,
                                   fill=BG_PANEL, width=1)

    def _col_x_offset(self, key: str) -> int:
        """某列相对「路径列右端」的起始 x。"""
        x = 0
        for k, _title, col_w, _align in self.COLUMNS[1:]:
            if k == key:
                return x
            x += col_w
        return x

    def _col_w(self, key: str) -> int:
        for k, _title, col_w, _align in self.COLUMNS:
            if k == key:
                return col_w or 0
        return 0


class StripedBar(tk.Canvas):
    """
    带流动斜纹的进度条（Canvas 自绘）。

    为什么不用 ttk.Progressbar：ttk 的进度条没法加斜纹，更没法让斜纹动起来。
    自绘之后只多一个 tick() —— 处理中每帧把相位往前推一点即可。

    斜纹画法：一条 45° 线段从底边 (x, h) 走到顶边 (x+h, 0)，按固定间距平铺。
    超出填充区的那部分按端点插值裁掉，否则斜纹会画到进度条外面去。
    """

    STRIPE_GAP = 7     # 相邻斜纹的间距（像素）
    STRIPE_W = 3       # 斜纹线宽
    STEP = 2           # 每帧推进的像素

    def __init__(self, parent, height: int = 14, width: Optional[int] = None,
                 trough: str = "#333333", fill: str = ACCENT,
                 stripe: str = "#4aa8e0"):
        super().__init__(parent, height=height, width=width or 1,
                         bg=trough, highlightthickness=0, bd=0, takefocus=0)
        self._h = height
        self._fill = fill
        self._stripe = stripe
        self._value = 0.0
        self._phase = 0
        self._animate = False
        # 必须绑：pack 布局敲定宽度之前 winfo_width() 是 1，那一次 _draw 等于白画；
        # 没有这个回调，进度条会一直空着直到下次 set()。
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, value: float, animate: bool = False) -> None:
        """value 取 0~1。animate=True 时斜纹会流动。"""
        self._value = max(0.0, min(1.0, float(value)))
        self._animate = bool(animate)
        self._draw()

    def tick(self) -> None:
        """推进一帧。没在动就直接返回，不做无谓重绘。"""
        if not self._animate:
            return
        self._phase = (self._phase + self.STEP) % (self._h + self.STRIPE_GAP)
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1:
            return

        fill_w = int(round(w * self._value))
        if fill_w <= 0:
            return
        self.create_rectangle(0, 0, fill_w, h, fill=self._fill, outline="")
        if not self._animate:
            return

        period = h + self.STRIPE_GAP
        x = float(-period + (self._phase % period))
        while x < fill_w:
            x1, y1 = x, float(h)
            x2, y2 = x + h, 0.0
            if x2 > 0 and x1 < fill_w:
                # 裁剪到 [0, fill_w]：x 越界多少，y 就按比例回退多少
                if x1 < 0:
                    t = (0 - x1) / (x2 - x1)
                    y1 = y1 + (y2 - y1) * t
                    x1 = 0.0
                if x2 > fill_w:
                    t = (fill_w - x1) / (x2 - x1)
                    y2 = y1 + (y2 - y1) * t
                    x2 = float(fill_w)
                if x2 > x1:
                    self.create_line(x1, y1, x2, y2,
                                     fill=self._stripe, width=self.STRIPE_W)
            x += period


class HardwareBar(tk.Canvas):
    """
    底行左侧的硬件占用条（Canvas 自绘）。

    **整体宽度恒定**的做法：每个数值都用 anchor="e" 右对齐到**算死的坐标**。
    所以 CPU 从 3% 跳到 100% 时，只有它自己的左端在动，右端和后面所有
    格子纹丝不动 —— 靠"给数字预留位数"做不到（这个字体里数字宽度随字形
    有零头，凑出来必然差一两个像素）。

    四格都是**压缩效率**指标，跟"这台机器有多忙"无关：
      · NVENC / NVDEC —— 显卡编解码专用单元的负载（整机口径。
        按进程拿不到：nvidia-smi 在 WDDM 下没有逐进程的编码器占用，
        但压片时显卡基本被 ffmpeg 独占，整机数够用）。NVENC 到高位说明
        再加并发也不会更快。
      · 磁盘写 —— **只算本程序自己起的 ffmpeg**（procstat 的 IO 计数），
        用来判断瓶颈是不是落在磁盘。
      · 倍速 —— 总片长 ÷ 总耗时，跨素材、跨机器可比。

    空闲时值一律显示 "-"，连采样都不跑。
    """

    # (键, 标签, 标签左端 x, 数值右端 x) —— 坐标一次算死，见上
    _LAYOUT = (
        ("enc", "NVENC", 0, 56),
        ("dec", "NVDEC", 92, 148),
        ("io", i18n.t("hw.disk_write"), 184, 286),
        ("speed", i18n.t("hw.speed"), 322, 392),
    )
    _H = 20

    def __init__(self, parent, bg: str = BG):
        super().__init__(parent, height=self._H, width=1, bg=bg,
                         highlightthickness=0, bd=0, takefocus=0)
        self._font = tkfont.Font(family=FONT_FAMILY, size=UI_FONT_SMALL_SIZE)
        self._items: Dict[str, int] = {}
        self._labels: List[int] = []
        mid = self._H // 2 - TEXT_LIFT
        for key, label, lx, rx in self._LAYOUT:
            self._labels.append(self.create_text(
                lx, mid, text=label, anchor="w", fill=FG_DIM, font=FONT_SMALL))
            self._items[key] = self.create_text(
                rx, mid, text="-", anchor="e", fill=FG_DIM, font=FONT_SMALL)
        self._hint = self.create_text(
            0, mid, text="", anchor="w", fill=FG_DIM, font=FONT_SMALL)
        self._on_hint = False

    def set_values(self, data: Optional[Dict[str, Optional[float]]]) -> None:
        """
        data=None 或空 → 空闲，全部显示灰色的 "-"。
        有数据 → 只填拿得到的格子，拿不到的还是 "-"。
        """
        if self._on_hint:
            return
        for key, _label, _lx, _rx in self._LAYOUT:
            text = "-"
            color = FG_DIM
            if data:
                raw = data.get(key)
                if raw is not None:
                    text = str(raw)
                    color = FG
            self.itemconfigure(self._items[key], text=text, fill=color)

    def show_hint(self, text: str) -> None:
        """
        显示操作提示（覆盖硬件条）；传空串恢复硬件。

        提示文字会按当前宽度截断 —— Canvas 不像 Label 会自动收窄，
        超长的话右边会被直接切掉，看起来像显示错了。
        """
        want = bool(text)
        if want:
            avail = max(80, self.winfo_width() - 4)
            if self._font.measure(text) > avail:
                cut = text
                while cut and self._font.measure(cut + "…") > avail:
                    cut = cut[:-1]
                text = cut + "…"
            self.itemconfigure(self._hint, text=text)
        if want != self._on_hint:
            self._on_hint = want
            state = "hidden" if want else "normal"
            for key, _l, _x, _rx in self._LAYOUT:
                self.itemconfigure(self._items[key], state=state)
            for item in self._labels:
                self.itemconfigure(item, state=state)
            self.itemconfigure(self._hint, state="normal" if want else "hidden")
        if not want:
            self.itemconfigure(self._hint, text="")


class VidSlimApp:
    """主应用。"""

    def __init__(self, sample_cache=None, state=None, rule_store=None,
                 runtime_store=None,
                 enable_tray: bool = True, restore: bool = True):
        self.engine = engine.Engine(sample_cache=sample_cache, state=state,
                                    rule_store=rule_store,
                                    runtime_store=runtime_store)

        # 界面语言必须在**创建任何控件之前**定下来：Tk 的文字是建的时候
        # 写死的，之后再 set_language 只会让新弹出的窗口变、已存在的不会变。
        # 切换语言的入口在应用配置里，保存后提示重启 —— 重启走的正是这条路径。
        i18n.set_language(self.engine.run.language)

        # 配置加载时的提示（老格式迁移、手改值被夹取、坏文件恢复）只进日志 ——
        # 这类事用户帮不上忙，弹窗只会打断；真出问题查日志能对上。
        for note in (list(self.engine.rules.load_notes)
                     + list(self.engine.runtime.load_notes)):
            try:
                logger.event("config loaded", note=note)
            except Exception:
                pass
        self.root = tk.Tk()
        self._tray = None
        self._quitting = False
        self._restarting = False
        self._last_snapshot: Dict = {}
        self._selected_path: Optional[str] = None
        self._job_by_path: Dict[str, engine.FolderJob] = {}
        self._subdir_names: Dict[str, List[str]] = {}
        self._hints: Dict[str, str] = {}
        self._ui_errors = set()      # 界面异常去重（同一种错只记一次日志）
        self._single_guard: Optional[single.SingleInstance] = None
        # 别的线程（托盘、被第二个实例唤醒）排下来的动作，主循环取走执行
        self._ui_queue: List[tuple] = []
        self._ui_lock = threading.Lock()
        # 硬件占用：采样线程填，主循环画（界面控件只能主线程碰）
        self._hw: Optional[Dict[str, Optional[float]]] = None
        # 报告用的峰谷值统计：采样线程写，报告窗口读
        self._hw_stats = hwstats.HwStats()
        self._hw_busy = False
        # 两个定时器的 after id：退出前必须取消，否则窗口销毁后它们还会被
        # 触发，Tcl 会报 invalid command name（每次退出都往日志写一条假异常）
        self._tick_after: Optional[str] = None
        self._anim_after: Optional[str] = None
        self._was_running = False
        # 完成后自动关机（倒计时 / 复位 / 下次启动报告）
        self._auto_off = autoshutdown.AutoShutdown(self)
        # 量路径像素宽用的字体（每次 measure 都新建 Font 太浪费）
        self._path_font: Optional[tkfont.Font] = None

        self._setup_window()
        self._build_ui()
        self._enable_drop()
        self._watch_shutdown()
        self._start_hw_sampler()
        if enable_tray:
            self._setup_tray()
        if restore:
            self._restore_folders()

        # 清理上次中断留下的残骸（输出目录里的半成品 + 工具目录里的写文件临件）
        self.engine.cleanup_temp_files()

        # 启动时复位「完成后自动关机」：这个开关的语义是"这次跑完要关机"，
        # 一次有效。上次勾了没跑完就退出、或者关机被系统拦下，
        # 下次启动都不能让它自动生效（用户 2026-11-27 定的）。
        if self.engine.run.auto_shutdown:
            self.engine.set_auto_shutdown(False)

        # 上次退出时是暂停态 → 本次仍暂停，等用户点「继续压缩」
        if self.engine.state.paused:
            self.engine._pause_evt.set()
            self._set_status(i18n.t("tip.paused_restored"))

        self._tick()
        self._anim_tick()
        # 上次是"跑完自动关机"收尾的：报一下用了多久。只出现一次，
        # 取走标记时就已经删了 —— 用户点确定后不再提。
        self.root.after(400, self._show_auto_shutdown_report)

    # ==================================================================
    # 窗口
    # ==================================================================

    def _setup_window(self) -> None:
        root = self.root
        root.title(config.APP_TITLE)
        root.geometry(f"{config.WINDOW_W}x{config.WINDOW_H}")
        root.minsize(config.WINDOW_W, config.WINDOW_H)
        root.maxsize(config.WINDOW_W, config.WINDOW_H)
        root.resizable(False, False)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self._on_close_button)
        # 兜底：不管窗口是怎么没的（正常退出之外还有测试直接 destroy、
        # 意外关停），都要把两个定时器取消。否则 Tcl 在窗口销毁后仍会去
        # 取那些回调名，报 invalid command name。
        root.bind("<Destroy>", self._on_root_destroy, add="+")

        root.update_idletasks()
        pos = self.engine.state.get_window_pos()
        if pos and self._window_pos_valid(pos[0], pos[1]):
            # 恢复上次关闭时的位置
            root.geometry(f"+{pos[0]}+{pos[1]}")
        else:
            # 没有记录 / 记录已不在屏幕内 → 默认居中
            screen_w = root.winfo_screenwidth()
            screen_h = root.winfo_screenheight()
            x = (screen_w - config.WINDOW_W) // 2
            y = max(0, (screen_h - config.WINDOW_H) // 2 - 40)
            root.geometry(f"+{x}+{y}")

        self._setup_style()

    def _window_pos_valid(self, x: int, y: int) -> bool:
        """窗口位置是否至少部分落在当前（虚拟）屏幕内。

        换显示器 / 分辨率变小后，旧坐标可能跑到屏幕外看不见，
        这时要回退到默认居中，而不是让窗口消失。
        """
        w, h = config.WINDOW_W, config.WINDOW_H
        vx0 = self.root.winfo_vrootx()
        vy0 = self.root.winfo_vrooty()
        vx1 = vx0 + self.root.winfo_vrootwidth()
        vy1 = vy0 + self.root.winfo_vrootheight()
        # 要求至少 60px 宽、40px 高可见（够露出标题栏和拖动区）
        return (x + w > vx0 + 60 and x < vx1 - 60
                and y + h > vy0 + 40 and y < vy1 - 40)

    def _remember_window_pos(self) -> None:
        """记住当前窗口位置。只在窗口可见时记录（隐藏后坐标不可靠）。"""
        try:
            if self.root.state() != "normal":
                return
            self.engine.state.set_window_pos(
                self.root.winfo_x(), self.root.winfo_y())
        except tk.TclError:
            pass

    def _setup_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("Treeview",
                        background=BG_PANEL, fieldbackground=BG_PANEL,
                        foreground=FG, borderwidth=0, rowheight=21,
                        font=FONT)
        style.map("Treeview",
                  background=[("selected", SEL_BG)],
                  foreground=[("selected", "#ffffff")])
        style.configure("Treeview.Heading",
                        background=BG_HEAD, foreground=FG_DIM,
                        borderwidth=0, relief="flat", font=FONT_SMALL)
        style.map("Treeview.Heading", background=[("active", BG_HEAD)])

        style.configure("Slim.Horizontal.TProgressbar",
                        troughcolor="#333333", background=ACCENT,
                        borderwidth=0, thickness=14)
        style.configure("Thin.Horizontal.TProgressbar",
                        troughcolor="#333333", background="#4ec9b0",
                        borderwidth=0, thickness=8)

        # 滚动条不再用 ttk（见 SlimScrollbar）：clam 主题的滚动条底色写死成
        # 浅灰，在深色界面里就是一道亮条，改 style 也改不干净

    # ==================================================================
    # 界面
    # ==================================================================

    def _build_ui(self) -> None:
        self._build_toolbar()

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=10, pady=(6, 0))
        self._build_table(body)
        self._build_summary(body)
        self._build_progress(body)

        self._build_statusbar()

    def _make_button(self, parent, text, command, width=9, accent=False):
        # 用 FlatButton 而不是 tk.Button：后者在扁平样式下文字会往下偏 3px
        return FlatButton(
            parent, text=text, command=command, font=FONT, width=width,
            bg=ACCENT if accent else BG_HEAD,
            fg="#ffffff" if accent else FG,
            hover_bg=ACCENT_HOVER if accent else BORDER,
            hover_fg="#ffffff" if accent else FG,
            padx=6, pady=4,
        )

    def _build_toolbar(self) -> None:
        bar = tk.Frame(self.root, bg=BG, height=38)
        bar.pack(fill="x", padx=10, pady=(8, 0))
        bar.pack_propagate(False)

        # 两个配置入口按"跟机器有关 / 跟内容有关"分开：
        #   应用配置（编码器 / 并发 / 优先级）
        #   压缩配置（画质 / 分辨率 / 音频 / 门槛）
        # 单路径覆盖规则以后放列表右键菜单。
        self.btn_runtime = self._make_button(bar, i18n.t("toolbar.settings"), self._on_runtime,
                                             width=9)
        self.btn_runtime.pack(side="left", padx=(0, 6))

        self.btn_config = self._make_button(bar, i18n.t("toolbar.rules"), self._on_config,
                                            width=9)
        self.btn_config.pack(side="left", padx=(0, 6))

        self.btn_add = self._make_button(bar, i18n.t("toolbar.add"), self._on_add_folder, width=10)
        self.btn_add.pack(side="left", padx=(0, 6))

        # 删除路径不设按钮：对着那一行右键（见 _build_row_menu）。
        # 加路径有拖放、「添加文件夹」两条路，不接剪贴板。
        self.btn_refresh = self._make_button(bar, i18n.t("toolbar.refresh"), self._on_refresh, width=7)
        self.btn_refresh.pack(side="left", padx=(0, 18))

        self.btn_pause = self._make_button(bar, i18n.t("toolbar.pause"), self._on_pause_resume, width=10)
        self.btn_pause.pack(side="right", padx=(6, 0))

        self.btn_start = self._make_button(bar, i18n.t("toolbar.start"), self._on_start, width=10, accent=True)
        self.btn_start.pack(side="right")

    def _build_table(self, parent) -> None:
        wrap = tk.Frame(parent, bg=BG)
        wrap.pack(fill="both", expand=True)

        self.table = FolderTable(
            wrap,
            on_select=self._on_row_select,
            on_context=self._show_row_menu,
            on_activate=lambda _path: self._open_for("src"),
            on_check_changed=self._sync_start_button,
        )
        # 展开/收起后要重建数据：文件明细是 _refresh_list 按展开状态构造的，
        # 只重画不重建会展开出一条空行
        self.table.set_on_expand_changed(
            lambda: self._refresh_list(None))
        self.table.pack(fill="both", expand=True)

        # 右键菜单：列表里能做的事都放这儿，行内不再挤按钮
        self.row_menu = tk.Menu(self.root, tearoff=0, bg=BG_PANEL, fg=FG,
                                activebackground=ACCENT, activeforeground="#ffffff",
                                font=FONT, bd=0)
        self.row_menu.add_command(label=i18n.t("menu.view_report"), command=self._show_report)
        self.row_menu.add_separator()
        # 展开/收起全部：列表长的时候不想一条条点
        self.row_menu.add_command(label=i18n.t("menu.expand_all"),
                                  command=lambda: self.table.expand_all(True))
        self.row_menu.add_command(label=i18n.t("menu.collapse_all"),
                                  command=lambda: self.table.expand_all(False))
        self.row_menu.add_separator()
        self.row_menu.add_command(label=i18n.t("menu.open_source"), command=lambda: self._open_for("src"))
        self.row_menu.add_command(label=i18n.t("menu.open_output"), command=lambda: self._open_for("out"))
        self.row_menu.add_separator()
        self.row_menu.add_command(label=i18n.t("menu.resample"), command=self._on_refresh)
        self.row_menu.add_command(label=i18n.t("menu.retry_failed"), command=self._on_retry_failed)
        self.row_menu.add_command(label=i18n.t("menu.view_subdirs"), command=self._show_subdirs)
        self.row_menu.add_separator()
        self.row_menu.add_command(label=i18n.t("menu.open_logs"), command=self._open_log_dir)
        self.row_menu.add_separator()
        # 删除放在最后：这是唯一一个会改列表的操作，离常用的远一点
        self.row_menu.add_command(label=i18n.t("menu.remove"), command=self._on_remove_folder)

    def _enable_drop(self) -> None:
        """
        让主窗口接收从资源管理器拖进来的文件夹（一次拖几个就加几个）。

        登记失败不算错误 —— 只是少了拖放这条路，「添加路径」按钮照常能用，
        所以静默放过。
        """
        if not windrop.drop_enabled():
            # 只有环境变量 VIDSLIM_DISABLE_DROP=1 时才走到这里（排查用）。
            # 这时加文件夹只能走「添加路径」（剪贴板那条路已移除）。
            logger.event("drop", result="disabled, use the Add folder button")
            return
        try:
            self.root.update_idletasks()
            hwnd = self.root.winfo_id()
            # 只登记，不在回调里干任何活。路径攒在 windrop 里，
            # 由主循环（_poll_dropped）取走处理 —— 详见 windrop 的说明：
            # 在 OLE 回调里调 Tk 会让线程状态错乱，Python 3.13 直接终止进程。
            ok = windrop.enable_file_drop(hwnd)
            # 登记失败不算错误（还有按钮可用），但要留个痕迹，方便排查
            logger.event("drop registration",
                         result="ok" if ok else "failed, button only")
        except Exception as exc:
            logger.warn("drop registration error",
                        error=f"{type(exc).__name__}: {exc}")

    def _poll_dropped(self) -> None:
        """
        取走 OLE 回调攒下的拖放路径（在 Tk 主循环里跑）。

        窗口过程只负责"取路径 → 入队"，真正的添加动作在这里做。
        两者之间最多隔一个刷新周期（0.5 秒），用户感觉不到。
        """
        try:
            paths = windrop.take_pending_paths()
        except Exception as exc:
            self._report_ui_error(exc)
            return
        if paths:
            try:
                logger.event("drop received", count=len(paths))
            except Exception:
                pass
            self._on_drop_paths(paths)

    def _on_row_select(self, path: str) -> None:
        self._selected_path = path
        # 点一下就告诉用户这个路径上次处理到哪了（有 vsOutput 说明处理过，
        # 但处理过不等于做完了 —— 闪退、暂停都会留下半截）
        hint = self._hints.get(path)
        if hint:
            self._set_status(hint)

    def _show_row_menu(self, event) -> None:
        try:
            self.row_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.row_menu.grab_release()

    def _build_summary(self, parent) -> None:
        row = tk.Frame(parent, bg=BG_HEAD, height=24)
        row.pack(fill="x", pady=(4, 0))
        row.pack_propagate(False)

        # 合计行文字长（路径数 + 文件数 + 体积 + 复用数…），窗口放不下，
        # 所以用能自己滚动的 MarqueeLabel，而不是会被裁掉的 Label
        self.lbl_summary = MarqueeLabel(row, bg=BG_HEAD, fg=FG_DIM)
        self.lbl_summary.pack(side="left", fill="both", expand=True)

        # 右边单独一格写"有几个路径内还有子文件夹"，要和左边不同的颜色，
        # 所以不能塞进左边那行（一个 Label 只能有一种颜色）
        self.lbl_nested = tk.Label(
            row, text="", bg=BG_HEAD, fg=FG_SUBDIR,
            font=FONT_SMALL, anchor="e", padx=8)
        self.lbl_nested.pack(side="right")

    def _build_progress(self, parent) -> None:
        panel = tk.Frame(parent, bg=BG_PANEL)
        panel.pack(fill="x", pady=(4, 0))

        # 总进度条（自绘，处理中斜纹会流动）
        self.bar_total = StripedBar(panel, height=14, fill=ACCENT,
                                    stripe="#4aa8e0")
        self.bar_total.pack(fill="x", padx=8, pady=(6, 3))

        # 文字行：状态 / 已省 / 倒计时
        line1 = tk.Frame(panel, bg=BG_PANEL)
        line1.pack(fill="x", padx=8)
        self.lbl_progress = tk.Label(line1, text=i18n.t("status.ready"), bg=BG_PANEL, fg=FG,
                                     font=FONT, anchor="w")
        self.lbl_progress.pack(side="left")
        self.lbl_eta = tk.Label(line1, text="", bg=BG_PANEL, fg=FG_DIM,
                                font=FONT, anchor="e")
        self.lbl_eta.pack(side="right")

        # 当前文件行：细进度条 + 「压缩中：路径\文件名」
        # 只说在干什么、干到谁了 —— 数量和并发上面两行已经写得很清楚了，
        # 这儿再写一遍反而把文件名挤没。
        self._line2 = tk.Frame(panel, bg=BG_PANEL)
        self._line2.pack(fill="x", padx=8, pady=(4, 7))
        self.bar_file = StripedBar(self._line2, height=8, width=110,
                                   fill="#4ec9b0", stripe="#8fe8d6")
        self.bar_file.pack(side="left")
        self.lbl_current = tk.Label(self._line2, text="", bg=BG_PANEL,
                                    fg=FG_DIM, font=FONT_SMALL, anchor="w")
        self.lbl_current.pack(side="left", padx=(8, 0))

    def _build_statusbar(self) -> None:
        bar = tk.Frame(self.root, bg=BG, height=20)
        bar.pack(fill="x", padx=10, pady=(0, 6))
        bar.pack_propagate(False)

        # 左边：硬件占用（平时）／操作提示（刚点完按钮那几秒）
        self.hw = HardwareBar(bar)
        self.hw.pack(side="left", fill="x", expand=True)

        # 提示文字仍写在 lbl_status 里（不显示，纯粹留个地方存当前提示），
        # 显示交给上面的 Canvas —— 这么绕是为了让各处 _set_status 不用改。
        self.lbl_status = tk.Label(bar, text="", bg=BG, fg=FG_DIM,
                                   font=FONT_SMALL, anchor="w")
        self._status_at = 0.0

        # 右边：完成后自动关机 + 防休眠。
        # 顺序是**从右往左** pack（side="right" 的先进先进右边）。
        self.lbl_sleep = tk.Label(bar, text="", bg=BG, fg=FG_DIM,
                                  font=FONT_SMALL, anchor="e")
        self.lbl_sleep.pack(side="right")

        self._build_auto_shutdown_box(bar)

    def _build_auto_shutdown_box(self, bar) -> None:
        """
        底行的「完成后自动关机」勾选框。

        放在主界面而不是应用配置里：那个窗口**压缩中打不开**，
        而这一项随时能改才有意义（它只在"全部跑完"那一刻被读一次）。

        只用一次：触发后自动取消勾选；程序每次启动也复位成未勾选。
        理由（用户 2026-11-27 定的）：勾上就是"这次跑完要关机"，
        用户不想关的时候根本不会勾 —— 任何任务只提供一次有效触发。
        """
        self.auto_shutdown_box = tk.Frame(bar, bg=BG)
        self.auto_shutdown_box.pack(side="right", padx=(0, 18))

        self.auto_shutdown_tick = tk.Canvas(
            self.auto_shutdown_box, width=14, height=14, bg=BG,
            highlightthickness=0, bd=0, cursor="hand2")
        self.auto_shutdown_tick.pack(side="left")
        self.auto_shutdown_label = tk.Label(
            self.auto_shutdown_box, text=i18n.t("bottom.auto_shutdown"),
            bg=BG, fg=FG_DIM, font=FONT_SMALL, anchor="e", cursor="hand2")
        self.auto_shutdown_label.pack(side="left", padx=(5, 0))

        for widget in (self.auto_shutdown_box, self.auto_shutdown_tick,
                       self.auto_shutdown_label):
            widget.bind("<Button-1>", lambda _e: self._toggle_auto_shutdown())
        # 主窗口没有 tooltip 机制，悬停时用底行提示说明一下即可
        for widget in (self.auto_shutdown_box, self.auto_shutdown_tick,
                       self.auto_shutdown_label):
            widget.bind("<Enter>",
                        lambda _e: self._set_status(
                            i18n.t("bottom.auto_shutdown.hint")), add="+")
        self._draw_auto_shutdown_tick()

    # ==================================================================
    # 路径操作
    # ==================================================================

    def _on_add_folder(self) -> None:
        folder = filedialog.askdirectory(title=i18n.t("dialog.pick_folder"))
        if not folder:
            return
        self._add_paths([folder])

    def _on_drop_paths(self, paths: List[str]) -> None:
        """
        拖放回调。

        现在一定跑在 Tk 主循环里（窗口过程只负责取路径并入队），
        所以改界面是安全的。仍然包一层，免得添加流程的异常把主循环打挂。
        """
        try:
            self._add_paths(paths)
        except Exception as exc:
            self._report_ui_error(exc, "add dropped paths")

    def _add_paths(self, raw_paths: List[str]) -> None:
        """
        批量添加路径 —— 拖放和「添加路径」对话框两条路都汇到这里。

        只做确定性的事：是文件夹就加，不是就跳过，并在状态栏说清楚
        加了几个、重复几个、忽略几个（用户要的是可预测，不是帮我猜）。
        """
        app_dir = os.path.abspath(config.APP_DIR)
        added: List[engine.FolderJob] = []
        dup = 0
        bad = 0
        files = 0

        for raw in windrop.normalize_dirs(raw_paths):
            if not os.path.isdir(raw):
                if os.path.isfile(raw):
                    files += 1
                else:
                    bad += 1
                continue
            if os.path.abspath(raw) == app_dir:
                bad += 1
                continue
            if self.engine.has_folder(raw):
                dup += 1
                continue
            job = self.engine.add_folder(raw)
            if job:
                added.append(job)

        if not added:
            parts = []
            if dup:
                parts.append(i18n.t("add.dup", n=dup))
            if files:
                parts.append(i18n.t("add.files", n=files))
            if bad:
                parts.append(i18n.t("add.invalid", n=bad))
            messagebox.showinfo(
                i18n.t("add.none_title"),
                i18n.t("add.none_body", detail="　".join(parts)))
            return

        self._start_scan(added)

        nested = sum(1 for job in added if job.has_subdirs)
        text = i18n.t("add.done", n=len(added))
        if dup:
            text += i18n.t("add.done_dup", n=dup)
        if files or bad:
            text += i18n.t("add.done_ignored", n=files + bad)
        if nested:
            text += i18n.t("add.done_nested", n=nested)
        self._set_status(text)

        # 选中最后加进来的那个，方便接着右键/删除
        last = added[-1].path
        self._selected_path = last
        if self.table:
            self.table.select(last)

    def _on_remove_folder(self) -> None:
        """
        右键某个路径 →「删除这个路径」。

        入口从工具栏按钮挪到这里之后，目标就是"你右键点的那一行"
        （FolderTable 在弹菜单前会先把它选中），不用再先点行、再找按钮。
        采样缓存不动：加回来不用重新扫。
        """
        path = self.table.selected() if self.table else None
        if not path:
            messagebox.showinfo(i18n.t("tip.pick_path_title"), i18n.t("tip.remove_hint"))
            return

        # 正在压的路径先问一声：删掉只是从列表里移走，
        # 已经开跑的编码不会停，白白压完又找不着。
        job = next((j for j in self.engine.jobs if j.path == path), None)
        busy = bool(job) and any(t.status == engine.Status.ENCODING
                                 for t in job.tasks)
        if busy and not messagebox.askyesno(
                i18n.t("tip.path_busy"),
                i18n.t("tip.remove_busy_body", path=path)):
            return

        self.engine.remove_folder(path)
        self._selected_path = None
        self.table.select(None)
        # 传一份"刚取的"快照：_refresh_list 默认用上一次 tick 缓存的快照，
        # 那样删完要等到下个 0.5 秒的刷新才从列表消失（看着像没反应）。
        self._refresh_list(self.engine.snapshot())
        self._set_status(i18n.t("tip.removed", path=path))

    def _on_runtime(self) -> None:
        """
        打开应用配置窗口（编码器 / 并发 / 优先级）。

        运行中不让进：并发池是批次开始时建好的，跑到一半改数字不会生效；
        编码器跑到一半换，输出目录里会混出两种格式。
        （「完成后自动关机」不在这里，它在主窗口底部，随时可勾。）
        """
        if self.engine.is_busy():
            self._set_status(i18n.t("tip.busy_settings"))
            return
        try:
            from . import gui_runtime    # 延迟导入：它反过来要用本模块的颜色常量
            gui_runtime.open_settings(self.root, self.engine,
                                      on_applied=self._on_runtime_applied,
                                      on_restart=self._restart_app)
        except Exception as exc:
            logger.exception(exc, where="open settings")
            messagebox.showerror(i18n.t("toolbar.settings"),
                                 i18n.t("error.open_settings", error=exc))

    def _restart_app(self) -> None:
        """
        重启本程序（切换界面语言后由应用配置窗口触发）。

        顺序不能反：单实例守卫要留到进程真正消失的最后一刻。
          1. 存盘（路径列表、进度，新进程起来要读回来）
          2. 起新进程，用环境变量告诉它"我在等你先死"
          3. 新进程在 `single.acquire()` 里先等本 PID 退出，等不到才走握手
        先释放端口再起新进程，一旦退出流程出差错，旧窗口还在、端口已空，
        新进程就会再开一个窗口。
        """
        import subprocess

        if self._restarting:
            return
        self._restarting = True

        # 先把状态落盘，新进程起来会读回来（路径列表、进度都在）
        try:
            self.engine.state.save()
            self.engine.cache.save()
        except Exception:
            pass

        args = [sys.executable]
        if not getattr(sys, "frozen", False):
            args.append(os.path.join(config.APP_DIR, "VidSlim.py"))
        env = os.environ.copy()
        env[single.RESTART_ENV] = str(os.getpid())
        try:
            subprocess.Popen(args, cwd=config.APP_DIR, close_fds=True, env=env)
        except Exception as exc:
            # 起不来就别退：留一个窗口，总比一个都没有强
            self._restarting = False
            logger.warn("restart failed",
                        error=f"{type(exc).__name__}: {exc}")
            self._set_status(i18n.t("tip.restart_failed"))
            return

        self._shutdown()

    def _on_runtime_applied(self, need_rescan: bool, warning: str = "") -> None:
        if warning:
            self._set_status(warning)
        elif need_rescan:
            self._set_status(i18n.t("tip.settings_saved_rescan"))
        else:
            self._set_status(i18n.t("tip.settings_saved"))

    def _on_config(self) -> None:
        """
        打开压缩配置窗口（压缩规则）。

        运行中不让进：规则决定分辨率/帧率/画质，跑到一半换参数会让同一批
        里混出两种产物，报告也没法解释。扫描中也拦 —— 扫描途中换规则，
        前半截的结果已经按旧参数算好了。
        """
        if self.engine.is_busy():
            self._set_status(i18n.t("tip.busy_rules"))
            return
        try:
            from . import gui_rules      # 延迟导入：它反过来要用本模块的颜色常量
            gui_rules.open_config(self.root, self.engine,
                                  on_applied=self._on_rule_applied)
        except Exception as exc:
            logger.exception(exc, where="open profiles")
            messagebox.showerror(i18n.t("toolbar.rules"),
                                 i18n.t("error.open_rules", error=exc))

    def _on_rule_applied(self, name: str) -> None:
        self._set_status(i18n.t("tip.rule_applied", name=name))

    def _on_refresh(self) -> None:
        """强制重新采样选中路径（清掉它的缓存后重扫）。"""
        path = self.table.selected() if self.table else None
        if not path:
            messagebox.showinfo(i18n.t("tip.pick_path_title"), i18n.t("tip.refresh_hint"))
            return
        self.engine.cache.invalidate(path)
        self.engine.state.forget_folder(path)
        job = next((j for j in self.engine.jobs if j.path == path), None)
        if job:
            self._start_scan([job])

    def _on_retry_failed(self) -> None:
        """
        把失败的文件重新排队（右键「重试失败项」）。

        哪些会用得上：换过显卡驱动、关掉了占用文件的播放器、磁盘腾出
        空间之后。已经自动重试过仍失败的文件不会再自动跑第二遍 ——
        只能在这里手动放它一马。
        """
        path = self.table.selected() if self.table else None
        scope = [path] if path else None

        if self.engine.is_running:
            messagebox.showinfo(i18n.t("tip.busy_title"), i18n.t("tip.retry_wait"))
            return

        try:
            count = self.engine.retry_failed(scope)
        except Exception as exc:
            messagebox.showerror(i18n.t("dialog.retry_failed_title"), str(exc))
            return

        if not count:
            self._set_status(
                i18n.t("tip.no_failed") if not path else i18n.t("tip.no_failed_here"))
            return

        self._set_status(i18n.t("tip.retry_queued", n=count))
        self.engine.cleanup_temp_files()
        power.prevent_sleep()
        # 右键重试作用于那一行；没有选中行时退回当前勾选的路径
        batch = [path] if path else list(self.table.checked_paths())
        self.engine.start(batch)

    def _start_scan(self, jobs: List[engine.FolderJob]) -> None:
        """
        把路径丢进扫描队列（不阻塞界面，随时可追加）。

        扫描队列由 engine 统一调度，多个路径可以同时推进；
        界面不设"正在扫描"的挡板，也不弹提示。
        """
        self.engine.enqueue_scan(jobs)

    def _restore_folders(self) -> None:
        """恢复上次的路径列表（采样结果一起恢复，零等待）。"""
        saved = self.engine.load_saved_folders()
        added = []
        for path in saved:
            if os.path.isdir(path):
                job = self.engine.add_folder(path)
                if job:
                    added.append(job)
        if added:
            # 启动时静默校验指纹，并按需补采样
            self._start_scan(added)
            self._set_status(i18n.t("tip.restored", n=len(added)))

    # ==================================================================
    # 运行控制
    # ==================================================================

    def _on_start(self) -> None:
        # 延迟导入：gui_rules 反过来要用本模块的颜色常量
        from .gui_rules import modal_confirm

        checked = self.table.checked_paths() if self.table else set()
        if self.engine.is_running:
            if self.engine.is_paused:
                self.engine.resume()
                self._set_status(i18n.t("status.resumed"))
                return
            modal_confirm(self.root, i18n.t("tip.busy_title"),
                          i18n.t("tip.busy_body"))
            return

        if not checked:
            modal_confirm(self.root, i18n.t("tip.pick_path_title"),
                          i18n.t("tip.no_selection"))
            return

        snapshot = self.engine.snapshot()
        pending = [t for job in self.engine.jobs
                   if job.path in checked
                   for t in job.tasks
                   if t.status == Status.PENDING]
        if not pending:
            if not self.engine.jobs:
                modal_confirm(self.root, i18n.t("tip.no_paths_title"),
                              i18n.t("tip.no_paths_body"))
                return
            failed = [t for job in self.engine.jobs for t in job.tasks
                      if t.status == Status.FAILED]
            if failed:
                # 失败项不会自动重来（否则会一遍遍白跑），得用户点头
                modal_confirm(self.root, i18n.t("tip.failed_title"),
                              i18n.t("tip.failed_body", n=len(failed)))
                return
            modal_confirm(self.root, i18n.t("tip.nothing_title"),
                          i18n.t("tip.nothing_body"))
            return

        # 磁盘空间预检：按当前「跳过处理」估算，只算勾选的路径
        warnings = self.engine.check_disk_space(checked)
        if warnings:
            text = i18n.t("tip.low_space_head") + "\n\n" + "\n".join(warnings)
            text += i18n.t("tip.low_space_confirm")
            if not modal_confirm(
                    self.root, i18n.t("dialog.disk_space_title"), text,
                    ok_text=i18n.t("common.continue"),
                    cancel_text=i18n.t("common.cancel")):
                return

        self.engine.cleanup_temp_files()
        power.prevent_sleep()
        # 新批次开始：清掉上一批的峰谷值累积，报告只反映这一批
        self._hw_stats.start()
        self.engine.start(checked)
        self._set_status(i18n.t("tip.started"))

    def _on_pause_resume(self) -> None:
        # 倒计时期间这个按钮就是「取消关机」—— 批已经跑完，暂停没有意义，
        # 而用户此刻最想干的就是取消关机。
        # 不另加按钮：工具栏恒定 6 个是定死的（用户拍过板）。
        auto = getattr(self, "_auto_off", None)
        if auto is not None and auto.counting:
            auto.cancel("button")
            return
        if not self.engine.is_running:
            self._set_status(i18n.t("tip.nothing_running"))
            return
        if self.engine.is_paused:
            self.engine.resume()
            self._set_status(i18n.t("status.resumed"))
        else:
            self.engine.pause()
            self._set_status(i18n.t("tip.paused_note"))

    def _toggle_auto_shutdown(self) -> None:
        """
        点一下切换「完成后自动关机」。

        随时可用（压缩中也行）：这一项只在"全部跑完"那一刻被读一次，
        不碰任何正在跑的东西。倒计时进行中点它等于取消。
        """
        auto = getattr(self, "_auto_off", None)
        if auto is not None and auto.counting:
            auto.cancel("checkbox")
            return
        want = not bool(self.engine.run.auto_shutdown)
        self.engine.set_auto_shutdown(want)
        self._draw_auto_shutdown_tick()
        self._set_status(i18n.t("bottom.auto_shutdown.on" if want
                                else "bottom.auto_shutdown.off"))

    def _draw_auto_shutdown_tick(self) -> None:
        """勾选框重绘。开 = 方框加对勾，关 = 空框。"""
        tick = getattr(self, "auto_shutdown_tick", None)
        if tick is None:
            return
        on = False
        try:
            on = bool(self.engine.run.auto_shutdown)
        except Exception:
            on = False
        tick.delete("all")
        tick.create_rectangle(1, 1, 12, 12,
                              outline=ACCENT if on else FG_DIM, width=1)
        if on:
            tick.create_line(3, 6, 5, 9, 10, 3, fill=ACCENT, width=2)
        # 勾上时文字也提亮，一眼能看出它开着（这行字很小，颜色差要够）
        try:
            self.auto_shutdown_label.configure(fg=FG if on else FG_DIM)
        except Exception:
            pass

    def _set_status(self, text: str) -> None:
        """
        底部提示（操作反馈用，例如「已从列表去掉：…」）。

        它会**临时顶掉硬件占用条**，5 秒后自动让位 —— 硬件是长期信息，
        提示是瞬时的，你刚点完按钮那几秒本来也不在看 CPU。
        传空串表示立刻收回。
        """
        self.lbl_status.configure(text=text)
        self._status_at = time.monotonic() if text else 0.0

    # ==================================================================
    # 列表交互
    # ==================================================================

    # ==================================================================
    # 硬件占用（底行）
    # ==================================================================

    def _start_hw_sampler(self) -> None:
        """
        后台采样线程：跑任务时 5 秒一次，空闲**一次都不采**。

        磁盘 IO 问 procstat（只算本程序起的 ffmpeg），编解码负载读 logger
        的采样缓存 —— logger 本来就 3 秒跑一次 nvidia-smi，这里再起一次
        会让显卡查询翻倍，没必要。
        """

        def loop() -> None:
            last = 0.0
            while not self._quitting:
                try:
                    time.sleep(1.0)
                    if not self._hw_busy:
                        self._hw = None        # 空闲：界面直接画 "-"
                        last = 0.0
                        continue
                    now = time.monotonic()
                    if now - last < HW_SAMPLE_SECONDS:
                        continue
                    last = now
                    s = procstat.sample()
                    gpu = logger.res_snapshot().get("gpu") or {}
                    snap = self.engine.snapshot()
                    io_w = s.get("io_write")
                    speed = float(snap.get("avg_speed") or 0.0)
                    if not speed:
                        speed = float(snap.get("current_speed") or 0.0)
                    self._hw = {
                        "enc": _pct_text(gpu.get("enc")),
                        "dec": _pct_text(gpu.get("dec")),
                        "io": (f"{io_w:.1f} MB/s" if io_w is not None
                               and s.get("count") else None),
                        "speed": (f"{speed:.1f}x" if speed > 0 else None),
                    }
                    # 同一批数据另存一份**数值**给报告统计（上面那份是给界面
                    # 画字符用的，带单位、不可参与计算）。
                    #
                    # 取不到 / 无意义的点一律传 None，统计里跳过而不是当 0：
                    #  · 写入速率 0 = "这一轮没在写盘"（ffmpeg 攒在缓冲区），
                    #    不是"写得很慢"，记 0 会把平均速率拉到底；
                    #  · NVENC 0% = 这一轮显卡没在编码（换文件、收尾、GPU 采样
                    #    滞后），记 0 会让"压片时显卡吃多少"这个数严重偏低。
                    enc_raw = gpu.get("enc")
                    enc_val = (enc_raw if isinstance(enc_raw, (int, float))
                               and enc_raw > 0 else None)
                    io_val = (io_w if (io_w is not None and s.get("count")
                                       and io_w > 0) else None)
                    self._hw_stats.add(enc=enc_val, io=io_val,
                                       speed=(speed if speed > 0 else None))
                except Exception:
                    self._hw = None

        threading.Thread(target=loop, name="vidslim-hw", daemon=True).start()

    def _text_px(self, text: str) -> int:
        """量一小段文字占多宽（用和小字同一个字体）。"""
        if self._path_font is None:
            self._path_font = tkfont.Font(family=FONT_FAMILY,
                                          size=UI_FONT_SMALL_SIZE)
        return self._path_font.measure(text)

    def _fit_path(self, text: str, avail: int) -> str:
        """
        路径太长就从**中间**省略，留盘符和文件名。

        按像素算而不是按字符数：中文路径里一个汉字顶两个半字母，
        按字符数砍的话中日混合的路径会截得参差不齐。
        """
        if not text:
            return ""
        if self._path_font is None:
            self._path_font = tkfont.Font(family=FONT_FAMILY,
                                          size=UI_FONT_SMALL_SIZE)
        font = self._path_font
        if font.measure(text) <= avail:
            return text
        name = os.path.basename(text)
        head = text[:len(text) - len(name)]
        mark = "…"
        room = avail - font.measure(mark) - font.measure(name)
        if room <= 0:
            # 连文件名自己都放不下：砍文件名尾巴
            out = name
            while out and font.measure(out + mark) > avail:
                out = out[:-1]
            return out + mark
        while len(head) > 4 and font.measure(head) > room:
            head = head[:-1]
        out = head + mark + name
        if font.measure(out) <= avail:
            return out
        # 头缩到不能再缩还是放不下（文件名本身就比这一格宽），
        # 那就退化成"掐文件名尾巴" —— 总比溢出去盖住右边的内容强。
        out = name
        while out and font.measure(out + mark) > avail:
            out = out[:-1]
        return out + mark

    def _show_report(self) -> None:
        """
        弹窗显示这个路径的处理报告（内容按当前进度即时生成）。

        报告不落盘：它跟着列表项走 —— 列表里删掉这个路径，报告自然就没了。
        """
        path = self.table.selected() if self.table else None
        if not path:
            self._set_status(i18n.t("tip.pick_path_short"))
            return

        job = self._job_by_path.get(path)
        if job is None:
            return

        snapshot = self._last_snapshot or self.engine.snapshot()
        elapsed = snapshot.get("elapsed", 0.0)
        # 报告允许中途打开，但得让人看出这是不是最终结果：
        # 这条路径下"跑完"的判据与「压缩完成」提示一致。
        total = int(snapshot.get("total") or 0)
        finished = bool(total) and (
            int(snapshot.get("done") or 0)
            + int(snapshot.get("failed") or 0)) >= total

        # 硬件峰谷值只在整批跑完后才有意义（中途还在累积）
        hw_summary = None
        if finished:
            stats = getattr(self, "_hw_stats", None)
            if stats is not None:
                hw_summary = {k: stats.summary(k) for k in stats.KEYS}

        try:
            rows = report.build_rows(
                [job], elapsed, title=i18n.t("report.title_row", path=path),
                hw_summary=hw_summary, finished=finished)
            text = report.render_text(rows)
        except Exception as exc:
            messagebox.showerror(i18n.t("error.report_failed"), str(exc))
            return

        self._open_report_window(path, rows, text)

    def _open_report_window(self, path: str, rows: list, text: str) -> None:
        win = tk.Toplevel(self.root)
        win.title(i18n.t("report.window", name=os.path.basename(path) or path))
        win.configure(bg=BG)

        # 和主窗口一样大，并**对齐主窗口左上角**把它整个盖住：
        # 看完点关闭就回到软件界面；想对照着看，把报告窗口拖走即可两个并存。
        #
        # 注意：geometry 的 +x+y 定位的是**窗口外框**，而 winfo_rootx 给的是
        # **客户区**，两者差一个标题栏 + 边框的厚度（本机实测 8×31 像素）。
        # 这个厚度随系统主题/DPI 变化，所以先摆一次、量出偏差再修正，不硬编码。
        self.root.update_idletasks()
        x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
        win.geometry(f"{config.WINDOW_W}x{config.WINDOW_H}+{x}+{y}")
        win.update_idletasks()
        off_x = win.winfo_rootx() - x
        off_y = win.winfo_rooty() - y
        if off_x or off_y:
            win.geometry(f"+{x - off_x}+{y - off_y}")
        # 格子是按当前宽度摆的，拖窄了只会重新折行、不会错位；但报告是用来
        # "扫一眼"的，能调的东西越少越省心（用户也不需要缩放），索性锁死。
        win.resizable(False, False)

        head = tk.Frame(win, bg=BG_HEAD, height=32)
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(head, text=path, bg=BG_HEAD, fg=FG, font=FONT,
                 anchor="w", padx=10).pack(side="left", fill="both", expand=True)

        wrap = tk.Frame(win, bg=BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=(6, 10))

        # wrap="char" 是必须的：文件名和失败原因都可能超出整行，得往下折。
        # 横向滚动条去掉 —— 排不下时是换行，不存在横向溢出。
        text_widget = tk.Text(
            wrap, bg=BG_PANEL, fg=FG, font=(MONO_FAMILY, MONO_SIZE),
            relief="flat", bd=0, wrap="char", padx=10, pady=8,
            insertbackground=FG, selectbackground=SEL_BG,
            spacing1=1, spacing3=1,
        )
        ybar = SlimScrollbar(wrap, orient="vertical",
                             command=text_widget.yview, bg=BG)
        text_widget.configure(yscrollcommand=ybar.set)

        text_widget.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        wrap.grid_rowconfigure(0, weight=1)
        wrap.grid_columnconfigure(0, weight=1)

        # 列宽要按 Text 的真实宽度算，所以先让它把尺寸定下来再排版
        win.update_idletasks()
        self._fill_report(text_widget, rows)
        text_widget.configure(state="disabled")

        bottom = tk.Frame(win, bg=BG, height=38)
        bottom.pack(fill="x", padx=10, pady=(0, 10))
        self._make_button(bottom, i18n.t("common.close"), win.destroy, width=8).pack(side="right")

        win.transient(self.root)
        try:
            win.focus_set()
        except tk.TclError:
            pass

    # ---- 报告卡片 ----
    def _fill_report(self, widget: tk.Text, rows: list) -> None:
        """
        每个文件画成一张卡片：第一行文件名，第二行一排小格子。

        格子宽度**跟着内容走**（像一排标签，不是固定列宽）：摆得下就并排在
        一行，摆不下就把整个格子挪到下一行。所以格子的位置不是"按列算死"
        的，内容多少、字号变化都不会串位。

        失败且原因特别长的那种，第二行整行只留给原因（红字），不画别的格子
        —— 这种情况短格挤在原因前面只会把原因切成好几行，更难读。
        """
        font = tkfont.Font(family=MONO_FAMILY, size=MONO_SIZE)
        padx = int(widget.cget("padx"))
        avail = widget.winfo_width() - padx * 2
        if avail < 240:                     # 窗口还没映射出来，退回按主窗口估
            avail = config.WINDOW_W - 40 - padx * 2
        _define_report_tags(widget)

        pad = " "
        gap = font.measure(pad)             # 格子之间的缝
        indent = pad * 2                    # 格子挪到下一行时的缩进
        rule = "─" * max(1, int(avail // font.measure("0")))

        for row in rows:
            if isinstance(row, report.TextRow):
                widget.insert(
                    "end", row.text + "\n",
                    {"head": "head", "folder": "folder",
                     "rule": "rule", "bad": "bad"}.get(row.style, "plain"))
                continue
            if isinstance(row, report.RuleRow):
                widget.insert("end", rule + "\n", "rule_soft")
                continue

            widget.insert("end", row.name + "\n",
                          "name_bad" if row.flag == "bad" else "name")

            cells = [cell for cell in row.cells if cell[0]]
            why = row.cell(report.C_WHY)
            # 失败的原因**长到一行都放不下**时，这行只留原因（用户要的）——
            # 短格挤在它前面只会把原因切成好几行，更难读。
            # 只是"跟别的格子挤不下"的，照常摆格子、把整格挪到下一行就行。
            if (row.flag == "bad" and why
                    and font.measure(pad + why + pad) > avail):
                widget.insert("end", why + "\n", "why_long")
                continue

            used = 0
            for index, (text, kind, tone) in enumerate(cells):
                width = font.measure(pad + text + pad)
                if index:
                    if used + gap + width > avail:
                        widget.insert("end", "\n" + indent)
                        used = font.measure(indent)
                    else:
                        widget.insert("end", pad, "gap")
                        used += gap
                # 前后各一个空格 = 色块的内边距（底色把空格一起染上）
                widget.insert("end", pad + text + pad,
                              _report_cell_tag(row, kind, tone))
                used += width
            widget.insert("end", "\n")

    def _show_subdirs(self) -> None:
        """列出这个路径里**不会**被处理的子文件夹（解释橙色是什么意思）。"""
        path = self.table.selected() if self.table else None
        if not path:
            self._set_status(i18n.t("tip.pick_path_short"))
            return
        names = self._subdir_names.get(path) or []
        if not names:
            messagebox.showinfo(i18n.t("subdir.none"),
                                i18n.t("subdir.all_included", path=path))
            return
        shown = "\n".join(f"　· {n}" for n in names[:20])
        more = (i18n.t("subdir.more", n=len(names) - 20)
                if len(names) > 20 else "")
        messagebox.showinfo(
            i18n.t("subdir.title", n=len(names)),
            i18n.t("subdir.body", path=path, shown=shown, more=more))

    def _open_for(self, which: str) -> None:
        path = self.table.selected() if self.table else None
        if not path:
            self._set_status(i18n.t("tip.pick_path_short"))
            return
        job = self._job_by_path.get(path)
        target = path if which == "src" else (job.out_dir if job else
                                             os.path.join(path, config.OUTPUT_DIR_NAME))
        if not os.path.isdir(target):
            if which == "out":
                if not messagebox.askyesno(i18n.t("tip.no_output_title"),
                                           i18n.t("tip.no_output_body", path=target)):
                    return
                try:
                    os.makedirs(target, exist_ok=True)
                except OSError as exc:
                    messagebox.showerror(i18n.t("error.create_failed"), str(exc))
                    return
            else:
                messagebox.showwarning(i18n.t("error.folder_not_found"), target)
                return
        try:
            os.startfile(target)
        except (OSError, AttributeError) as exc:
            messagebox.showerror(i18n.t("error.open_failed"), str(exc))

    # ==================================================================
    # 定时刷新
    # ==================================================================

    def _tick(self) -> None:
        if self._quitting:
            return
        try:
            # 兜底把拖放装回去（比如弹窗期间被撤掉过）。OLE 方案不像旧的
            # 窗口过程那样会被"拖动窗口"逼着自卸，这条基本不会真干活，
            # 留着只是为了任何情况下都有一条回到"登记着"的路。
            windrop.ensure_attached()
            self._poll_dropped()      # 拖进来的路径（窗口过程只负责入队）
            self._drain_ui_queue()    # 托盘/唤醒排下来的动作（同理，不碰线程）
            snapshot = self.engine.snapshot()
            self._last_snapshot = snapshot
            self._refresh_list(snapshot)
            self._refresh_progress(snapshot)
            self._feed_logger(snapshot)
            # 跑完那一下可能会起倒计时；内部自己判重，每帧调无妨
            self._auto_off.maybe_schedule(snapshot)
        except Exception as exc:  # 界面刷新绝不能把主循环打挂
            self._report_ui_error(exc)
        self._tick_after = self.root.after(config.UI_REFRESH_MS, self._tick)

    def _report_ui_error(self, exc: BaseException,
                         where: str = "ui refresh") -> None:
        """
        界面出错的兜底记录。

        同一个错只记一次（每 500ms 刷一次会把日志淹掉），带 traceback。
        不能静默：界面出错时表现为"数字不动"，没有日志就只能靠猜。

        `where` 是给日志看的英文位置标签（日志一律英文，不要传界面文案）。
        """
        key = f"{type(exc).__name__}: {exc}"
        if key in self._ui_errors:
            return
        self._ui_errors.add(key)
        try:
            logger.exception(exc, where=where)
            logger.warn(f"{where} error (first only)", error=key)
        except Exception:
            pass

    def _feed_logger(self, snapshot: Dict) -> None:
        """
        把"当前在干什么"喂给日志模块。

        心跳和每秒资源脉搏都依赖它 —— 万一进程无声消失，日志里最后一行
        就停在崩溃前真正在处理的那个文件上，而不是停在半小时前的状态。

        ⚠️ **阶段值必须是英文、且与界面语言无关**：日志是维护素材，规则是
        一律英文；而且 `logger` 靠 stage 判断"是否空闲"（决定节流与崩溃
        结论），用界面文案会让判定随语言切换而失效。界面显示走 i18n，这里
        走固定标识。
        """
        try:
            stage = "idle"
            cur_file = ""
            done = snapshot.get("done", 0)
            total = snapshot.get("total", 0)
            if snapshot.get("running"):
                stage = "encoding"
                cur_file = snapshot.get("current_path") or snapshot.get("current_file") or ""
            else:
                scanning = [j for j in snapshot.get("jobs", [])
                            if j.get("status") == "scanning"]
                if scanning:
                    # scan_stage 是界面文案，日志只记到"扫描中"这一层；
                    # 进度改用扫描自己的计数，卡死检测才看得出"卡在最后一个"
                    stage = "scanning"
                    job = scanning[0]
                    cur_file = job.get("scan_current") or ""
                    done = job.get("scan_done", 0)
                    total = job.get("scan_total", 0)
            logger.set_context(stage=stage, file=cur_file,
                               done=done, total=total,
                               active=snapshot.get("active_count", 0))
        except Exception:
            pass

    def _open_log_dir(self) -> None:
        """打开日志目录（闪退排查入口）。"""
        try:
            path = logger.log_dir()
            os.makedirs(path, exist_ok=True)
            os.startfile(path)  # noqa: S606  用资源管理器打开，仅 Windows
        except Exception as exc:
            messagebox.showerror(i18n.t("error.cannot_open"), str(exc))

    def _watch_shutdown(self) -> None:
        """
        挂上"系统要关机/注销了"的通知。

        Tk 把 Windows 的 **WM_QUERYENDSESSION**（"系统问你能不能关机"）
        转成了 WM_SAVE_YOURSELF 协议 —— 实测窗口**隐藏（托盘常驻）时也收得到**。
        这是系统明确告知，不是猜的。收到只是"被询问"，logger 那边会去等
        SM_SHUTTINGDOWN 真正置位才落笔（用户可能取消关机）。

        **不碰 clean 标记**：取消了关机程序还得接着跑，这时候要是已经标成
        正常退出，后面真崩就完全没线索了。
        """
        try:
            self.root.protocol("WM_SAVE_YOURSELF", self._on_shutdown)
        except Exception:
            pass

    def _on_shutdown(self) -> None:
        """
        系统问"能不能关机"了。动作要轻 —— 只起一个监听线程，别在这儿
        做重活（关机时磁盘本来就忙）。
        """
        try:
            logger.notice_shutdown()
        except Exception:
            pass

    def _show_auto_shutdown_report(self) -> None:
        """
        上次是自动关机收尾：告诉用户关机前跑了多久。

        延后 400ms 弹：主窗口要先画出来，否则会先看到空屏再看到框。
        只出现一次 —— `take_pending_report()` 取的时候就把标记删了。
        """
        try:
            data = autoshutdown.take_pending_report()
        except Exception:
            return
        if not data:
            return
        elapsed = float(data.get("elapsed") or 0.0)
        messagebox.showinfo(
            i18n.t("autoshutdown.report_title"),
            i18n.t("autoshutdown.report_body",
                   time=report.hms(elapsed) if elapsed >= 1 else "0:00",
                   n=int(data.get("count") or 0)))

    def _log_last_crash(self, crash_path: str) -> None:
        """
        上次是闪退：**只记一行日志，不弹窗、不占状态栏**。

        启动时的提示没有作用 —— 崩溃那一刻进程已经没了，做不到即时提示；
        托盘常驻下关机还会被误判成闪退。档案照旧归档，
        排查直接看 logs\\crash_NN.log。
        """
        try:
            logger.warn("last run terminated abnormally",
                        file=os.path.basename(crash_path))
        except Exception:
            pass

    def _anim_tick(self) -> None:
        """
        动画帧（比状态刷新快得多，只管"动起来"）：
          - 有路径在扫描 → 列表里的转圈转一帧
          - 正在处理     → 两根进度条的斜纹往前推一帧

        刻意与 _tick 分开：状态刷新 500ms 一次太慢，动画会一顿一顿的。
        """
        if self._quitting:
            return
        try:
            snapshot = self._last_snapshot or {}
            if any(j.get("status") == "scanning"
                   for j in snapshot.get("jobs", [])):
                self.table.tick_spin()
            if snapshot.get("running") and not snapshot.get("paused"):
                self.bar_total.tick()
                self.bar_file.tick()
        except Exception as exc:
            self._report_ui_error(exc)
        self._anim_after = self.root.after(config.UI_ANIM_MS, self._anim_tick)

    def _build_file_items(self, job) -> List[Dict]:
        """
        把一条路径下的文件整理成子行要显示的三样：名称 / 体积 / 状态。

        状态用颜色区分（和路径行同一套语义）：绿=已完成、灰=跳过、
        红=失败、橙=取消、白=未处理。
        """
        items = []
        for task in job.tasks:
            status = task.status
            if status == Status.DONE:
                state, color = i18n.t("file.state.done"), FG_GOOD
                name_color = FG_DIM
            elif status == Status.SKIPPED:
                state, color = i18n.t("file.state.skipped"), FG_DIM
                name_color = FG_DIM
            elif status == Status.FAILED:
                state, color = i18n.t("file.state.failed"), FG_ERR
                name_color = FG_ERR
            elif status == Status.CANCELLED:
                state, color = i18n.t("file.state.cancelled"), FG_WARN
                name_color = FG_DIM
            else:
                state, color = i18n.t("file.state.pending"), FG_PENDING
                name_color = FG_PENDING
            items.append({
                "name": task.filename,
                "size": report.human_size(task.src_size) if task.src_size else "—",
                "state": state,
                "state_color": color,
                "name_color": name_color,
            })
        return items

    def _refresh_list(self, snapshot: Optional[Dict] = None) -> None:
        snapshot = snapshot or self._last_snapshot
        jobs = snapshot.get("jobs", [])

        self._job_by_path = {job.path: job for job in self.engine.jobs}

        rows: List[Dict] = []
        subdirs: Dict[str, List[str]] = {}
        hints: Dict[str, str] = {}
        for job in jobs:
            path = job["path"]
            status = job["status"]
            total = job["files"]
            processed = job["processed"]

            # 这一层里还有子文件夹 → 路径标橙提醒：
            # 本工具不进子目录，用户可能以为加一个路径就把整棵树都处理了
            has_subdirs = bool(job.get("has_subdirs"))
            if has_subdirs:
                subdirs[path] = list(job.get("subdir_names") or [])
            if job.get("resume_hint"):
                hints[path] = job["resume_hint"]

            # 完成状况：扫描中显示进度（带转圈），完成后打勾变绿
            spinning = False
            if status == "scanning":
                spinning = True
                # 总数还是 0 说明刚开始（探测还没跑完一圈），先不显示比例
                if job["scan_total"]:
                    progress_text = f"{job['scan_done']}/{job['scan_total']}"
                else:
                    progress_text = "…"
                progress_color = FG_WARN
            elif status == "error":
                progress_text = i18n.t("state.error")
                progress_color = FG_ERR
            elif total == 0:
                progress_text = "—"
                progress_color = FG_DIM
            elif processed >= total:
                progress_text = f"✓ {total}/{total}"
                progress_color = FG_GOOD
            else:
                progress_text = f"{processed}/{total}"
                progress_color = FG

            # 路径文字的颜色 = 这个路径的状态，优先级：
            #   出错 > 正在处理 > 有子文件夹 > 已处理 > 未处理
            # "在跑"看 active 计数，不看 job.status（那里没有 running）
            finished = total > 0 and processed >= total
            if status == "error":
                path_color = FG_ERR
            elif spinning or int(job.get("active") or 0) > 0:
                path_color = FG_RUNNING
            elif has_subdirs:
                path_color = FG_SUBDIR
            elif finished:
                path_color = FG_DONE
            else:
                path_color = FG_PENDING

            # 文件子行（展开时才画）。
            # **收起时也记一下文件数量**：表格靠它决定画不画展开三角 ——
            # 不记的话收起状态下全都没有三角，用户根本不知道能点开。
            # 明细只在展开时构造（一条路径可能几百个文件，每 500ms 全量
            # 构造一遍纯属浪费）。
            job_obj = self._job_by_path.get(path)
            file_count = len(job_obj.tasks) if job_obj is not None else 0
            file_items = []
            if path in self.table._expanded and job_obj is not None:
                file_items = self._build_file_items(job_obj)

            rows.append({
                "warn": has_subdirs,
                "path": path,
                "encode": str(job["encode"]) if total else "—",
                "skip": str(job["skip"]) if total else "—",
                "duration": report.hms(job["duration"]),
                "size": report.human_size(job["size"]) if job["size"] else "—",
                "progress": progress_text,
                "progress_color": progress_color,
                "path_color": path_color,
                "spinning": spinning,
                "files": file_items,
                "file_count": file_count,
            })

        self._subdir_names = subdirs
        self._hints = hints
        self.table.set_rows(rows)

        # 扫描中把阶段 + 当前文件写在状态栏，让用户知道在忙什么
        # （文件多时如果只有一个转圈，看着就像卡死）
        scanning = [j for j in jobs if j["status"] == "scanning"]
        if scanning:
            job = scanning[0]
            stage = job.get("scan_stage") or i18n.t("status.scan")
            if not stage.endswith(i18n.t("status.suffix_ing")):
                stage += i18n.t("status.suffix_ing")
            done = job.get("scan_done", 0)
            total = job.get("scan_total", 0)
            count = f"…{done}/{total}" if total else "…"
            # 优先显示当前文件名（含路径），没有就退回目录
            where = job.get("scan_current") or job["path"]
            extra = (i18n.t("status.more_paths", n=len(scanning) - 1)
                     if len(scanning) > 1 else "")
            self._set_status(f"{stage}{count}　{_ellipsis(where, 68)}{extra}")

        # 选中的路径被删掉了就清空选择
        if self._selected_path and self._selected_path not in {r["path"] for r in rows}:
            self._selected_path = None
            self.table.select(None)

        totals = snapshot.get("totals", {})
        if jobs:
            reused = sum(int(j.get("reused") or 0) for j in jobs)
            text = i18n.t(
                "summary.line",
                paths=len(jobs),
                files=totals.get("files", 0),
                encode=totals.get("encode", 0),
                skip=totals.get("skip", 0),
                duration=report.hms(totals.get("duration", 0)),
                size=report.human_size(totals.get("size", 0)),
                estimated=report.human_size(totals.get("estimated", 0)))
            if reused:
                text += "　" + i18n.t("summary.reused", n=reused)
            self.lbl_summary.set_text(text, fg=FG)
        else:
            self.lbl_summary.set_text(i18n.t("summary.empty"), fg=FG_DIM)

        nested = sum(1 for r in rows if r.get("warn"))
        self.lbl_nested.configure(
            text=i18n.t("summary.nested", n=nested) if nested else "")

    def _sync_start_button(self, running: Optional[bool] = None,
                           paused: Optional[bool] = None) -> None:
        """按「有没有勾选」「是不是在跑」决定开始按钮能不能点。"""
        if running is None or paused is None:
            snap = self.engine.snapshot()
            running = snap["running"]
            paused = snap["paused"]
        checked = self.table.checked_paths() if self.table else set()
        disabled = (not checked) or (running and not paused)
        self.btn_start.configure(state="disabled" if disabled else "normal")

    def _refresh_progress(self, snapshot: Dict) -> None:
        running = snapshot["running"]
        paused = snapshot["paused"]
        total = snapshot["total"]
        done = snapshot["done"]
        failed = snapshot["failed"]
        progress = snapshot["progress"]

        running_for_bar = running and not paused
        self.bar_total.set(progress, animate=running_for_bar)
        self.bar_file.set(snapshot["current_progress"], animate=running_for_bar)

        cancelled = snapshot["cancelled"]
        if cancelled:
            state = i18n.t("status.stopping_short")
        elif paused:
            state = i18n.t("status.paused")
        elif running:
            state = i18n.t("state.processing")
        elif total and done + failed >= total:
            state = i18n.t("status.finished")
        else:
            state = i18n.t("status.ready")

        parts = [f"{state}"]
        if total:
            parts.append(f"{done + failed}/{total}（{progress * 100:.0f}%）")
        if snapshot["saved"]:
            parts.append(i18n.t("status.saved", size=report.human_size(snapshot["saved"])))
        if failed:
            parts.append(i18n.t("status.failed_count", n=failed))
        self.lbl_progress.configure(
            text="　".join(parts),
            fg=FG_ERR if failed else FG)

        # 「压缩完成」只在**刚跑完那一次**提示一下（5 秒后自动让位给硬件）。
        # 不能每帧都写：那样提示永远不过期，硬件条就再也露不出来了。
        if (self._was_running and not running and not snapshot["cancelled"]
                and total and done + failed >= total):
            self._set_status(i18n.t("status.all_done"))
        self._was_running = running

        # 计时只保留**正向的已用时间**。
        # 「剩余约 xx」不显示了：它是按已完成速度滚出来的估算，文件大小差一截
        # 就跳一大截，和下面那个「预计耗时」两个数还互相打架。要预判看预计耗时。
        elapsed = snapshot.get("elapsed", 0.0)
        used = report.hms(elapsed) if elapsed >= 1 else "0:00"

        if state == i18n.t("status.finished") and elapsed >= 1:
            self.lbl_eta.configure(text=i18n.t("status.total_time", time=used))
        elif running or paused:
            self.lbl_eta.configure(text=i18n.t("status.elapsed", time=used))
        else:
            est = snapshot["totals"].get("estimated_seconds", 0)
            # 列表空的时候别报"预计耗时" —— 那数字来自上一次的路径，
            # 界面却什么都没在等（同理见上面「已省」）
            if est > 0 and snapshot.get("jobs"):
                self.lbl_eta.configure(
                    text=i18n.t("status.eta",
                                time=report.human_duration(est, short=True)))
            else:
                self.lbl_eta.configure(text="")

        # ---- 当前在干什么（小进度条右边）----
        # 只写「阶段 + 路径\文件名」：数量和并发上面两行都有，这里再写一遍
        # 只会把文件名挤没。路径太长就从中间省略（留盘符和文件名）。
        busy = running or any(j.get("scan_stage") for j in snapshot["jobs"])
        self._hw_busy = busy
        if cancelled:
            head, path, color = i18n.t("status.stopping"), "", FG_DIM
        elif paused:
            head, path, color = i18n.t("status.paused"), "", FG_DIM
        elif running:
            head = i18n.t("status.encoding")
            path = snapshot.get("current_path") or ""
            color = FG
        else:
            scanning = next((j for j in snapshot["jobs"]
                             if j.get("scan_stage")), None)
            if scanning is None:
                head, path, color = "", "", FG_DIM
            elif scanning["scan_stage"] == i18n.t("scan.no_video"):
                head, path, color = i18n.t("status.no_video_here"), "", FG_DIM
            else:
                head = i18n.t("status.sampling")
                path = scanning.get("scan_current") or ""
                color = FG

        if head:
            avail = self._line2.winfo_width() - 110 - 8 - 8
            if avail < 120:                  # 窗口还没定尺寸，按默认值来
                avail = 620
            if path:
                # 预算要先**扣掉「压缩中：」这几个字**。不扣的话拼出来的整行
                # 会比可用宽度长出一截，Tk 不会缩窗口、直接把尾巴裁掉 ——
                # 而尾巴正好是文件名，最不能丢的那部分。
                prefix = head + i18n.t("common.colon")
                room = avail - self._text_px(prefix)
                shown = prefix + self._fit_path(path, max(60, room))
            else:
                shown = head
            self.lbl_current.configure(text=shown, fg=color)
        else:
            self.lbl_current.configure(text="", fg=FG_DIM)

        # 底行：硬件占用 / 操作提示（提示临时顶掉 5 秒）
        hint = self.lbl_status["text"]
        if hint and time.monotonic() - self._status_at < HINT_SECONDS:
            self.hw.show_hint(hint)
        else:
            if hint:                         # 过期了就收回，别一直占着
                self.lbl_status.configure(text="")
            self.hw.show_hint("")
            self.hw.set_values(self._hw if busy else None)

        # 运行中锁定勾选，批次结束后解锁
        if self.table:
            self.table.set_check_locked(running)

        # 暂停/继续按钮文案。倒计时期间它变成「取消关机」——
        # 批已经跑完，暂停没意义；用户此刻唯一的诉求就是取消关机。
        auto = getattr(self, "_auto_off", None)
        if auto is not None and auto.counting:
            self.btn_pause.configure(text=i18n.t("toolbar.cancel_shutdown"))
        else:
            self.btn_pause.configure(text=i18n.t("toolbar.resume") if paused
                                     else i18n.t("toolbar.pause"))
        self._sync_start_button(running=running, paused=paused)

        # 防休眠：两句话都是「圆点 + 5 个字」，宽度一样，切换不会左右抖
        if power.is_active():
            self.lbl_sleep.configure(text=i18n.t("bottom.sleep_off"), fg=FG_GOOD)
        else:
            self.lbl_sleep.configure(text=i18n.t("bottom.idle"), fg=FG_DIM)

    # ==================================================================
    # 托盘与退出
    # ==================================================================

    def _make_icon_image(self, size: int = 64):
        """用代码画一个图标（不依赖外部图片文件，打包更省事）。"""
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            return None

        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([1, 1, size - 2, size - 2], radius=13,
                               fill="#0e639c")
        # 一个向下的箭头（压缩）
        cx = size // 2
        draw.rectangle([cx - 5, 13, cx + 5, 30], fill="#ffffff")
        draw.polygon([(cx - 14, 28), (cx + 14, 28), (cx, 46)], fill="#ffffff")
        draw.rectangle([13, 50, size - 13, 55], fill="#ffffff")
        return img

    def _setup_tray(self) -> None:
        """常驻系统托盘。点 × 只是隐藏，退出只能走托盘右键。"""
        try:
            import pystray
        except ImportError:
            return

        image = self._make_icon_image()
        if image is None:
            return

        menu = pystray.Menu(
            pystray.MenuItem(i18n.t("tray.show"), self._tray_show, default=True),
            pystray.MenuItem(i18n.t("toolbar.start"), self._tray_start),
            pystray.MenuItem(i18n.t("tray.pause"), self._tray_pause),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(i18n.t("tray.quit"), self._tray_quit),
        )

        self._tray = pystray.Icon("VidSlim", image, config.APP_TITLE, menu)
        threading.Thread(target=self._tray.run, daemon=True,
                         name="vidslim-tray").start()

    def _ui(self, func, *args) -> None:
        """
        把操作排回主线程（托盘回调、被第二个实例唤醒都在别的线程里）。

        这里**不能直接 root.after**：托盘的菜单回调是 pystray 的窗口过程在
        调的，和拖放那条路是同一种上下文——系统的消息派发栈，那一刻 Tk 常常
        正把 GIL 释放着（线程状态为 NULL）。在里面跑任何 Tk 调用都会让线程
        状态错乱，Python 3.13 直接 fatal error 终止进程（异常码 c0000409）。
        拖放已经按这个结论改过（见 windrop），托盘这里是最后一处漏网的。

        所以动作先攒进队列，由主循环 _drain_ui_queue() 取走执行。
        """
        with self._ui_lock:
            self._ui_queue.append((func, args))

    def _drain_ui_queue(self) -> None:
        """执行别的线程排下来的界面动作（在主线程里跑，安全）。"""
        with self._ui_lock:
            items = list(self._ui_queue)
            self._ui_queue.clear()
        for func, args in items:
            try:
                func(*args)
            except Exception as exc:
                try:
                    logger.exception(exc, where="deferred (tray/wake)")
                except Exception:
                    pass

    def _tray_show(self, *_args) -> None:
        self._ui(self._show_window)

    def _tray_start(self, *_args) -> None:
        self._ui(self._on_start)

    def _tray_pause(self, *_args) -> None:
        self._ui(self._on_pause_resume)

    def _tray_quit(self, *_args) -> None:
        self._ui(self._confirm_quit)

    def _show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except tk.TclError:
            pass

    def bring_to_front(self) -> None:
        """
        被另一个实例唤醒时调用（它在后台线程里，所以先调度回主线程）。

        这样用户重复双击 exe 的效果就变成"把已有窗口叫出来"，
        而不是开第二个进程。
        """
        self._ui(self._show_window)

    def _on_close_button(self) -> None:
        """点右上角 × 只是隐藏到托盘，任务继续跑。"""
        self._remember_window_pos()
        self.root.withdraw()
        if self._tray is not None:
            try:
                self._tray.notify(i18n.t("tray.still_running_title"), i18n.t("tray.still_running_body"))
            except Exception:
                pass

    def _confirm_quit(self) -> None:
        """用户主动退出：忙的时候先问一句，然后走统一退出流程。"""
        snapshot = self.engine.snapshot()

        if self.engine.is_running:
            total = snapshot["total"]
            done = snapshot["done"]
            remaining = max(0, total - done - snapshot["failed"])
            answer = messagebox.askyesno(
                i18n.t("quit.busy_title"),
                i18n.t("quit.busy_body", done=done, left=remaining),
                icon="warning",
            )
            if not answer:
                return

        self._shutdown()

    def _cancel_timers(self) -> None:
        """
        取消两个定时器（幂等，可重复调）。

        正常退出时 `_shutdown()` 会调它；窗口被别的路径销毁时由
        `_on_root_destroy` 兜底。`after_cancel` 对已执行/已取消的 id
        不报错，所以两边都调也无妨。
        """
        for name in ("_tick_after", "_anim_after"):
            token = getattr(self, name, None)
            if token:
                try:
                    self.root.after_cancel(token)
                except (tk.TclError, ValueError):
                    pass
                setattr(self, name, None)

    def _on_root_destroy(self, event=None) -> None:
        """根窗口销毁的兜底（见 _cancel_timers）。"""
        if event is not None and event.widget is not self.root:
            return
        self._cancel_timers()

    def _shutdown(self) -> None:
        """
        真正的退出流程（不问任何话）。

        用户退出和"重启"共用这一条路 —— 重启时用户已经在提示框里点过
        "立即重启"了，再问一次"还有任务没跑完"没有意义（而且那会给出
        "取消"的选项：一取消就变成端口已空、进程还活着，正是两个实例的来源）。
        """
        if self._quitting:
            return
        self._quitting = True
        self._set_status(i18n.t("status.exiting_dots"))

        # 0. 让扫描线程收工（正在跑的那个 job 会跑完，队列里剩下的不再取）
        self.engine.stop_scanning()

        # 1. 停止派发新任务 + 2. 终止正在编码的 ffmpeg
        # 暂停时本来就没在跑，别去 cancel —— 恢复后应当从断点继续
        if self.engine.is_running and not self.engine.is_paused:
            self.engine.cancel()
            self.engine.wait(timeout=20)

        # 3. 清掉不完整的输出文件
        removed = self.engine.cleanup_temp_files()
        if removed:
            self._set_status(i18n.t("tip.temp_cleaned", n=removed))

        # 4. 保存进度
        self._remember_window_pos()
        self.engine.state.save()
        self.engine.cache.save()

        # 5. 恢复系统电源状态
        power.allow_sleep()

        # 6. 撤掉拖放登记：窗口马上就没了，系统没必要再为每个子控件留着
        #    一个指向我们的登记（OLE 要求在窗口销毁前撤掉）
        try:
            windrop.revoke_drop(clear=True)
        except Exception:
            pass

        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass

        # 6.5 取消两个定时器：窗口销毁后它们仍会被 Tk 从队列里取出，
        #     报 invalid command name（_tick / _anim_tick 的 Python 对象已没了）。
        #     这是"退出时总有一条假异常"的来源。
        self._cancel_timers()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

        # 7. 单实例占位放到最后才释放：进程真正要没了才让位。
        #    "先让位、再退出"会给重启留出双实例的空档。
        if self._single_guard is not None:
            self._single_guard.close()
            self._single_guard = None

    # ==================================================================

    def run(self) -> None:
        self.root.mainloop()


def _pct_text(v) -> Optional[str]:
    """
    百分比文字。不到 10% 时留一位小数 —— AV1 是**显卡**在编码，
    ffmpeg 自己几乎不烧 CPU（实测 0.3% 上下），取整会全变成 "0%"，
    看着像程序没在干活。
    """
    if v is None:
        return None
    if v < 9.95:
        return f"{v:.1f}%"
    return f"{v:.0f}%"


def _human_mem(mb: float) -> str:
    """内存：不到 1G 用 M，否则用 G —— 位数少、好读。"""
    if mb >= 1024:
        return f"{mb / 1024:.1f}G"
    return f"{mb:.0f}M"


def _ellipsis(text: str, limit: int) -> str:
    """超长路径从中间省略（保留盘符和末尾文件夹名，更好认）。"""
    if len(text) <= limit:
        return text
    keep_head = max(8, limit // 3)
    keep_tail = limit - keep_head - 3
    return f"{text[:keep_head]}...{text[-keep_tail:]}"


def main() -> int:
    # 单实例：已经有一个窗口在跑的话，把那个窗口叫到前面，本进程直接退出。
    # 否则两个实例会抢同一份 state.json 和同一个输出目录。
    guard = single.SingleInstance()
    if not guard.acquire():
        return 0

    # 日志必须等单实例确认后再启动：否则第二个实例会把 session.log 冲掉，
    # 真正的闪退现场反而没了。
    crash_log = logger.init("gui")

    try:
        app = VidSlimApp()
    except Exception as exc:
        # 日志一律英文（维护素材）；弹窗仍用界面语言
        logger.exception(exc, where="ui init")
        guard.close()
        logger.shutdown("startup failed")
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(i18n.t("error.startup"), str(exc))
            root.destroy()
        except Exception:
            print(i18n.t("error.startup_detail", error=exc))
        return 1

    app._single_guard = guard
    guard.set_handler(app.bring_to_front)
    logger.install_tk_handler(app.root)
    if crash_log:
        app._log_last_crash(crash_log)

    try:
        app.run()
    finally:
        guard.close()
        logger.shutdown("ui closed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

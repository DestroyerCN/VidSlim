# -*- coding: utf-8 -*-
"""
通用小控件。

目前只有一个：`FlatButton`。

**为什么不用 `tk.Button`**

深色扁平按钮高 28~33px 时，文字在视觉上会**往下偏约 3px**。
根因是字体度量：YaHei UI 11pt 的 ascent=16 / descent=4，而中文字形几乎
不占 descent（只有括号、逗号这类会往下伸一点）。Tk 按"整行高度居中"排版，
字形就整体落到中线以下。

调 `pady` 是没用的 —— 那只改变按钮总高度，文字在行内的相对位置不变。
所以这里用 Canvas 自己画文字，坐标可以精确往上补 2px（实测 3px 偏差补 2px
后剩 1px，肉眼正好居中）。

接口尽量贴着 `tk.Button`：`btn["text"]` 读写、`configure(text=...)`、
`command`、`state="disabled"`。
"""

import tkinter as tk
from tkinter import font as tkfont
from typing import Callable, List, Optional


# --------------------------------------------------------------------------
# 文本断行（中文按字断、英文按词断、遵守避头尾）
# --------------------------------------------------------------------------

# 不能放在行首的字符（避头点）：标点、右括号、百分号……
# 只有这样才不会出现"上一行明明还有空间，下一行以「。」开头"这种排版
_NO_LINE_START = "，。、；：？！）〕】》」』”’…％%·,.;:?!)]}>"
# 不能放在行尾的字符（避尾点）：左括号、左引号
_NO_LINE_END = "（〔【《「『“‘([{<"
# 可以跟前后黏在一起、不拆开的字符（让 15% / 1080p / x265 这类不被切开）
_GLUE = "%％℃°×"


def _is_word_char(ch: str) -> bool:
    """英文单词、数字、版本号里的字符：整体不拆。"""
    return ch.isascii() and (ch.isalnum() or ch in "._-+/'&#@")


def _tokens(text: str) -> List[str]:
    """
    切成"不可再拆"的小块。

    英文单词/数字/版本号整体一块（否则会从词中间断开），中文逐字一块
    （中文本来就可以任意换行），空格单独成块（行首的空格要吃掉）。
    """
    out: List[str] = []
    buf = ""
    for ch in text:
        if ch == " ":
            if buf:
                out.append(buf)
                buf = ""
            out.append(" ")
        elif _is_word_char(ch) or ch in _GLUE:
            buf += ch
        else:
            if buf:
                out.append(buf)
                buf = ""
            out.append(ch)
    if buf:
        out.append(buf)
    return out


def wrap_text(text: str, font, width: int) -> str:
    """
    按**像素宽度**手工断行，返回带 `\\n` 的文本。

    为什么不用 Tk 的 `wraplength`：Tk 只认空格断行。中文没有空格，它就
    在"碰巧有空格的地方"断（"…占用 CPU 与 / GPU，因此…"），于是每行长短
    差一大截，还会把句号单独留在最后一行。这里按像素宽度逐字填满，行宽才齐。

    规则：
      · 中文逐字可断，英文单词/数字整体不拆（超长才按字符硬断）
      · 避头尾：标点不放行首（实在放不下就允许那一行轻微超宽），
        左括号不放行尾
      · 显式 `\\n` 保留（硬换行）

    `font` 可以是 `tkfont.Font`，也可以是给 `tkfont.Font()` 的字体描述。
    """
    measurer = font if hasattr(font, "measure") else tkfont.Font(font=font)
    measure = measurer.measure

    out: List[str] = []
    for para in str(text).split("\n"):
        if not para.strip():
            out.append("")                       # 硬换行里的空行照留
            continue
        out.extend(_wrap_para(para, measure, width))
    return "\n".join(out)


def _wrap_para(para: str, measure, width: int) -> List[str]:
    lines: List[str] = []
    cur = ""
    for tok in _tokens(para):
        if tok == " ":
            if cur:
                cur += tok
            continue

        if not cur or measure(cur + tok) <= width:
            cur += tok
            continue

        # 需要在这里换行 —— 先把两个"禁则"处理好
        if tok in _NO_LINE_START and len(cur) > 1 and cur[-1] not in _NO_LINE_START:
            # 标点不顶行首：把上一行最后一个字一起挪下来
            last = cur[-1]
            lines.append(cur[:-1].rstrip())
            cur = last + tok
            continue
        if cur.rstrip() and cur.rstrip()[-1] in _NO_LINE_END:
            # 左括号不留行尾：把它带到下一行开头
            lines.append(cur.rstrip()[:-1].rstrip())
            cur = cur.rstrip()[-1] + tok
            continue
        if tok in _NO_LINE_START:
            # 前面挤不出一个字了，宁可这一行超一点，也不让标点顶行首
            cur += tok
            continue

        if measure(tok) > width:
            # 单个"词"比整行还宽（多半是路径）：按字符硬断
            lines.append(cur.rstrip())
            cur = ""
            for ch in tok:
                if cur and measure(cur + ch) > width:
                    lines.append(cur.rstrip())
                    cur = ""
                cur += ch
            continue

        lines.append(cur.rstrip())
        cur = tok
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [""]



class FlatButton(tk.Canvas):
    """文字真正垂直居中的扁平按钮（Canvas 实现）。"""

    TEXT_LIFT = 1          # 文字上移的像素数（补偿字体 descent 造成的偏下）

    def __init__(self, parent, text: str = "",
                 command: Optional[Callable[[], None]] = None,
                 font=None, bg: str = "#2d2d30", fg: str = "#d4d4d4",
                 hover_bg: Optional[str] = None,
                 hover_fg: Optional[str] = None,
                 padx: int = 12, pady: int = 4,
                 width: Optional[int] = None,
                 text_anchor: str = "center",
                 disabled_fg: str = "#6b6b6b",
                 cursor: str = "hand2", **kwargs):
        # 背景色 = 按钮底色；Canvas 本身没有内边距概念，全部靠算尺寸
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0,
                         cursor=cursor, **kwargs)
        self._font = tkfont.Font(font=font or ("Microsoft YaHei UI", 11))
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover_bg or bg
        self._hover_fg = hover_fg or fg
        self._disabled_fg = disabled_fg
        self._normal_fg = fg
        self._padx = padx
        self._pady = pady
        self._pad_chars = width          # 按"字符宽度"定宽（和 tk.Button 的 width 一致）
        self._text_anchor = text_anchor  # center = 居中；w = 左对齐（下拉框用）
        self._command = command
        self._state = "normal"
        self._pressed = False

        self._item = self.create_text(0, 0, text=text, fill=fg,
                                      font=self._font,
                                      anchor=self._text_anchor)
        self._sync_size()

        self.bind("<Configure>", lambda _e: self._reposition())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    # ---- 尺寸与位置 ----

    def _text_width(self) -> int:
        text = self.itemcget(self._item, "text")
        return self._font.measure(text) if text else 0

    def _sync_size(self) -> None:
        """按文字 + 内边距算控件尺寸。"""
        inner = self._text_width()
        if self._pad_chars:
            # 和 tk.Button 的 width 语义对齐：按字符数算最小宽度
            inner = max(inner, self._font.measure("0") * self._pad_chars)
        width = inner + 2 * self._padx
        height = self._font.metrics("linespace") + 2 * self._pady
        self.configure(width=width, height=height)
        self._reposition()

    def _reposition(self) -> None:
        # 文字位置：垂直取几何中心再往上补 TEXT_LIFT；
        # 水平按 text_anchor —— 居中，或靠左（左边界留一个 padx）
        x = (self._padx if self._text_anchor == "w"
             else self.winfo_width() / 2)
        self.coords(self._item, x,
                    self.winfo_height() / 2 - self.TEXT_LIFT)

    # ---- 状态 ----

    def _on_enter(self, _event=None) -> None:
        if self._state != "normal":
            return
        # ⚠️ 必须走 super().configure，不能走 self.configure ——
        # 后者会把 self._bg 也改成 hover 色，_on_leave 恢复时拿到的就是
        # 已经是 hover 色的 _bg，按钮会一直高亮、回不去。
        super().configure(bg=self._hover_bg)
        self.itemconfigure(self._item, fill=self._hover_fg)

    def _on_leave(self, _event=None) -> None:
        self._pressed = False
        if self._state != "normal":
            return
        super().configure(bg=self._bg)
        self.itemconfigure(self._item, fill=self._fg)

    def _on_press(self, _event=None) -> None:
        if self._state != "normal":
            return
        self._pressed = True

    def _on_release(self, event=None) -> None:
        if self._state != "normal" or not self._pressed:
            return
        self._pressed = False
        # 松开时光标已经移出按钮就不触发（和 tk.Button 的行为一致）
        if event is not None:
            if not (0 <= event.x <= self.winfo_width()
                    and 0 <= event.y <= self.winfo_height()):
                return
        if self._command is not None:
            self._command()

    def invoke(self) -> None:
        """和 tk.Button 一样：直接触发一次命令（测试、程序化点击用）。"""
        if self._state == "normal" and self._command is not None:
            self._command()

    # ---- 兼容 tk.Button 的读写方式 ----

    def __getitem__(self, key):
        if key == "text":
            return self.itemcget(self._item, "text")
        return super().__getitem__(key)

    def __setitem__(self, key, value):
        if key == "text":
            self.set_text(value)
        else:
            super().__setitem__(key, value)

    def set_text(self, text: str) -> None:
        self.itemconfigure(self._item, text=text)
        self._sync_size()

    def configure(self, **kw):
        text = kw.pop("text", None)
        fg = kw.pop("fg", None)
        bg = kw.pop("bg", None)
        state = kw.pop("state", None)
        if "command" in kw:
            self._command = kw.pop("command")
        result = super().configure(**kw)
        if bg is not None:
            self._bg = bg
            self._hover_bg = bg
            super().configure(bg=bg)
        if fg is not None:
            self._fg = fg
            self._normal_fg = fg
            self.itemconfigure(self._item, fill=fg)
        if state is not None:
            self._apply_state(state)
        if text is not None:
            self.set_text(text)
        return result

    config = configure

    def _apply_state(self, state: str) -> None:
        self._state = state
        if state == "disabled":
            super().configure(bg=self._bg)
            self.itemconfigure(self._item, fill=self._disabled_fg)
            super().configure(cursor="")
        else:
            super().configure(bg=self._bg)
            self.itemconfigure(self._item, fill=self._normal_fg)
            super().configure(cursor="hand2")

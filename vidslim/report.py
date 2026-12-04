# -*- coding: utf-8 -*-
"""
报告生成：**行模型 + 两套渲染**。

先生成结构化行（TextRow / RuleRow / FileRow），再交给两个渲染器：

  界面  每个文件一张卡片：第一行文件名，第二行一排**小格子**（gui.py 里做）
  txt   排成列对齐的文本表格（命令行版打到终端）

每个文件最多四个格子，顺序固定，**没有内容就不占位**：

    ┌────────────────────────────────────────────────────┐
    │ 文件名（占满整行，太长就换行）                          │
    ├──────┬────────┬──────────────┬────────────────────┤
    │ 状态 │ 处理前 │ 处理后（含%）  │ 短语（跳过/失败原因）  │
    └──────┴────────┴──────────────┴────────────────────┘

格子的宽度**跟着内容走**（像一排标签，不是固定列宽）。界面里一行排不下就把
整个格子挪到下一行；如果失败的原因特别长，那一行干脆只留原因。

格子带"色标"（tone），界面按它上色：
    good  压小了（处理后体积格）
    bad   变大了 / 失败原因
    ""    没变 / 只是搬文件的说明
"""

import time
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from . import config, i18n, failure
from .engine import FileTask, FolderJob, Status


def human_size(size: int) -> str:
    """人类可读的体积（自动换单位）。"""
    if size <= 0:
        return "—"
    if size >= 1024 ** 4:
        return f"{size / 1024 ** 4:.2f} TB"
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.2f} GB"
    if size >= 1024 ** 2:
        return f"{size / 1024 ** 2:.1f} MB"
    return f"{size / 1024:.0f} KB"


def human_duration(seconds: float, short: bool = False) -> str:
    """时长。short=True 时压缩成 '1天2小时' 这种紧凑形式。"""
    if seconds <= 0:
        return "—"
    seconds = int(seconds)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)

    if short:
        if days:
            return i18n.t("duration.d_h", d=days, h=hours)
        if hours:
            return i18n.t("duration.h_m", h=hours, m=minutes)
        if minutes:
            return i18n.t("duration.m_s", m=minutes, s=secs)
        return i18n.t("duration.s", s=secs)

    parts = []
    if days:
        parts.append(i18n.t("duration.day", n=days))
    if hours:
        parts.append(i18n.t("duration.hour", n=hours))
    if minutes and not days:
        parts.append(i18n.t("duration.minute", n=minutes))
    if secs and not days and not hours:
        parts.append(i18n.t("duration.second", n=secs))
    return " ".join(parts) or i18n.t("duration.zero")


def hms(seconds: float) -> str:
    """紧凑时长，给列表列用：`1:23:45` / `23:45`。"""
    if seconds <= 0:
        return "—"
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


# ================ 行模型 ================

TEXT, RULE, FILE = "text", "rule", "file"

# 四类格子，顺序就是显示顺序；没有内容的不占位
C_STATUS, C_SRC, C_OUT, C_WHY = "status", "src", "out", "why"
CELL_ORDER = (C_STATUS, C_SRC, C_OUT, C_WHY)

# 色标：界面按它决定格子文字的颜色
GOOD, BAD = "good", "bad"

# 状态 → 色标名（界面按这个上色）
FLAG_OF_STATUS = {
    Status.DONE: "ok",
    Status.SKIPPED: "skip",
    Status.FAILED: "bad",
    Status.CANCELLED: "cancelled",
}
FLAG_MARK = {"ok": "✓", "skip": "-", "bad": "✗", "cancelled": "×", "pending": "…"}

# 状态名在渲染时取（切语言后才对，不能在这时候定死）
_STATUS_KEYS = {
    Status.DONE: "report.status_done",
    Status.SKIPPED: "report.status_skip",
    Status.FAILED: "report.status_failed",
    Status.CANCELLED: "report.status_cancelled",
}
_PENDING_KEY = "report.status_pending"


def _status_label(status) -> str:
    key = _STATUS_KEYS.get(status)
    return i18n.t(key) if key else i18n.t(_PENDING_KEY)


@dataclass
class TextRow:
    """整体部分的一行（标题、路径统计、合计……）。"""
    text: str
    style: str = ""             # "" | "folder" | "rule" | "bad" | "head"


@dataclass
class RuleRow:
    """卡片之间的分隔线（界面画、txt 不画）。"""
    pass


@dataclass
class FileRow:
    """一个文件：文件名 + 最多四个格子。格子是 (文字, 类别, 色标)。"""
    flag: str                   # ok / skip / bad / cancelled / pending
    name: str
    cells: List[Tuple[str, str, str]] = field(default_factory=list)

    def cell(self, kind: str) -> str:
        for text, key, _tone in self.cells:
            if key == kind:
                return text
        return ""

    def tone(self, kind: str) -> str:
        for _text, key, tone in self.cells:
            if key == kind:
                return tone
        return ""



# ================ 长句 → 短标签 ================

def short_note(note: str) -> str:
    """
    把报告里的长句子压成格子放得下的短标签。

    格子宽度跟着内容走，原本不必压这么狠；但这些句子是固定几种，压缩后
    一行能并排放下更多格子，扫一眼就看完。返回空串表示没有要说的。
    """
    note = (note or "").strip()
    if not note:
        return ""
    # 压缩成功后的说明是一长串编码细节（字幕/封面/音轨…），格子里没有它们的
    # 位置，这里只当"没有要说的"。想知道细节去看日志。
    # 匹配"这条 note 属于哪一类"必须用**当前语言**的文案前缀 ——
    # note 是引擎按当前语言生成的，写死中文前缀在英文界面下会全部失配。
    if i18n.t("task.verified") in note or i18n.t("task.verified_suffix") in note:
        return ""
    if note.startswith(i18n.t("task.reused_output")):
        return i18n.t("report.short_reused")
    if note.startswith(i18n.t("task.done_before")):
        return i18n.t("report.short_done_before")
    if (note.startswith(i18n.t("task.incompressible_cached"))
            or note.startswith(i18n.t("task.incompressible")[:6])):
        # 具体压不动到什么程度，体积格里的百分比已经说了（跳过的都是 0%）
        return i18n.t("report.short_no_gain")
    if note.startswith(i18n.t("task.failed_before")):
        return i18n.t("report.short_failed_before")
    if note.startswith(i18n.t("task.skip_no_file")):
        return i18n.t("report.short_skip_no_file")
    if note.startswith(i18n.t("task.copy_original")):
        return i18n.t("report.short_copy_original")
    thin = i18n.t("task.thin_copied")[:4]
    if note.startswith(thin) or note.startswith(i18n.t("task.thin_remuxed")[:4]):
        if note.startswith(i18n.t("task.thin_remux_failed")[:4]):
            return i18n.t("report.short_remux_failed")
        if "MP4" in note:
            return i18n.t("report.short_remuxed")
        return i18n.t("report.short_thin_copied")
    if note.startswith(i18n.t("task.attempt")[:2]) and " " in note:
        return note
    if note.startswith(i18n.t("reason.no_sample")[:4]):
        return i18n.t("report.short_sample_none")
    if note.startswith(i18n.t("scan.no_video")):
        return i18n.t("scan.no_video")
    return note


def _fail_reason(task: FileTask) -> str:
    """失败原因：「阶段失败：说明」，阶段名去掉重复的那一遍。"""
    stage = getattr(task, "stage", "") or ""
    label = failure.label(stage) if stage else ""
    reason = (task.error or task.note or i18n.t("failure.no_reason")).strip()
    if label and reason.startswith(label + "　"):
        reason = reason.split("　", 1)[1]
    return (i18n.t("report.fail_reason", stage=label, reason=reason)
            if label else reason)


def _out_cell(task: FileTask) -> Tuple[str, str]:
    """
    处理后体积格：体积 + 压缩百分比，颜色三档。

    压小了绿、变大了红、一动不动用普通色 —— 这样一眼扫下来，绿的才是
    真正省下空间的，红的是"压完反而更大"（少见但会出现）。
    """
    if not task.out_size:
        return "—", ""
    size = human_size(task.out_size)
    if not task.src_size:
        return size, ""
    saved = (task.src_size - task.out_size) / task.src_size * 100   # 正数=压小
    if saved >= 0.5:
        return f"{size}（{max(1, round(saved))}%）", GOOD
    if saved <= -0.5:
        return f"{size}（+{max(1, round(-saved))}%）", BAD
    return f"{size}（0%）", ""


def _why_cell(task: FileTask) -> Tuple[str, str]:
    """短语格：跳过/失败的成因，返回（文字, 色标）。"""
    if task.status == Status.DONE:
        return "", ""                       # 压成了就不多话（画质看日志）
    if task.status == Status.SKIPPED:
        return short_note(task.note), ""
    if task.status == Status.FAILED:
        return _fail_reason(task), BAD
    return "", ""                           # 取消、未处理：状态格已经说清了


def file_row(task: FileTask) -> FileRow:
    """把一个任务变成一行：状态 + 处理前 + 处理后（含%） + 短语。"""
    flag = FLAG_OF_STATUS.get(task.status, "pending")
    cells: List[Tuple[str, str, str]] = [
        (_status_label(task.status), C_STATUS, flag),
    ]

    if task.src_size:
        cells.append((human_size(task.src_size), C_SRC, ""))
    elif task.status in (Status.DONE, Status.SKIPPED):
        cells.append(("—", C_SRC, ""))

    if task.status in (Status.DONE, Status.SKIPPED):
        text, tone = _out_cell(task)
        cells.append((text, C_OUT, tone))

    why, tone = _why_cell(task)
    if why:
        cells.append((why, C_WHY, tone))

    return FileRow(flag=flag, name=task.filename, cells=cells)



# ================ 组装 ================

def build_rows(jobs: List[FolderJob], elapsed: float,
               title: str = "",
               hw_summary: Optional[Dict[str, Optional[Dict[str, float]]]] = None,
               finished: bool = True) -> List[object]:
    """
    生成结构化报告（界面和 txt 都从这里渲染）。

    `hw_summary` 是 HW 三项的统计（见 hwstats.HwStats.summary），
    形如 {"enc": {"min","max","avg","n"}, "io": ..., "speed": ...}，
    取不到的项为 None 或缺失 —— 缺了就不写那一行。

    `finished=False` 表示任务还没跑完。这时报告顶部会带一条「进行中」提示，
    硬件统计那一段也不给具体数字（只在跑的过程中不断累积，中途看没有意义）。
    报告**允许中途打开**，但必须让读的人一眼分清"这是最终结果"还是"临时快照"。
    """
    rows: List[object] = []
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    title = title or i18n.t("report.doc_title")

    rows.append(TextRow("=" * TXT_WIDTH, "rule"))
    rows.append(TextRow(title, "head"))
    rows.append(TextRow(i18n.t("report.generated_at", time=stamp)))
    if not finished:
        # 醒目一点：避免把半截数据当最终结果（尤其是体积、节省率这类)
        rows.append(TextRow(i18n.t("report.in_progress"), "bad"))
    rows.append(TextRow("=" * TXT_WIDTH, "rule"))
    rows.append(TextRow(""))

    total_all = {"files": 0, "done": 0, "skipped": 0, "failed": 0,
                 "cancelled": 0, "pending": 0}
    size_before = 0
    size_after = 0

    for job in jobs:
        if not job.tasks:
            continue

        counts = {"done": 0, "skipped": 0, "failed": 0, "cancelled": 0, "pending": 0}
        job_before = 0
        job_after = 0

        for task in job.tasks:
            if task.status == Status.DONE:
                counts["done"] += 1
            elif task.status == Status.SKIPPED:
                counts["skipped"] += 1
            elif task.status == Status.FAILED:
                counts["failed"] += 1
            elif task.status == Status.CANCELLED:
                counts["cancelled"] += 1
            else:
                counts["pending"] += 1

            if task.status in (Status.DONE, Status.SKIPPED):
                job_before += task.src_size
                job_after += task.out_size or task.src_size

        size_before += job_before
        size_after += job_after
        for key, value in counts.items():
            total_all[key] += value
        total_all["files"] += len(job.tasks)

        rows.append(TextRow(f"■ {job.path}", "folder"))
        rows.append(TextRow(i18n.t(
            "report.group_line", n=len(job.tasks), done=counts["done"],
            skipped=counts["skipped"], failed=counts["failed"])))
        if job_before:
            save_pct = (job_before - job_after) / job_before * 100
            rows.append(TextRow(i18n.t(
                "report.group_size", before=human_size(job_before),
                after=human_size(job_after), pct=f"{save_pct:.0f}")))
        rows.append(TextRow(""))

        for index, task in enumerate(job.tasks):
            if index:
                rows.append(RuleRow())
            rows.append(file_row(task))

        rows.append(TextRow(""))

    rows.append(TextRow("-" * TXT_WIDTH, "rule"))
    total_line = i18n.t(
        "report.total_line", n=total_all["files"], done=total_all["done"],
        skipped=total_all["skipped"], failed=total_all["failed"])
    if total_all["pending"]:
        total_line += i18n.t("report.total_pending", n=total_all["pending"])
    if total_all["cancelled"]:
        total_line += i18n.t("report.total_cancelled", n=total_all["cancelled"])
    rows.append(TextRow(total_line))
    if size_before:
        save_pct = (size_before - size_after) / size_before * 100
        rows.append(TextRow(i18n.t(
            "report.total_size", before=human_size(size_before),
            after=human_size(size_after),
            saved=human_size(size_before - size_after),
            pct=f"{save_pct:.0f}")))
    rows.append(TextRow(i18n.t("report.elapsed",
                               time=human_duration(elapsed))))
    rows.extend(_hw_rows(hw_summary, finished))
    rows.append(TextRow(""))

    # 失败明细：单独再列一次，方便照着一项项处理
    failures = [(j.path, t) for j in jobs for t in j.tasks
                if t.status == Status.FAILED]
    if failures:
        rows.append(TextRow(i18n.t("report.failures_title", n=len(failures)),
                            "bad"))
        for folder, task in failures:
            rows.append(TextRow(f"  ✗ {task.filename}", "bad"))
            rows.append(TextRow(i18n.t("report.fail_folder", path=folder)))
            rows.append(TextRow(i18n.t(
                "report.fail_size", size=human_size(task.src_size))))
            reason_line = i18n.t(
                "report.fail_reason_line",
                reason=task.error or i18n.t("failure.unknown"))
            for index, part in enumerate(_pack([reason_line], TXT_WIDTH - 8)):
                rows.append(TextRow("      " + ("  " if index else "") + part))
            if task.detail:
                rows.append(TextRow(i18n.t("report.fail_detail",
                                           detail=task.detail)))
            rows.append(TextRow(i18n.t("report.fail_advice",
                                       advice=_advice(task))))
        rows.append(TextRow(""))

    return rows


def _hw_rows(hw_summary, finished: bool) -> List[object]:
    """
    硬件三项的峰谷/平均那一段。

    没跑完就只写一句「统计中」：这些值是随采样一路累积的，
    中途看到的既不是最终结果，也不代表"压得怎么样"。

    一行一项，写成「峰值 / 谷值 / 平均值」三个数并排 —— 
    比三行拆开更快扫到对比关系。
    """
    if not hw_summary:
        return []
    if not finished:
        return [TextRow(i18n.t("report.hw_pending"))]

    # (键, 名称, 数值格式化) —— 数值一律定宽右对齐，三行才看得成一列
    specs = (
        ("enc", i18n.t("report.hw_enc"), lambda v: f"{v:.0f}%"),
        ("io", i18n.t("report.hw_io"), lambda v: f"{v:.1f} MB/s"),
        ("speed", i18n.t("report.hw_speed"), lambda v: f"{v:.2f}x"),
    )
    lines = []
    # 名称定宽：三种语言的名称字数不一样，不定宽后面几列就错开。
    # 用**显示宽度**补空格（中文占 2 格），不是 rjust(len) —— 后者按字符算，
    # 中英混排会差一倍。
    name_w = max(_dwidth(i18n.t("report.hw_enc")),
                 _dwidth(i18n.t("report.hw_io")),
                 _dwidth(i18n.t("report.hw_speed")))
    # 数值列同理：先取三项里最宽的那个，全部补到同宽
    num_w = 0
    for key, _label, fmt in specs:
        stat = hw_summary.get(key)
        if stat:
            for v in (stat["max"], stat["min"], stat["avg"]):
                num_w = max(num_w, _dwidth(fmt(v)))

    def pad(text: str, width: int) -> str:
        return text + " " * max(0, width - _dwidth(text))

    for key, label, fmt in specs:
        stat = hw_summary.get(key)
        if not stat:
            continue
        lines.append(TextRow(i18n.t(
            "report.hw_line", name=pad(label, name_w),
            peak=pad(fmt(stat["max"]), num_w),
            low=pad(fmt(stat["min"]), num_w),
            avg=pad(fmt(stat["avg"]), num_w)).rstrip()))
    if not lines:
        return []
    return [TextRow(i18n.t("report.hw_title"), "rule")] + lines


def _advice(task: FileTask) -> str:
    """失败文件该拿它怎么办 —— 报告里给一句能照着做的建议。"""
    stage = getattr(task, "stage", "") or ""
    if stage == failure.PROBE:
        return i18n.t("report.advice_probe")
    if stage == failure.ENCODE:
        return i18n.t("report.advice_encode")
    if stage == failure.VERIFY:
        return i18n.t("report.advice_verify")
    if stage == failure.WRITE:
        return i18n.t("report.advice_write")
    return i18n.t("report.advice_default")


# ================ 宽度工具（显示格数，汉字算 2 格） ================

TXT_WIDTH = 91              # txt 版正文总宽（格）＝界面 728px ÷ 8px
TXT_INDENT = 2              # 文件行缩进
TXT_GAP = 2                 # 格子之间的缝
TXT_BASE = {C_STATUS: 6, C_SRC: 9, C_OUT: 12, C_WHY: 12}

# 短语超过这个格数就不参与列宽（太多会把别的列挤没），渲染时整行留给它
TXT_WHY_MAX = 36


def _dwidth(text: str) -> int:
    """字符串在等宽字体里占的格数（汉字/全角标点算 2 格）。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
               for ch in text)


def _hard_break(term: str, width: int) -> List[str]:
    """单个片段本身就超宽（比如一个超长文件名）时按格数硬切。"""
    out: List[str] = []
    cur = ""
    used = 0
    for ch in term:
        cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if used + cw > width and cur:
            out.append(cur)
            cur, used = "", 0
        cur += ch
        used += cw
    if cur:
        out.append(cur)
    return out or [""]


def _pack(terms: Sequence[str], width: int) -> List[str]:
    """把若干片段拼成不超过 width 格的若干行，优先在片段边界断开。"""
    lines: List[str] = []
    cur = ""
    for term in terms:
        if not term:
            continue
        for chunk in _hard_break(term, width):
            if not cur:
                cur = chunk
            elif _dwidth(cur) + 1 + _dwidth(chunk) <= width:
                cur = cur + " " + chunk
            else:
                lines.append(cur)
                cur = chunk
    if cur:
        lines.append(cur)
    return lines


def _fit(text: str, width: int) -> str:
    """把一格的内容补齐（或截断加 …）到固定格数 —— 表格对齐靠它。"""
    text = text or ""
    used = _dwidth(text)
    if used > width:
        out = ""
        used = 0
        for ch in text:
            cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
            if used + cw > width - 1:
                break
            out += ch
            used += cw
        return out + "…" + " " * (width - used - 1)
    return text + " " * (width - used)


def text_columns(rows: Sequence[object], total: int = TXT_WIDTH) -> dict:
    """
    txt 版列宽（显示格数）：每一列取这一批里最宽的内容。

    txt 里没有色块，只能靠上下对齐来分辨"这是同一类信息"，所以这边
    不像界面那样让格子宽度跟着内容走，而是**同类信息严格同一列**。
    """
    want = dict(TXT_BASE)
    for row in rows:
        if not isinstance(row, FileRow):
            continue
        for text, kind, _tone in row.cells:
            if kind == C_WHY and _dwidth(text) > TXT_WHY_MAX:
                continue                    # 超长原因走整行，不参与列宽
            want[kind] = max(want[kind], _dwidth(text) + 2)
    return want


def render_text(rows: Sequence[object], total: int = TXT_WIDTH,
                rules: bool = False) -> str:
    """把行模型渲染成文本表格（存 txt 用；rules=True 时画分隔线）。"""
    cols = text_columns(rows, total)
    lines: List[str] = []

    for row in rows:
        if isinstance(row, TextRow):
            lines.append(row.text)
            continue
        if isinstance(row, RuleRow):
            if rules:
                lines.append(" " * TXT_INDENT + "─" * (total - TXT_INDENT))
            continue

        indent = " " * TXT_INDENT
        mark = FLAG_MARK.get(row.flag, "…")
        name_lines = _pack([f"{mark} {row.name}"], total - TXT_INDENT)
        for index, part in enumerate(name_lines):
            lines.append((indent + "  " if index else indent) + part)

        why = row.cell(C_WHY)
        if row.flag == "bad" and _dwidth(why) > TXT_WHY_MAX:
            # 失败原因特别长：不画格子，整行留给它
            for part in _pack([why], total - TXT_INDENT * 2):
                lines.append(indent * 2 + part)
            continue

        parts = [_fit(row.cell(kind), cols[kind]) for kind in CELL_ORDER]
        lines.append((indent + (" " * TXT_GAP).join(parts)).rstrip())

    return "\n".join(lines)


def build_report(jobs: List[FolderJob], elapsed: float,
                 title: str = "", hw_summary=None,
                 finished: bool = True) -> str:
    """生成纯文本报告（命令行 / 存档用）。参数含义见 build_rows。"""
    return render_text(build_rows(jobs, elapsed, title,
                                  hw_summary=hw_summary, finished=finished))


def build_summary_line(snapshot: dict) -> str:
    """一行进度摘要（界面底部/命令行用）。"""
    done = snapshot.get("done", 0)
    failed = snapshot.get("failed", 0)
    total = snapshot.get("total", 0)
    saved = snapshot.get("saved", 0)
    eta = snapshot.get("eta", 0)

    parts = [f"{done + failed}/{total}"]
    if saved:
        parts.append(i18n.t("status.saved", size=human_size(saved)))
    if eta > 0 and snapshot.get("running"):
        parts.append(i18n.t("status.remaining", time=human_duration(eta, short=True)))
    if failed:
        parts.append(i18n.t("status.failed_count", n=failed))
    return "　".join(parts)

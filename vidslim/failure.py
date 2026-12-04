# -*- coding: utf-8 -*-
"""
失败分类：把一句含糊的报错变成"哪一步 + 什么错 + 还有没有救"。

分五类，判定顺序如下：

  探测    读不出媒体信息（文件损坏 / 根本不是视频）   → 重试没用
  编码    ffmpeg 非零退出                            → 重试常能过
  校验    产物对不上预期（分辨率 / 时长 / 音轨…）      → 重试没用，是确定性的
  写入    改名、写文件失败（被占用 / 磁盘满 / 权限）   → 多半有用
  内部    程序自身的异常                              → 有用

界面和报告只放得下一行摘要，完整的 ffmpeg 报错原文另存一份 txt
（logs\\failures\\），真要动手查的时候有地方看。
"""

import os
import time
from typing import Optional

from . import config, i18n, logger

# ---- 阶段 --------------------------------------------------------------

PROBE = "probe"
ENCODE = "encode"
VERIFY = "verify"
WRITE = "write"
INTERNAL = "internal"

# 阶段名走 i18n（延迟到调用时取，切语言后才对）
_LABEL_KEYS = {
    PROBE: "failure.probe",
    ENCODE: "failure.encode",
    VERIFY: "failure.verify",
    WRITE: "failure.write",
    INTERNAL: "failure.internal",
}

# 所有阶段（顺序即判定顺序）。阶段名走 i18n，不要再加一份写死的
# 名字字典 —— 拿它反查会因语言切换而失配。
STAGES = (PROBE, ENCODE, VERIFY, WRITE, INTERNAL)

# 值得自动重试的阶段。探测和校验都是"同一个输入必然得到同一个结果"，
# 再跑一遍只是白白浪费时间（还可能再浪费十几分钟编码）。
RETRYABLE = (ENCODE, WRITE, INTERNAL)


def label(stage: str) -> str:
    key = _LABEL_KEYS.get(stage)
    return i18n.t(key) if key else (stage or i18n.t("failure.unknown"))


def retryable(stage: str) -> bool:
    return stage in RETRYABLE


def unknown_stage() -> str:
    return INTERNAL


# ---- 原因猜测 ----------------------------------------------------------

# ffmpeg 的报错原文里挑几个高频关键词，翻成可读说明。
# 只对"用户能做点什么"的情况给提示，其余留空 —— 猜错了比不说更糟。
_CAUSE_HINTS = (
    (("openencodesessionex", "nvenc", "no encode device",
      "cuda out of memory", "out of memory"),
     "failure.hint.gpu_busy"),
    (("no space left", "磁盘空间不足", "not enough space"),
     "failure.hint.disk_full"),
    (("permission denied", "access is denied", "being used by another process",
      "另一个程序正在使用"),
     "failure.hint.locked"),
    (("invalid data found", "error while decoding", "moov atom not found"),
     "failure.hint.corrupt"),
    (("invalid argument", "unable to find a suitable output format"),
     "failure.hint.unsupported"),
)


def guess_cause(text: str) -> str:
    """从 ffmpeg 报错原文里猜一个人类可读的可能原因；猜不出就返回空串。"""
    if not text:
        return ""
    low = text.lower()
    for keys, dict_key in _CAUSE_HINTS:
        for key in keys:
            if key in low:
                return i18n.t(dict_key)
    return ""


# ---- 摘要 --------------------------------------------------------------

def summarize(stage: str, reason: str, exit_code: Optional[int] = None,
              log_text: str = "") -> str:
    """
    一行摘要，给界面和报告用（宽度有限，只放最该看的东西）。

    形如：编码　ffmpeg 退出码 -1073741819（看起来是显卡编码器忙不过来）
    """
    head = label(stage)
    body = (reason or "").strip() or i18n.t("failure.no_reason")

    # 报错原文里认得出原因就说原因（信息量更大），认不出才退回退出码释义。
    # 探测失败时 reason 本身就是 ffprobe 的 stderr（见 probe._probe_error_text），
    # 所以 reason 也要拿来猜 —— 否则界面只会显示一句
    # "Invalid data found when processing input"，读的人不知道该怎么办。
    extra = guess_cause(log_text) or guess_cause(body)
    # 摘要只放"哪个文件出问题"之外的结论：带完整路径会把它撑爆
    body = _strip_path_prefix(body)
    if not extra:
        explained = logger.explain_exit_code(exit_code)
        if explained and exit_code not in (None, 1):
            extra = explained
    if extra:
        body = f"{body}（{extra}）"
    return i18n.t("failure.summary", head=head, body=body)


def _strip_path_prefix(text: str) -> str:
    """
    去掉 ffprobe 报错开头的 "X:\\path\\file.mp4: "。

    摘要里已经有文件名/路径的信息，一行塞两个完整路径会把人劝退。
    """
    marker = ": "
    if len(text) > 3 and text[1:3] in (":\\", ":/") and marker in text:
        head, _, tail = text.partition(marker)
        if tail.strip():
            return tail.strip()
    return text


# ---- 详情落盘 ----------------------------------------------------------

DETAIL_TAIL_LINES = 20


def detail_text(
    src_path: str,
    stage: str,
    reason: str,
    exit_code: Optional[int] = None,
    log_text: str = "",
    src_size: int = 0,
    out_path: str = "",
    attempt: int = 1,
) -> str:
    """给一个失败文件拼出完整详情（存进 logs\\failures\\）。"""
    lines = [
        i18n.t("failure.detail_time", time=time.strftime("%Y-%m-%d %H:%M:%S")),
        i18n.t("failure.detail_file", path=src_path),
        i18n.t("failure.detail_stage", stage=label(stage)),
        i18n.t("failure.detail_reason", reason=reason or i18n.t("failure.unknown")),
    ]
    if out_path:
        lines.append(i18n.t("failure.detail_output", path=out_path))
    if src_size:
        lines.append(i18n.t("failure.detail_size",
                            size=f"{src_size / (1024 * 1024):.1f}"))
    if exit_code is not None:
        # 只放释义：码值由模板自己写，避免 "1（exit code 1 (...)）" 重复。
        # 括号按语言给：英文用半角，否则中英混排会很怪。
        explained = logger.exit_code_reason(exit_code)
        if explained:
            left, right = ("(", ")") if i18n.get_language() == "en" else ("（", "）")
            explained = f"{left}{explained}{right}"
        lines.append(i18n.t("failure.detail_exit", code=exit_code,
                            explained=explained or ""))
    lines.append(i18n.t("failure.detail_attempt", n=attempt))
    hint = guess_cause(log_text)
    if hint:
        lines.append(i18n.t("failure.detail_hint", hint=hint))
    if log_text:
        tail = log_text.strip().splitlines()[-DETAIL_TAIL_LINES:]
        lines.append("")
        lines.append(i18n.t("failure.detail_tail", n=len(tail)))
        lines.extend(tail)
    return "\n".join(lines)


def save_detail(
    src_path: str,
    stage: str,
    reason: str,
    exit_code: Optional[int] = None,
    log_text: str = "",
    **kwargs,
) -> str:
    """写详情文件，返回路径（写不进去返回空串 —— 失败处理不该再抛异常）。"""
    try:
        text = detail_text(src_path, stage, reason,
                           exit_code=exit_code, log_text=log_text, **kwargs)
    except Exception:
        return ""
    return logger.save_failure_detail(src_path, text)

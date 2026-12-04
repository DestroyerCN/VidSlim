# -*- coding: utf-8 -*-
"""
界面多语言。

支持的三种语言：
    zh-CN   简体中文（源语言，默认）
    zh-TW   繁體中文（台湾用词：軟體 / 檔案 / 設定）
    en      English (US)
    ja      日本語（用词优先级：漢字 > ひらがな > カタカナ；
            专有名词如 AV1 / H.265 / HEVC / AVC / CQ 保留英文）

用法：
    from . import i18n
    i18n.set_language("en")
    label = i18n.t("settings.title")
    status = i18n.t("main.files_total", n=12)

设计要求：
  · **中文是源语言**：所有 key 的中文先写在 `i18n_strings.ZH_CN` 里，
    繁中和英文是翻译。key 名一律英文点分（`settings.parallel_encodes`），
    不参与显示。
  · **缺 key 不崩**：回退中文表；中文也没有就返回 key 本身（界面上会看到
    `settings.foo` 这种，一眼能认出是漏了）。同时在 stderr 记一行警告。
  · **缺翻译不崩**：某个语言漏了某条，同样回退中文 —— 好看过空白。
  · `t()` 支持 `lang=` 显式指定语言：切语言后要弹「目标语言」的重启提示，
    那一句必须用**将要生效的语言**写，不能用当前语言。
"""

import sys
from typing import Any, Dict, Optional

from . import i18n_strings as S

# 语言代码 → 下拉框里显示的名字。**每种语言用自己的文字写**：
# 简体写"简体中文"，繁体写"繁體中文"，英文写"English"。
# 不写"英语"——那是从简体视角称呼别人，不是标准做法。
LANGUAGE_LABELS = {
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
    "en": "English",
    "ja": "日本語",
}
LANGUAGES = tuple(LANGUAGE_LABELS)          # ("zh-CN", "zh-TW", "en", "ja")
DEFAULT_LANGUAGE = "zh-CN"

_TABLES: Dict[str, Dict[str, str]] = {
    "zh-CN": S.ZH_CN,
    "zh-TW": S.ZH_TW,
    "en": S.EN,
    "ja": S.JA,
}

_current = DEFAULT_LANGUAGE


def set_language(code: str) -> str:
    """切换当前语言。认不出的代码按默认语言处理，返回实际生效的那个。"""
    global _current
    _current = code if code in _TABLES else DEFAULT_LANGUAGE
    return _current


def get_language() -> str:
    return _current


def label_of(code: str) -> str:
    """下拉框里显示的语言名（用它自己的文字）。"""
    return LANGUAGE_LABELS.get(code, code)


def t(key: str, lang: Optional[str] = None, **kwargs: Any) -> str:
    """
    取一条文案。

    lang 不传就用当前语言；传了就用那个语言（重启提示要用目标语言）。
    kwargs 走 str.format，模板里用 {n} / {name} 这类占位符。
    """
    table = _TABLES.get(lang or _current) or _TABLES[DEFAULT_LANGUAGE]
    text = table.get(key)

    if text is None:
        # 先回退中文，再回退 key 本身。两种情况都要留痕迹，否则漏译永远发现不了。
        text = _TABLES[DEFAULT_LANGUAGE].get(key)
        if text is None:
            _warn(f"缺文案 key：{key}")
            return key
        _warn(f"「{lang or _current}」缺翻译：{key}（已回退中文）")

    if kwargs:
        try:
            text = text.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            _warn(f"文案占位符不匹配：{key}（模板 {text!r}，参数 {kwargs!r}）")
    return text


_warned: set = set()


def _warn(message: str) -> None:
    """同一条只警告一次，避免界面刷新把 stderr 刷爆。"""
    if message in _warned:
        return
    _warned.add(message)
    try:
        sys.stderr.write(f"[i18n] {message}\n")
        sys.stderr.flush()
    except Exception:
        pass


def missing_keys() -> Dict[str, list]:
    """
    三份表对不齐的 key（测试用）。

    返回 {"zh-TW": [...], "en": [...]} —— 列出各语言缺的 key。
    """
    source = set(_TABLES[DEFAULT_LANGUAGE])
    result: Dict[str, list] = {}
    for code, table in _TABLES.items():
        if code == DEFAULT_LANGUAGE:
            continue
        # `xxx_one` 是"数量为 1"的变体（英文/日文用），
        # 只在该语言需要时才建，不算"多余"。
        own = {k for k in table if not k.endswith("_one")}
        missing = sorted(source - set(table))
        extra = sorted(own - source)
        if missing or extra:
            result[code] = missing + [f"+多余:{k}" for k in extra]
    return result

# -*- coding: utf-8 -*-
r"""
调试通道：让助手能看到正在运行的软件在做什么。

## 为什么走文件而不是 socket

本机 socket 只接受 127.0.0.1 的连接，外网进不来 —— 但**同一台电脑上的
任何进程**都能连。而这个通道能下发指令，指令在 WebView2 里执行 JS，
JS 又能摸到 `window.pywebview.api`（整个后端 bridge）。也就是说，本机
任意程序连上来就能获得"以 VidSlim 身份操作文件"的能力 —— 这是**扩大
攻击面**，不是缩小。

文件方案的权限跟着文件系统走：`logs\debug\` 只有当前用户能读写。
攻击者要读，得先有你的文件权限 —— 那时它本来就能读你的素材了，
这个通道不额外给它任何东西。（token 挡不住这种场景：token 写在文件里，
同一个人权限下照样能读出来。）

代价是 ~200ms 的轮询延迟，对改 bug 完全够用。

## 文件布局

    logs\debug\
      ├─ events.jsonl    前端 → 后端 → 助手。一条事件一行 JSON
      ├─ cmd.json        助手 → 前端。当前待执行指令（单条，覆盖写）
      └─ result.json     前端 → 助手。上一条指令的执行结果

指令用"覆盖写"而不是队列：助手一次只关心最新的一条，积压的旧指令
执行完也没意义。前端轮询时带上已完成的 id，后端据此判断要不要重发。

## 权限边界

两个开关，都必须开：

  · `channel`     总开关。关掉后前端完全不采集、不轮询
  · `allow_eval`  远程指令。**默认关**，只读不写

`allow_eval` 关着时，`cmd.json` 里出现指令也不会被执行 —— 判定在前端
（`debugtap.js`）和后端各做一次，两边都不认这个开关之外的东西。
"""

import json
import os
import time
from typing import Any, Dict, List, Optional

from . import config

# 采集项。前端按这个列表勾选，多一项少一项都要两边同步改
EVENT_KINDS = [
    "view",      # 页面切换
    "click",     # 点击操作
    "error",     # JS 错误（含未捕获的 Promise 拒绝）
    "api",       # 后端调用
    "snapshot",  # 每次快照后的关键变量
]

# 事件文件上限。超过就重开一个空文件 —— 调试日志不需要留全部历史，
# 而无限追加会在一次长时间运行里堆到几十 MB
MAX_EVENT_BYTES = 8 * 1024 * 1024

# 结果文件里最多保留几条。助手只关心最新的，留几条够对照
MAX_RESULTS = 20


def debug_dir() -> str:
    return os.path.join(config.APP_DIR, "logs", "debug")


def _events_path() -> str:
    return os.path.join(debug_dir(), "events.jsonl")


def _cmd_path() -> str:
    return os.path.join(debug_dir(), "cmd.json")


def _result_path() -> str:
    return os.path.join(debug_dir(), "result.json")


def _state_path() -> str:
    return os.path.join(debug_dir(), "state.json")


def _ensure_dir() -> None:
    d = debug_dir()
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)


# ---------------------------------------------------------------- 配置

DEFAULT_STATE = {
    "channel": False,       # 总开关，默认关
    "allow_eval": False,    # 远程指令，默认关（只读）
    "kinds": {k: False for k in EVENT_KINDS},
}


def load_state() -> Dict[str, Any]:
    """读通道配置。文件不存在或损坏时返回默认（全关）。"""
    try:
        with open(_state_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh) or {}
    except Exception:
        return json.loads(json.dumps(DEFAULT_STATE))

    out = json.loads(json.dumps(DEFAULT_STATE))
    out["channel"] = bool(data.get("channel"))
    out["allow_eval"] = bool(data.get("allow_eval"))
    kinds = data.get("kinds") or {}
    for k in EVENT_KINDS:
        out["kinds"][k] = bool(kinds.get(k))
    return out


def save_state(state: Dict[str, Any]) -> None:
    _ensure_dir()
    cfg = json.loads(json.dumps(DEFAULT_STATE))
    cfg["channel"] = bool(state.get("channel"))
    cfg["allow_eval"] = bool(state.get("allow_eval"))
    kinds = state.get("kinds") or {}
    for k in EVENT_KINDS:
        cfg["kinds"][k] = bool(kinds.get(k))
    _write_json(_state_path(), cfg)


def _write_json(path: str, obj: Any) -> None:
    """原子写。先写临时文件再 os.replace —— 读的一方永远看到完整内容。"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _read_json(path: str) -> Optional[Any]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


# ---------------------------------------------------------------- 事件

def append_events(events: List[Dict[str, Any]]) -> int:
    """
    前端推来的一批事件追加到 events.jsonl。返回写入条数。

    每行一条 JSON —— 助手那边可以 `tail -n 50` 直接看，不用解析整个文件。
    超过 MAX_EVENT_BYTES 就换个新文件（保留当前这批，不丢最新）。
    """
    if not events:
        return 0
    _ensure_dir()
    p = _events_path()
    # 太大就重开，避免一次长时间运行把盘写满
    try:
        if os.path.isfile(p) and os.path.getsize(p) > MAX_EVENT_BYTES:
            os.replace(p, p + ".old")
    except Exception:
        pass

    n = 0
    with open(p, "a", encoding="utf-8") as fh:
        for ev in events:
            try:
                fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
                n += 1
            except Exception:
                continue
    return n


def read_events(limit: int = 200) -> List[Dict[str, Any]]:
    """读最近 N 条事件。助手主要用这个。"""
    p = _events_path()
    if not os.path.isfile(p):
        return []
    try:
        with open(p, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
    except Exception:
        return []
    out = []
    for ln in lines[-limit:]:
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


# ---------------------------------------------------------------- 指令

def post_command(js: str, note: str = "") -> Dict[str, Any]:
    """
    助手侧调用：下发一条 JS 给前端执行。

    **这里不做权限判断，判断在 bridge 的方法里** —— 因为 bridge 拿得到
    配置，这个模块只负责写文件。两边都判断一次是故意的：漏一次还有另一次。
    """
    _ensure_dir()
    cmd = {
        "id": "c%d" % int(time.time() * 1000),
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "js": js,
        "note": note,
    }
    _write_json(_cmd_path(), cmd)
    return cmd


def take_command(last_done: str = "") -> Optional[Dict[str, Any]]:
    """
    前端轮询：取当前待执行指令。

    `last_done` 是前端最近执行完的指令 id。和 cmd.json 里的 id 一样就说明
    这条已经执行过，返回 None —— 否则前端每 200ms 会重复执行同一条。
    """
    cmd = _read_json(_cmd_path())
    if not isinstance(cmd, dict) or not cmd.get("id"):
        return None
    if last_done and cmd["id"] == last_done:
        return None
    return cmd


def read_results(limit: int = MAX_RESULTS) -> List[Dict[str, Any]]:
    data = _read_json(_result_path())
    if not isinstance(data, list):
        return []
    return data[-limit:]


def append_result(cmd_id: str, ok: bool, value: Any,
                  err: str = "") -> None:
    """前端回写执行结果。保留最近 MAX_RESULTS 条。"""
    _ensure_dir()
    rows = read_results(limit=MAX_RESULTS)
    rows.append({
        "id": cmd_id,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "ok": bool(ok),
        "value": value,
        "error": err,
    })
    _write_json(_result_path(), rows[-MAX_RESULTS:])


# ---------------------------------------------------------------- 清理

def clear() -> Dict[str, int]:
    """
    清空调试数据。**不删目录**（目录还在，开关和勾选状态要继续留着），
    只清事件和指令。
    """
    stats = {"events": 0, "cmd": 0, "result": 0}
    for name, path in (("events", _events_path()),
                       ("cmd", _cmd_path()),
                       ("result", _result_path())):
        try:
            if os.path.isfile(path):
                os.remove(path)
                stats[name] = 1
        except Exception:
            pass
    old = _events_path() + ".old"
    try:
        if os.path.isfile(old):
            os.remove(old)
    except Exception:
        pass
    return stats


def stats() -> Dict[str, Any]:
    """界面上显示用：事件条数、文件大小、最近一条时间。"""
    p = _events_path()
    size = 0
    count = 0
    last = ""
    try:
        if os.path.isfile(p):
            size = os.path.getsize(p)
            with open(p, "r", encoding="utf-8") as fh:
                for ln in fh:
                    if ln.strip():
                        count += 1
            evs = read_events(limit=1)
            if evs:
                last = str(evs[-1].get("t") or "")
    except Exception:
        pass
    return {"events": count, "bytes": size, "last": last,
            "dir": debug_dir()}


def enabled() -> bool:
    """通道总开关 + 全局调试开关，两个都得开。"""
    from . import debugtools
    if not debugtools.enabled():
        return False
    return load_state().get("channel", False)

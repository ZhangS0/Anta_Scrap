"""submit_feedback 的归一规则（纯函数、无重依赖）。

mcp_server 写入前调用，scripts/feedback_stats.py 读取历史日志时复用同一套规则，
保证「落盘后的数据」和「统计时的口径」一致。
"""

from __future__ import annotations

import re
from typing import Any, Optional

FEEDBACK_CATEGORIES = ("skill_call", "field_note", "report_note", "issue")
STATUSES = ("ok", "partial", "failed", "blocked", "recovered")

# (归一值, 关键词)：status 用词实测有 16 种写法（ok/OK/success/delivered/pushed/BLOCKED_AUTH/…），
# 按子串匹配归一；顺序即优先级（blocked 先于 partial：generated_push_blocked 归 blocked）。
_STATUS_RULES = (
    ("recovered", ("recover", "resolved", "fixed", "已恢复")),
    ("blocked", ("block",)),
    ("partial", ("partial", "pending", "caveat", "generated", "except", "email_only", "待")),
    ("failed", ("fail", "error", "timeout", "ineffective", "down", "失败", "超时")),
    ("ok", ("ok", "success", "done", "delivered", "pushed", "sent", "final", "complete", "已交付", "已推送")),
)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_EVENT_DATE_RE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})")
_REPORT_PREFIX_RE = re.compile(r"^\s*([a-z][a-z0-9_]+)")
_REPORT_SPLIT_RE = re.compile(r"[ /|,，+、;；]+")


def normalize_status(raw: Any) -> tuple[Any, Optional[str]]:
    """返回 (status, status_raw)。

    能归一的给枚举值，原文与枚举不同时放进 status_raw；认不出的写法原样保留（status_raw 为 None）。
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return raw, None
    s = str(raw).strip().lower()
    for canon, keywords in _STATUS_RULES:
        if any(k in s for k in keywords):
            return canon, (raw if s != canon else None)
    return raw, None


def redact_emails(text: str) -> str:
    """邮箱地址替换为 ***@***（反馈正文只该有结论，不该带收件人地址）。"""
    return _EMAIL_RE.sub("***@***", text)


def looks_like_employee_id(username: str) -> bool:
    """工号是纯数字串；姓名/邮箱形态的 username 按人统计会对不上。"""
    return bool(re.fullmatch(r"\d{5,12}", (username or "").strip()))


def event_date(context: dict) -> Optional[str]:
    """context.event_date / event_ts 里的 YYYY-MM-DD：补推时用它决定写进哪一天的文件。

    ts 永远是提交时间；2026-10-26 的 11 条 issue 讲的都是 10-24~26 的事，按 ts 统计会失真。
    """
    for key in ("event_date", "event_ts"):
        v = context.get(key)
        if isinstance(v, str):
            m = _EVENT_DATE_RE.match(v)
            if m:
                return m.group(1)
    return None


def infer_report(title: str, known_keys) -> Optional[str]:
    """skill_call 标题多以报表 key 开头（"retail_daily_kolon 品牌级月累导出成功 1行"）：
    context 缺 report 时据此回填。"""
    m = _REPORT_PREFIX_RE.match(title or "")
    return m.group(1) if m and m.group(1) in known_keys else None


def split_reports(value: Any, known_keys=()) -> list:
    """context.report → 报表 key 列表。

    实测写法有数组、`retail_daily_descente + retail_daily_kolon`、`A|B` 等多种：含已知 key 的按分隔符
    切开；不含的无分隔符整体算一个名字（报告 id 之类也照常计数，不丢弃）；`x/y` 简写仍按 / 切开。
    `retail_daily_descente/kolon` 这类「已知 key + 简写」，简写部分按已知 key 的前缀补全。
    """
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    parts = [p for p in _REPORT_SPLIT_RE.split(text) if p]
    known = [p for p in parts if p in known_keys]
    if known:
        if len(known) == 1:
            prefix = known[0].rsplit("_", 1)[0]
            parts = [p if p in known_keys or f"{prefix}_{p}" not in known_keys else f"{prefix}_{p}" for p in parts]
        return parts
    if "/" in text:
        return [p for p in text.split("/") if p]
    return [text] if not _REPORT_SPLIT_RE.search(text) else parts

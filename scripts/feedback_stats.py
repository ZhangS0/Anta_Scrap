"""feedback 日志统计（只读）：按日/类别/身份/报表汇总，列 issue，识别服务端挂起区间。

反馈由 MCP submit_feedback 写入 feedback/YYYY-MM-DD.jsonl（每行一条 JSON）。此前回答
「上周生成了多少张报表」这类问题只能临时手写脚本，口径每次都不一样；本脚本把口径固化，
归一规则与服务端共用 anta_scrap/feedback_rules.py。

用法（项目根目录）：
  python scripts/feedback_stats.py                                   # 全部，按日
  python scripts/feedback_stats.py --since 2026-10-19 --until 2026-12-03
  python scripts/feedback_stats.py --by day,report --top 15
  python scripts/feedback_stats.py --issues --outages               # issue 清单 + 服务端挂起识别
  python scripts/feedback_stats.py --json > stats.json

口径：
  - 一条记录 = 一行。skill_call 里标题含 导出/采集/重跑/取数 等记「导出」类动作，含 查询/探查 记「查询」，
    其余记「其他」。「导出」是「报表生成」的近似：批量导出一条算一次，不等于落盘文件数。
  - 去重：同一身份 10 秒内 category+title+body+context 完全相同只算一条（默认开，--no-dedup 关闭）。
    服务端不丢任何一条，去重只在这里做。
  - 日期按文件名（写入日）。带 event_date 的记录在「事件日」口径下另算（--by event-day）。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = PROJECT_ROOT / "feedback"
REFS_DIR = PROJECT_ROOT / ".claude" / "skills" / "anta-bi" / "references"

sys.path.insert(0, str(PROJECT_ROOT))
from anta_scrap import feedback_rules as fb  # noqa: E402

CATEGORIES = fb.FEEDBACK_CATEGORIES
_EXPORT_RE = re.compile(r"导出|export|采集|重跑|取数成功|采集完成|执行完成|交付成功")
_QUERY_RE = re.compile(r"查询|探查")
_REPORT_PREFIX_RE = re.compile(r"^[a-z][a-z0-9_]+\s")
# 服务端挂起的使用端描述（各 agent 写法不一，按关键症状识别）
_OUTAGE_RE = re.compile(
    r"Empty reply|RemoteDisconnected|RemoteProtocolError|HTTP_CODE\s*=\s*000|curl\s*\(52\)|curl\s*52"
    r"|无响应|空响应|空应答|应用层挂起|HTTP 层|Server disconnected|服务端.{0,6}(宕机|故障|挂起)",
    re.I,
)


# ---------- 读取 ----------

def known_report_keys() -> set:
    if not REFS_DIR.is_dir():
        return set()
    return {p.stem for p in REFS_DIR.glob("*.md") if p.stem != "metrics-glossary"}


def parse_ts(value) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def load(feedback_dir: Path, since: str, until: str) -> tuple[list, list]:
    """返回 (记录列表, 坏行列表)。每条附加 _day/_ctx/_user 三个内部字段。"""
    recs, bad = [], []
    for path in sorted(feedback_dir.glob("*.jsonl")):
        day = path.stem
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            continue
        if (since and day < since) or (until and day > until):
            continue
        with path.open(encoding="utf-8") as f:
            for ln, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    bad.append(f"{day}.jsonl:{ln}")
                    continue
                if not isinstance(rec, dict):
                    bad.append(f"{day}.jsonl:{ln}")
                    continue
                ctx = rec.get("context") if isinstance(rec.get("context"), dict) else {}
                rec["_day"], rec["_ctx"], rec["_user"] = day, ctx, str(rec.get("username", ""))
                recs.append(rec)
    return recs, bad


def dedup(recs: list, window: float = 10.0) -> tuple[list, int]:
    """同一身份 window 秒内 category+title+body+context 完全相同 → 只留第一条。"""
    seen: dict[tuple, float] = {}
    out, dropped = [], 0
    for r in recs:
        ts = parse_ts(r.get("ts"))
        key = (
            r["_user"], r.get("category"), r.get("title"), r.get("body"),
            json.dumps(r["_ctx"], sort_keys=True, ensure_ascii=False),
        )
        last = seen.get(key)
        if ts is not None and last is not None and (ts - last).total_seconds() <= window:
            dropped += 1
            continue
        if ts is not None:
            seen[key] = ts
        out.append(r)
    return out, dropped


# ---------- 口径 ----------

def action_of(rec: dict) -> str:
    """skill_call 的动作分类：export / query / other；非 skill_call 为空串。"""
    if rec.get("category") != "skill_call":
        return ""
    title = rec.get("title") or ""
    if _EXPORT_RE.search(title):
        return "export"
    if _QUERY_RE.search(title):
        return "query"
    # 「retail_daily_kolon 品牌级月累 10.1-10.14」这类只写报表+窗口、不带动作词的成功条目
    if _REPORT_PREFIX_RE.match(title) and fb.normalize_status(rec["_ctx"].get("status"))[0] == "ok":
        return "export"
    return "other"


def status_of(rec: dict):
    return fb.normalize_status(rec["_ctx"].get("status"))[0]


def reports_of(rec: dict, known: set) -> list:
    return fb.split_reports(rec["_ctx"].get("report"), known)


def event_day(rec: dict) -> str:
    return fb.event_date(rec["_ctx"]) or rec["_day"]


# ---------- 输出 ----------

def _width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _pad(s: str, n: int) -> str:
    s = str(s)
    return s + " " * max(0, n - _width(s))


def table(headers: list, rows: list, align_right: set = frozenset()) -> str:
    """等宽文本表：中文按 2 列计宽；align_right 里的列右对齐（数字列）。"""
    widths = [_width(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], _width(str(cell)))

    def fmt(cells) -> str:
        out = []
        for i, cell in enumerate(cells):
            s = str(cell)
            out.append(" " * (widths[i] - _width(s)) + s if i in align_right else _pad(s, widths[i]))
        return "  ".join(out).rstrip()

    return "\n".join([fmt(headers), "  ".join("-" * w for w in widths), *[fmt(row) for row in rows]])


def summarize(recs: list, known: set) -> dict:
    days = sorted({r["_day"] for r in recs})
    users = Counter(r["_user"] for r in recs)
    cat = Counter(r.get("category") for r in recs)
    act = Counter(action_of(r) for r in recs)
    status = Counter((status_of(r) or "（未填）") for r in recs)
    raw_status = Counter(str(r["_ctx"].get("status")) for r in recs if "status" in r["_ctx"])

    per_day = []
    for d in days:
        rs = [r for r in recs if r["_day"] == d]
        c = Counter(r.get("category") for r in rs)
        a = Counter(action_of(r) for r in rs)
        per_day.append({
            "day": d, "total": len(rs), **{k: c.get(k, 0) for k in CATEGORIES},
            "export": a.get("export", 0), "query": a.get("query", 0),
            "users": len({r["_user"] for r in rs}),
        })
    per_user = []
    for u, n in users.most_common():
        rs = [r for r in recs if r["_user"] == u]
        a = Counter(action_of(r) for r in rs)
        c = Counter(r.get("category") for r in rs)
        per_user.append({
            "user": u, "employee_id": fb.looks_like_employee_id(u), "total": n,
            "export": a.get("export", 0), "query": a.get("query", 0), "issue": c.get("issue", 0),
            "days": len({r["_day"] for r in rs}),
        })
    rep_cnt, rep_exp, rep_no_ctx = Counter(), Counter(), 0
    for r in recs:
        reps = reports_of(r, known)
        if not reps and r.get("category") == "skill_call":
            rep_no_ctx += 1
        for k in reps:
            rep_cnt[k] += 1
            if action_of(r) == "export":
                rep_exp[k] += 1
    per_report = [
        {"report": k, "mentions": n, "export": rep_exp.get(k, 0), "has_guide": k in known}
        for k, n in rep_cnt.most_common()
    ]
    return {
        "days": len(days), "range": [days[0], days[-1]] if days else [],
        "total": len(recs), "categories": {k: cat.get(k, 0) for k in CATEGORIES},
        "actions": {k: act.get(k, 0) for k in ("export", "query", "other")},
        "users": len(users), "users_employee_id": sum(1 for u in users if fb.looks_like_employee_id(u)),
        "status": dict(status), "status_raw": dict(raw_status.most_common(12)),
        "per_day": per_day, "per_user": per_user, "per_report": per_report,
        "skill_call_without_report": rep_no_ctx,
        "guides_total": len(known),
    }


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="feedback_stats", description="feedback 日志统计（只读）")
    p.add_argument("--dir", default=str(DEFAULT_DIR), help="feedback 目录（默认项目 feedback/）")
    p.add_argument("--since", help="起始日期 YYYY-MM-DD（含，按文件名）")
    p.add_argument("--until", help="结束日期 YYYY-MM-DD（含，按文件名）")
    p.add_argument("--by", default="day", help="逗号分隔：day,event-day,category,user,report,status（默认 day）")
    p.add_argument("--top", type=int, default=20, help="身份/报表榜条数（默认 20）")
    p.add_argument("--issues", action="store_true", help="列出 issue")
    p.add_argument("--outages", action="store_true", help="识别服务端挂起相关的记录")
    p.add_argument("--no-dedup", action="store_true", help="不去重")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = p.parse_args(argv)

    feedback_dir = Path(args.dir)
    if not feedback_dir.is_dir():
        print(f"feedback 目录不存在: {feedback_dir}", file=sys.stderr)
        return 2
    recs, bad = load(feedback_dir, args.since, args.until)
    dropped = 0
    if not args.no_dedup:
        recs, dropped = dedup(recs)
    known = known_report_keys()
    s = summarize(recs, known)

    issues = [
        {"day": r["_day"], "event_day": event_day(r), "user": r["_user"], "status": status_of(r) or "",
         "title": r.get("title", ""), "body": (r.get("body") or "")[:160]}
        for r in recs if r.get("category") == "issue"
    ]
    outages = [
        {"day": r["_day"], "event_day": event_day(r), "user": r["_user"], "category": r.get("category"),
         "title": r.get("title", "")}
        for r in recs
        if _OUTAGE_RE.search((r.get("title") or "") + " " + (r.get("body") or "")) and action_of(r) != "export"
    ]
    outage_users = {o["user"] for o in outages}

    if args.json:
        s["issues"] = issues
        s["outages"] = outages
        s["bad_lines"] = bad
        s["dedup_dropped"] = dropped
        s["since"], s["until"] = args.since, args.until
        print(json.dumps(s, ensure_ascii=False, indent=2))
        return 0

    by = {b.strip() for b in args.by.split(",") if b.strip()}
    c, a = s["categories"], s["actions"]
    print(f"范围 {s['range'][0] if s['range'] else '-'} ~ {s['range'][1] if s['range'] else '-'}："
          f"{s['days']} 天 {s['total']} 条（去重丢弃 {dropped}；坏行 {len(bad)}）")
    print(f"类别：skill_call {c['skill_call']} / report_note {c['report_note']} / field_note {c['field_note']} / issue {c['issue']}")
    print(f"skill_call 动作：导出 {a['export']} / 查询 {a['query']} / 其他 {a['other']}"
          f"（{s['skill_call_without_report']} 条未带 report）")
    print(f"上报身份 {s['users']} 个（工号 {s['users_employee_id']}，非工号 {s['users'] - s['users_employee_id']}）")
    print()

    if "day" in by:
        print("按日（写入日）")
        print(table(["日期", "总", "导出", "查询", "skill_call", "report_note", "field_note", "issue", "身份"],
                    [[d["day"], d["total"], d["export"], d["query"], d["skill_call"], d["report_note"],
                      d["field_note"], d["issue"], d["users"]] for d in s["per_day"]],
                    align_right={1, 2, 3, 4, 5, 6, 7, 8}))
        print()
    if "event-day" in by:
        cnt = Counter(event_day(r) for r in recs)
        print("按事件日（event_date 优先，缺省用写入日）")
        print(table(["事件日", "条数"], sorted(cnt.items()), align_right={1}))
        print()
    if "category" in by:
        print("按类别 × 状态")
        rows = []
        for k in CATEGORIES:
            rs = [r for r in recs if r.get("category") == k]
            st = Counter(status_of(r) or "未填" for r in rs)
            rows.append([k, len(rs), st.get("ok", 0), st.get("partial", 0), st.get("failed", 0),
                         st.get("blocked", 0), st.get("recovered", 0), st.get("未填", 0)])
        print(table(["类别", "总", "ok", "partial", "failed", "blocked", "recovered", "未填"], rows,
                    align_right={1, 2, 3, 4, 5, 6, 7}))
        print()
    if "user" in by:
        print(f"按身份（前 {args.top}）")
        print(table(["身份", "条数", "导出", "查询", "issue", "活跃天"],
                    [[u["user"], u["total"], u["export"], u["query"], u["issue"], u["days"]]
                     for u in s["per_user"][:args.top]], align_right={1, 2, 3, 4, 5}))
        print()
    if "report" in by:
        print(f"按报表（前 {args.top}；指引共 {s['guides_total']} 份）")
        print(table(["报表 key", "提及", "导出", "有指引"],
                    [[r["report"], r["mentions"], r["export"], "是" if r["has_guide"] else "否"]
                     for r in s["per_report"][:args.top]], align_right={1, 2}))
        print()
    if "status" in by:
        print("status 分布（归一后）与原始写法")
        print(table(["status", "条数"], sorted(s["status"].items(), key=lambda kv: -kv[1]), align_right={1}))
        print("原始写法：", "、".join(f"{k}×{v}" for k, v in s["status_raw"].items()))
        print()
    if args.issues:
        print(f"issue（{len(issues)} 条）")
        for i in issues:
            title = i["title"] if len(i["title"]) <= 58 else i["title"][:57] + "…"
            print(f"  {i['day']} {i['event_day'] if i['event_day'] != i['day'] else '         '} "
                  f"{i['user']:<14} {i['status'] or '-':<9} {title}")
        print()
    if args.outages:
        print(f"服务端挂起相关记录（{len(outages)} 条，{len(outage_users)} 个身份）")
        for o in outages:
            print(f"  {o['day']} {o['user']:<14} [{o['category']}] {o['title'][:70]}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())

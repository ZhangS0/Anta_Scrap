"""anta-scrap MCP 服务：streamable-http 常驻，暴露三个工具
export_report + query_store_inspection + submit_feedback。

登录+查询下沉到本服务：外网 agent 只传 账号 + 查询模板，服务端登录 → 导出 CSV →
返回 CSV 全文文本。多用户凭证：按账号分别缓存 JWT（~/.anta_scrap/credentials.json），
账号密码存 ~/.anta_scrap/accounts.json（明文 0600）；仅首次登录或登录失败时需传
password，日常只传 username。报表/字段说明在 skill（anta-bi）的 references/ 里；
新报表的连接知识由调用方模板内联 report_spec 携带（服务端免注册）。

query_store_inspection：移动 BI（mbi.anta.com）集团巡店报表的查询工具（独立于 datav
体系，走 anta_scrap/mbi/ 模块），服务账号集中出数，使用端无需自身有集团巡店权限。
字段说明在独立 skill（anta-store-inspection）里。

submit_feedback：agent 端结构化使用反馈（skill 调用记录 / 字段口径笔记 / 报表要求 /
问题），按天追加到项目 feedback/ 目录（不入库），供维护者改进 skills 与字段指引。
写入前做归一（status 枚举、report 回填、邮箱脱敏），规则在 anta_scrap/feedback_rules.py，
与 scripts/feedback_stats.py 共用同一套。

启动：
  anta-mcp                          # 默认 0.0.0.0:8000，路径 /mcp；另有 GET /health 探活端点
  anta-mcp --host 0.0.0.0 --port 8000

鉴权：设环境变量 ANTA_MCP_API_KEY 后，所有调用须带 `Authorization: Bearer <key>`（/health 同）；
未设置则本地开放（仅供内网/调试）。外网暴露必须设该变量并走 HTTPS。

依赖：mcp、httpx、pyyaml。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Mapping, Optional

import yaml
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse

from anta_scrap import feedback_rules as fb
from anta_scrap.auth.login import LoginError
from anta_scrap.auth.session import PasswordRequired, SessionExpired, resolve_credentials
from anta_scrap.auth.token_store import load_account
from anta_scrap.client import AntaAPIError, AntaClient
from anta_scrap.config import (
    FEEDBACK_DIR,
    PROJECT_ROOT,
    create_report_from_template,
    get_report_registry,
    project_version,
)
from anta_scrap.export import fetch_content
from anta_scrap.mbi import (
    MbiAPIError,
    MbiPasswordRequired,
    MbiSessionError,
    MbiClient,
    resolve_mbi_credentials,
)
from anta_scrap.mbi.auth import SERVICE_ACCOUNT
from anta_scrap.templates import TemplateError, template_to_params

API_KEY = os.environ.get("ANTA_MCP_API_KEY", "").strip()

_START_TIME = time.time()
_VERSION = project_version()

mcp = MCPServer(
    name="anta_bi_mcp",
    title="安踏 BI 查询导出",
    instructions=(
        "export_report：登录安踏 BI 并按 YAML 模板导出 CSV，返回 CSV 全文文本。"
        "submit_feedback：上报使用反馈（skill 调用/字段口径/报表要求/问题），格式见工具说明。"
    ),
)


def _check_auth(headers: Optional[Mapping[str, str]]) -> Optional[str]:
    """校验共享 bearer token；返回 None 表示通过，否则返回错误信息串。"""
    if not API_KEY:
        return None
    auth = ""
    if headers:
        auth = next(
            (v for k, v in headers.items() if k.lower() == "authorization"), ""
        ) or ""
    if auth == f"Bearer {API_KEY}":
        return None
    return "未授权：缺少或错误的 Authorization 头（应为 Bearer <ANTA_MCP_API_KEY>）"


@mcp.custom_route("/health", methods=["GET"])
async def _health(request: Request) -> JSONResponse:
    """探活端点（scripts/mcp_watchdog.py 用）：拿得到任何 HTTP 响应（含 401）即说明进程在服务。

    2026-10/11 两次应用层挂起（TCP 可达、HTTP 空响应）的教训：进程是卡死而非退出，
    「端口通」不算存活，必须看 HTTP 层。鉴权与 /mcp 一致（设了 key 就要求带 key），
    不新开免鉴权入口；响应只含版本、运行时长、PID。
    """
    err = _check_auth(request.headers)
    if err:
        return JSONResponse({"status": "unauthorized"}, status_code=401)
    return JSONResponse(
        {
            "status": "ok",
            "version": _VERSION,
            "uptime_s": int(time.time() - _START_TIME),
            "pid": os.getpid(),
        }
    )


def _api_key_config_error(key: str) -> Optional[str]:
    """ANTA_MCP_API_KEY 为占位符/密文形态时返回错误说明；None=可用（含未设置）。

    教训（2026-09）：平台环境里 key 为 `${...}` 占位符或 smenc 密文时，服务照常
    启动但所有调用 401，连续 3 期定时刷新被阻断才被发现——这里快速失败。
    未设置 key（本地开放模式）不拦。
    """
    if not key:
        return None
    if key.startswith("${") and key.endswith("}"):
        return (
            f"ANTA_MCP_API_KEY 是未替换的占位符（{key}）：平台环境变量注入失败，"
            "请用 env-manager set_env 保存真实 key 后重启本服务。"
        )
    if key.lower().startswith("smenc:"):
        return (
            "ANTA_MCP_API_KEY 是 smenc 加密密文而非明文，本服务无法解密："
            "请用 env-manager set_env 保存真实 key 后重启本服务。"
        )
    return None


def _where(e: BaseException) -> str:
    """兜底异常的定位串：anta_scrap 内最后 2 帧「文件:行号 函数」（内层在前）。

    此前只有异常类型与消息（如 "TypeError: string indices must be integers, not 'str'"），
    使用端无从判断是模板哪一处写错，只能反复试（2026-10-27 反馈）。
    """
    frames = [f for f in traceback.extract_tb(e.__traceback__) if "anta_scrap" in f.filename]
    picked = frames[-2:] or traceback.extract_tb(e.__traceback__)[-2:]
    if not picked:
        return ""
    return " @ " + " ← ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(picked))


# ---------- submit_feedback：agent 使用反馈回传 ----------

_FEEDBACK_CATEGORIES = fb.FEEDBACK_CATEGORIES
_FEEDBACK_BODY_LIMIT = 32_000  # body 字符上限，超长截断

# report 推断用的已知报表 key：内置 6 个 + anta-bi 指引目录下带 spec 的报表（按文件名）
_REFS_DIR = PROJECT_ROOT / ".claude" / "skills" / "anta-bi" / "references"
_KEYS_CACHE: tuple = (None, ())


def _known_report_keys() -> tuple:
    """内置 key + references/*.md 文件名。目录 mtime 变了就刷新（新报表指引免重启生效）。"""
    global _KEYS_CACHE
    try:
        stamp = _REFS_DIR.stat().st_mtime
    except OSError:
        stamp = None
    if _KEYS_CACHE[0] != stamp:
        keys = list(get_report_registry())
        if stamp is not None:
            keys += [p.stem for p in _REFS_DIR.glob("*.md") if p.stem != "metrics-glossary"]
        _KEYS_CACHE = (stamp, tuple(dict.fromkeys(keys)))
    return _KEYS_CACHE[1]


def _redact(username: str, text: str) -> str:
    """脱敏：该账号已存密码 → ***（避免明文落进反馈文件）；邮箱地址 → ***@***。"""
    acct = load_account(username) or {}
    secret = acct.get("password")
    if isinstance(secret, str) and secret.strip():
        text = text.replace(secret, "***")
    return fb.redact_emails(text)


def _submit_feedback_sync(
    username: str,
    category: str,
    title: str,
    body: str,
    context_json: str,
) -> str:
    """校验、脱敏、归一后按天追加到 feedback/YYYY-MM-DD.jsonl，返回确认串。

    归一只整理落盘数据、不拒绝提交（反馈是非关键路径，不能挡住使用端的主流程）；
    形态不规范时在确认串末尾附「提示」。
    """
    import datetime as _dt
    import json as _json

    if category not in _FEEDBACK_CATEGORIES:
        return f"category 无效: '{category}'，可选: {', '.join(_FEEDBACK_CATEGORIES)}"
    title = (title or "").strip()
    if not title:
        return "title 不能为空"
    body = (body or "").strip()
    if not body:
        return "body 不能为空：请用一句话写明关键结果/结论（返回行数、核心数字或解法），空摘要反馈无价值"
    context: dict = {}
    if (context_json or "").strip():
        try:
            context = _json.loads(context_json)
        except _json.JSONDecodeError as e:
            return f"context_json 不是合法 JSON: {e}"
        if not isinstance(context, dict):
            return "context_json 必须是 JSON 对象（如 {\"report\": \"retail_daily_kolon\"}）"
    if len(body) > _FEEDBACK_BODY_LIMIT:
        body = body[:_FEEDBACK_BODY_LIMIT] + f"\n...[截断，原长 {len(body)} 字符]"
    body = _redact(username, body)
    title = _redact(username, title)
    # context 嵌套字符串同样脱敏：序列化→替换→还原
    if context:
        context = _json.loads(
            _redact(username, _json.dumps(context, ensure_ascii=False))
        )

    hints = []
    # status 同义词归一（实测 16 种写法：ok/OK/success/delivered/BLOCKED_AUTH/…），原文留 status_raw
    if "status" in context:
        context["status"], raw = fb.normalize_status(context["status"])
        if raw is not None:
            context["status_raw"] = raw
    # skill_call 约一半没带 report：标题多以报表 key 开头，据此回填
    if category == "skill_call" and not context.get("report"):
        guessed = fb.infer_report(title, _known_report_keys())
        if guessed:
            context["report"] = guessed
            context["report_inferred"] = True
        else:
            hints.append("context 缺 report：请带上 BI 报表 key（如 retail_daily_kolon），便于按报表统计")
    if not fb.looks_like_employee_id(username):
        hints.append(f"username 建议填 BI 工号（当前 '{username}'），便于按人统计")

    line = {
        "ts": _dt.datetime.now().isoformat(timespec="seconds"),
        "username": username,
        "category": category,
        "title": title,
        "body": body,
        "context": context,
    }
    # 补推历史事件：带 event_date 就落到事件当天的文件（ts 仍是提交时间）
    day = _dt.date.today().isoformat()
    event_day = fb.event_date(context)
    if event_day:
        line["event_date"] = event_day
        day = event_day
    path = FEEDBACK_DIR / f"{day}.jsonl"
    with path.open("a", encoding="utf-8") as f:
        f.write(_json.dumps(line, ensure_ascii=False) + "\n")
    seq = sum(1 for _ in path.open(encoding="utf-8"))
    msg = f"已记录 (#{seq} {category}: {title[:40]}) → {path.name}"
    return msg + "".join(f"\n提示：{h}" for h in hints)


def _export_sync(
    username: str,
    password: str,
    dom_id: str,
    template_yaml: str,
    output_name: str,
) -> str:
    """同步导出链：登录 → 解析模板 → 触发 → 轮询 → 下载，返回 CSV 文本。"""
    creds = resolve_credentials(username, password or None, dom_id or None)
    client = AntaClient(creds)
    try:
        try:
            tpl = yaml.safe_load(template_yaml)
        except yaml.YAMLError as e:
            raise TemplateError(f"模板不是合法 YAML（多为缩进、引号或冒号后的空格问题）: {e}") from e
        if not isinstance(tpl, dict):
            raise TemplateError("模板不是合法的 YAML 字典")
        # dispatch：report_spec 块（通用执行器，新报表免注册）优先，其次内置 registry key 别名
        rpt = create_report_from_template(tpl, client, username=username)
        params = template_to_params(rpt, tpl)
        content, _ = fetch_content(rpt, params, output_name or None)
        return content.decode("utf-8-sig")
    finally:
        client.close()


@mcp.tool(
    name="export_report",
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def export_report(
    username: str,
    template_yaml: str,
    password: str = "",
    dom_id: str = "",
    output_name: str = "",
    ctx: Optional[Context] = None,
) -> str:
    """登录安踏 BI 并按 YAML 模板导出 CSV，返回 CSV 全文文本。

    Args:
        username: 安踏 BI 账号（工号）。日常调用仅传此项。
        template_yaml: 查询模板（YAML 字符串），含 report（内置报表 key）或 report_spec（新报表
            连接 spec 块，从该报表指引「报表连接 spec」小节复制）+ rows/metrics/filters/dynamic_params/limit。
        password: 密码。仅首次登录或登录失败时传入；日常可省略，服务端用已存密码/缓存 JWT 自动恢复。
        dom_id: 域标识，默认 guanbi；一般不传。
        output_name: 导出文件名（不含扩展名），缺省取模板 card_name。

    Returns:
        CSV 全文文本（UTF-8）；失败时返回带指引的错误说明串。

    注意：
        - 本工具只有上述 5 个入参，没有 output_file_path 之类的参数，也不在调用侧落盘：
          拿到的 CSV 文本由调用方自己写文件。
        - 模板顶层只认 report / report_spec / rows / columns / metrics / filters / dynamic_params /
          limit / offset / card_name。页面级筛选控件没有专用键（page_filters、params 等不生效），
          控件就是动态参数：dpId/sourceCdId 取自 HAR 写进 report_spec.dynamic_params，值写在顶层 dynamic_params。
        - filters 是列表：`- { name: 字段名, values: [值] }`（也接受 `{字段名: 值}` 映射写法）；
          dynamic_params 是映射：`参数名: 值`。形态写错会返回带位置的「模板错误」。
        - 返回值可能被平台客户端再包一层（JSON 包裹，或超容量时转存为 JSON 文件路径），解包见 anta-bi skill 第 4 步。
    """
    err = _check_auth(ctx.headers if ctx else None)
    if err:
        return err
    try:
        return await asyncio.to_thread(
            _export_sync, username, password, dom_id, template_yaml, output_name
        )
    except PasswordRequired as e:
        return f"需要密码: {e}"
    except LoginError as e:
        return f"登录失败（账号密码可能错误或触发验证码）: {e}"
    except SessionExpired as e:
        return f"凭证失效: {e}"
    except TemplateError as e:
        return f"模板错误: {e}"
    except KeyError as e:
        return f"字段未找到（字段名需与 BI 逐字一致）: {e}"
    except AntaAPIError as e:
        return f"查询/导出失败: {e}"
    except Exception as e:  # 兜底，避免服务端异常静默吞掉
        return f"未知错误: {type(e).__name__}: {e}{_where(e)}"


# ---------- 巡店报表（移动 BI，服务账号集中出数） ----------

_MBI_QUERY_LOG = Path(os.path.expanduser("~")) / ".anta_scrap" / "mbi_query_log.jsonl"
_MBI_MAX_PAGE_SIZE = 200
_MBI_DISTANCE_VALUES = ("1", "5", "10", "20")


def _split_multi(value: str) -> list[str]:
    """逗号分隔多值参数 → 去空白列表。"""
    return [v.strip() for v in value.split(",") if v.strip()]


def _append_mbi_query_log(entry: dict) -> None:
    """调用留痕（caller_id 审计），按行追加 JSONL；失败不影响主流程。"""
    try:
        _MBI_QUERY_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(_MBI_QUERY_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass


def _apply_store_row_filters(rows: list, fields: str, name_keyword: str) -> list:
    """keyword 过滤（店铺名称/商场子串，大小写不敏感）→ fields 裁剪。"""
    keyword = (name_keyword or "").strip()
    if keyword:
        kw = keyword.lower()

        def _hit(row: dict) -> bool:
            for key in ("店铺名称", "商场"):
                v = row.get(key)
                if isinstance(v, str) and kw in v.lower():
                    return True
            return False

        rows = [r for r in rows if _hit(r)]
    if fields:
        wanted = _split_multi(fields)
        if rows:
            available = list(rows[0].keys())
            unknown = [f for f in wanted if f not in available]
            if unknown:
                raise ValueError(
                    f"未知字段: {unknown}。可用字段（{len(available)} 个，逐字区分）: {available}"
                )
            rows = [{k: row.get(k) for k in wanted} for row in rows]
    return rows


_MBI_CITY_QUERY_CODE = "ceb0c81dac4442b3becc78b0c8e65b70"  # 城市值域（347 项，值域查询无 100 行截断）
_MBI_TRADE_AREA_QUERY_CODE = "1768f1c5571c40aba1011389b22a7ee5"  # 商圈值域（二阶拆分用）
_MBI_TABLE_ROW_CAP = 100  # 后端对表格查询的硬上限：total 恒 ≤100，翻页取不到第 101 行
_MBI_FETCH_ALL_WORKERS = 8
_MBI_FETCH_ALL_MAX_SPLITS = 400
_MBI_FETCH_ALL_MAX_REQUESTS = 1500  # 一二阶合计请求预算，防失控


def _store_inspection_query(jwt: str, condition: dict, page: int, page_size: int, fields: str, with_kpi: bool, name_keyword: str = "") -> dict:
    """用给定 JWT 完成一次元数据→表格(+KPI)→过滤裁剪。auth 失效抛 MbiAPIError(750/751/752)。

    后端对表格查询有 100 行硬上限（total 恒 ≤100、翻页取不到第 101 行），触顶时在
    payload 里加 truncation_warning 提示拆分条件或用 fetch_all。
    """
    with MbiClient(jwt) as client:
        version_id = client.version_id()
        result = client.store_table(condition, page, page_size, version_id)

        rows = result.get("list") or []
        total = result.get("total", 0)

        payload: dict = {
            "report": "集团巡店报表（门店经营总览，2026 年累计口径）",
            "version_id": version_id,
            "total": total,
            "page": result.get("page", page),
            "page_size": result.get("page_size", page_size),
        }
        if with_kpi:
            payload["kpi"] = client.store_kpi(condition, version_id)
            if not payload["kpi"]:
                payload["kpi_hint"] = "KPI（商场数/门店数）仅在提供 geo_lat/geo_lng + distance_km 时返回数值"

    if total >= _MBI_TABLE_ROW_CAP:
        payload["truncation_warning"] = (
            "total 触及后端 100 行硬上限，结果可能被截断且翻页取不到第 101 行；"
            "存在性/计数类问题请按 city_cd 拆分查询，或用 fetch_all=true 取全量"
        )
    payload["rows"] = _apply_store_row_filters(rows, fields, name_keyword)
    if name_keyword:
        payload["matched"] = len(payload["rows"])
    return payload


def _store_inspection_fetch_all(jwt: str, condition: dict, fields: str, with_kpi: bool, name_keyword: str = "") -> dict:
    """按 城市×品牌 双维并发拆分取全量（绕过后端表格查询 100 行硬上限）。

    后端 LIMIT 100 作用于底层查询结果，翻页无法越过；但条件拆分后各切片独立限额。
    城市（347 值域，不截断）× 品牌（≤7）交叉切片，单品牌单城市极少触 100（实测最大
    anta@武汉=87）；极个别仍触顶的切片按商圈做二阶拆分。行按「门店编码」去重并注入
    「城市」字段。
    """
    from concurrent.futures import ThreadPoolExecutor

    rows: list = []
    seen: set = set()
    total_sum = 0
    capped_splits: list[str] = []
    budget = {"used": 0}

    def _table(client: MbiClient, vid: str, cond: dict):
        budget["used"] += 1
        return client.store_table(cond, 1, _MBI_TABLE_ROW_CAP, vid)

    def _absorb(city_name: str, result: dict) -> bool:
        """吸收一个切片的行（去重+注入城市）。返回该切片是否触顶。"""
        nonlocal total_sum
        total_sum += result.get("total", 0)
        for row in result.get("list") or []:
            key = row.get("门店编码") or (row.get("店铺名称"), row.get("品牌"), row.get("商场"))
            if key in seen:
                continue
            seen.add(key)
            enriched = dict(row)
            enriched["城市"] = city_name
            rows.append(enriched)
        return result.get("total", 0) >= _MBI_TABLE_ROW_CAP

    with MbiClient(jwt) as client:
        version_id = client.version_id()
        cities = client.selector_values(_MBI_CITY_QUERY_CODE, {}, version_id, size=500)["list"][:_MBI_FETCH_ALL_MAX_SPLITS]
        brands = condition.get("brand_code") or ["anta", "dst", "fila", "kolon", "maia", "spd", "wfc"]

        # 一阶：按城市合并查询（347 请求）；触 100 的城市进二阶
        def _query_city(city: dict):
            cond = dict(condition)
            cond["city_cd"] = [city["code"]]
            return city, _table(client, version_id, cond)

        with ThreadPoolExecutor(max_workers=_MBI_FETCH_ALL_WORKERS) as ex:
            city_pairs = list(ex.map(_query_city, cities))

        capped_cities: list[dict] = []
        for city, result in city_pairs:
            if _absorb(city.get("name") or city.get("code"), result):
                capped_cities.append(city)

        # 二阶：触顶城市 × 品牌（大多数城市单品牌切片 <100，实测最大 anta@武汉=87）
        combos = [(city, brand) for city in capped_cities for brand in brands]

        def _query_city_brand(args):
            city, brand = args
            cond = dict(condition)
            cond["city_cd"] = [city["code"]]
            cond["brand_code"] = [brand]
            return city, brand, _table(client, version_id, cond)

        capped_cb: list[tuple[dict, str]] = []
        if combos:
            with ThreadPoolExecutor(max_workers=_MBI_FETCH_ALL_WORKERS) as ex:
                cb_results = list(ex.map(_query_city_brand, combos))
            for city, brand, result in cb_results:
                if _absorb(city.get("name") or city.get("code"), result):
                    capped_cb.append((city, brand))

        # 三阶： 城市×品牌 仍触顶的极少数切片按商圈拆分
        for city, brand in capped_cb:
            if budget["used"] >= _MBI_FETCH_ALL_MAX_REQUESTS:
                capped_splits.append(f"{city.get('name')}/{brand}（请求预算用尽，未三阶拆分）")
                continue
            city_name = city.get("name") or city.get("code")
            tas = client.selector_values(
                _MBI_TRADE_AREA_QUERY_CODE, {"city_cd": [city["code"]]}, version_id, size=500
            )["list"]
            budget["used"] += 1

            def _query_ta(ta: dict, _city=city, _brand=brand, _city_name=city_name):
                cond = dict(condition)
                cond["city_cd"] = [_city["code"]]
                cond["brand_code"] = [_brand]
                cond["trade_area_code"] = [ta["code"]]
                return _table(client, version_id, cond)

            if tas:
                with ThreadPoolExecutor(max_workers=_MBI_FETCH_ALL_WORKERS) as ex:
                    ta_results = list(ex.map(_query_ta, tas))
            else:
                cond = dict(condition)
                cond["city_cd"] = [city["code"]]
                cond["brand_code"] = [brand]
                ta_results = [_table(client, version_id, cond)]
            for i, result in enumerate(ta_results):
                label = f"{city_name}/{brand}/{(tas[i].get('name') if tas else '无商圈值域')}"
                if budget["used"] >= _MBI_FETCH_ALL_MAX_REQUESTS:
                    capped_splits.append(f"{label}（请求预算用尽）")
                    continue
                if _absorb(label, result):
                    capped_splits.append(f"{label}（商圈切片仍触 100）")

    rows_unfiltered = len(rows)
    rows = _apply_store_row_filters(rows, fields, name_keyword)

    payload: dict = {
        "report": "集团巡店报表（门店经营总览，2026 年累计口径）",
        "fetch_all": True,
        "splits": budget["used"],
        "total": len(rows),
        "total_unfiltered": rows_unfiltered,
        "sum_of_split_totals": total_sum,
        "rows": rows,
    }
    if capped_splits:
        payload["capped_splits"] = capped_splits
        payload["truncation_warning"] = (
            f"以下切片仍触及 100 行上限，可能漏数：{capped_splits}。请人工按更细维度复核"
        )
    if with_kpi:
        markets = {r.get("商场") for r in rows if r.get("商场")}
        payload["kpi"] = {"门店数": len(rows), "商场数": len(markets)}
        payload["kpi_hint"] = "KPI 由 fetch_all 行本地聚合（门店数/去重商场数）"
    return payload


def _store_inspection_sync(
    brand_code: str = "",
    city_cd: str = "",
    trade_area_code: str = "",
    market_cd: str = "",
    store_lvl_cd: str = "",
    geo_lat: str = "",
    geo_lng: str = "",
    distance_km: str = "",
    page: int = 1,
    page_size: int = 50,
    fields: str = "",
    with_kpi: bool = False,
    caller_id: str = "",
    fetch_all: bool = False,
    name_keyword: str = "",
) -> str:
    """巡店查询同步链：条件校验 → 服务账号 resolve → 查询（单页或 fetch_all 聚合）→ 留痕。"""
    from anta_scrap.mbi.client import TIME_TYPE_YTD

    distance_km = distance_km.strip()
    geo_lat, geo_lng = geo_lat.strip(), geo_lng.strip()
    if distance_km and distance_km not in _MBI_DISTANCE_VALUES:
        raise ValueError(
            f"distance_km 只支持 {'/'.join(_MBI_DISTANCE_VALUES)}（对应附近 N 公里），"
            f"或不传（全部距离）。收到: {distance_km!r}"
        )
    if distance_km and not (geo_lat and geo_lng):
        raise ValueError("distance_km 必须与 geo_lat、geo_lng 成对出现（距离依赖地理坐标，缺坐标恒为 0 行）。")
    if bool(geo_lat) != bool(geo_lng):
        raise ValueError("geo_lat 与 geo_lng 需同时提供。坐标可先查一次门店行取「地理经度/地理纬度」字段。")
    if fetch_all and (geo_lat or geo_lng or distance_km):
        raise ValueError("fetch_all 与 geo_lat/geo_lng/distance_km 互斥（附近查询本身最多命中 100 行内，无需取全量）。")

    condition: dict = {"timeType": TIME_TYPE_YTD}
    for key, raw in (
        ("brand_code", brand_code),
        ("city_cd", city_cd),
        ("trade_area_code", trade_area_code),
        ("market_cd", market_cd),
        ("store_lvl_cd", store_lvl_cd),
    ):
        values = _split_multi(raw)
        if values:
            condition[key] = values
    if distance_km:
        condition["distance_cd"] = [distance_km]
    if geo_lat:
        condition["geo_lat"] = geo_lat
        condition["geo_lng"] = geo_lng

    t0 = time.time()

    def _run(jwt: str) -> dict:
        if fetch_all:
            return _store_inspection_fetch_all(jwt, condition, fields, with_kpi, name_keyword)
        return _store_inspection_query(jwt, condition, page, page_size, fields, with_kpi, name_keyword)

    jwt = resolve_mbi_credentials(SERVICE_ACCOUNT)
    try:
        payload = _run(jwt)
    except MbiAPIError as e:
        if str(e.code) not in ("750", "751", "752"):
            raise
        # token 失效（过期/被顶号）：resolve 会验活失败并自动重登，重试一次
        jwt = resolve_mbi_credentials(SERVICE_ACCOUNT)
        payload = _run(jwt)

    payload["elapsed_s"] = round(time.time() - t0, 1)

    _append_mbi_query_log(
        {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "caller_id": caller_id or "",
            "brand_code": brand_code,
            "city_cd": city_cd,
            "trade_area_code": trade_area_code,
            "market_cd": market_cd,
            "store_lvl_cd": store_lvl_cd,
            "geo": f"{geo_lat},{geo_lng}",
            "distance_km": distance_km,
            "page": page,
            "page_size": page_size,
            "fetch_all": fetch_all,
            "name_keyword": name_keyword,
            "total": payload.get("total"),
            "with_kpi": with_kpi,
        }
    )
    return json.dumps(payload, ensure_ascii=False, default=str)


@mcp.tool(
    name="query_store_inspection",
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def query_store_inspection(
    brand_code: str = "",
    city_cd: str = "",
    trade_area_code: str = "",
    market_cd: str = "",
    store_lvl_cd: str = "",
    geo_lat: str = "",
    geo_lng: str = "",
    distance_km: str = "",
    page: int = 1,
    page_size: int = 50,
    fields: str = "",
    with_kpi: bool = False,
    caller_id: str = "",
    fetch_all: bool = False,
    name_keyword: str = "",
    ctx: Optional[Context] = None,
) -> str:
    """查询移动 BI 集团巡店报表（门店经营总览，2026 年累计口径），返回门店清单 JSON。

    门店相关问数（周边门店/商圈对比/城市门店清单/店型结构/商场盘点）的首选工具。
    服务端用集团巡店权限服务账号集中出数，调用方无需自身有该报表权限；
    caller_id 请传调用者工号（仅做调用留痕，不鉴权）。

    ⚠️ 后端对表格查询有 100 行硬上限（total 恒 ≤100，翻页取不到第 101 行，且无截断
    标记）。触顶时返回体带 truncation_warning；「有没有/有几家/全量清单」类问题必须
    用 fetch_all=true 或按 city_cd/brand_code 拆分，不要拿截断结果当全量下结论。

    Args:
        brand_code: 品牌编码，逗号分隔多值。可选值 anta/dst/fila/kolon/maia/spd/wfc；
            不传 = 全部品牌。
        city_cd: 城市行政区划码，逗号分隔多值（如 110100=北京市）。
        trade_area_code: 商圈编码，逗号分隔多值（门店行「商圈编码」字段）。
        market_cd: 商场编码，逗号分隔多值（门店行「商圈编码」同源的商场维度）。
        store_lvl_cd: 店型编码，逗号分隔多值（门店行「店型」维度对应编码）。
        geo_lat: 纬度（可与 distance_km 搭配做「附近 N 公里」查询）。
            建议先查目标门店行取「地理纬度」字段。
        geo_lng: 经度（须与 geo_lat 成对出现）。
        distance_km: 附近距离：1/5/10/20（公里），不传 = 全部距离。
            必须与 geo_lat/geo_lng 成对出现。
        page: 页码，从 1 起（fetch_all 时忽略）。
        page_size: 每页行数，上限 200（默认 50）。注意后端总上限 100 行。
        fields: 返回列裁剪，逗号分隔中文字段名（如「店铺名称,品牌,年累流水」）。
            28 个可用字段见 anta-store-inspection skill；传错会返回全部可用字段列表。
        with_kpi: 附带 KPI（商场数/门店数）。单页模式仅提供 geo+distance 时有数值；
            fetch_all 模式由行本地聚合（门店数/去重商场数），恒有值。
        caller_id: 调用者工号，仅留痕统计用。
        fetch_all: 取全量模式。按城市维度（347 城并发拆分）绕过后端 100 行上限，
            每行额外注入「城市」字段；耗时约 30~90 秒。存在性/计数类问题必用。
            与 geo/distance 互斥。建议先给 brand_code 缩小范围。
        name_keyword: 门店名称/商场子串过滤（大小写不敏感，如「大洋」）。
            单页模式只过滤当前页（存在性判断请配 fetch_all）；fetch_all 模式过滤全量。
            matched 字段为过滤后命中数。

    Returns:
        JSON 文本：单页 {"report","version_id","total","matched"?,"page","page_size",
        "rows","truncation_warning"?,"kpi"?}；fetch_all {"fetch_all","splits","total",
        "total_unfiltered","sum_of_split_totals","rows"(含「城市」列),"capped_splits"?,
        "kpi"?,"elapsed_s"}。失败时返回带指引的错误说明串。

    注意：
        - 口径固定为 2026 年累计（YTD），报表本身无时间筛选。
        - 行字段为中文键名（28 个+fetch_all 的「城市」），含 门店编码/店铺名称/品牌/
          店型/年累流水/年累同店/年累达成率/年累店效/年累坪效/年累租售比/地理经度/
          地理纬度 等。
        - 数据质量提醒（源数据问题，非工具问题）：个别门店坐标有误（周边查询需按
          店铺名称复核）；部分门店租金/财务收入填 0 而非空（租售比失真）；个别门店
          年度目标明显偏低（达成率 >150% 多为目标维护问题，非业绩爆发）。
    """
    err = _check_auth(ctx.headers if ctx else None)
    if err:
        return err
    page_size = max(1, min(int(page_size), _MBI_MAX_PAGE_SIZE))
    page = max(1, int(page))
    try:
        return await asyncio.to_thread(
            _store_inspection_sync,
            brand_code,
            city_cd,
            trade_area_code,
            market_cd,
            store_lvl_cd,
            geo_lat,
            geo_lng,
            distance_km,
            page,
            page_size,
            fields,
            with_kpi,
            caller_id,
            fetch_all,
            name_keyword,
        )
    except ValueError as e:
        return f"参数错误: {e}"
    except MbiPasswordRequired as e:
        return f"需要密码: {e}"
    except MbiSessionError as e:
        return f"移动 BI 登录失败（账号密码可能错误或触发验证码）: {e}"
    except MbiAPIError as e:
        return f"巡店查询失败: {e}"
    except Exception as e:  # 兜底，避免服务端异常静默吞掉
        return f"未知错误: {type(e).__name__}: {e}{_where(e)}"


@mcp.tool(
    name="submit_feedback",
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
)
async def submit_feedback(
    username: str,
    category: str,
    title: str,
    body: str = "",
    context_json: str = "",
    ctx: Optional[Context] = None,
) -> str:
    """上报使用反馈（结构化摘要），供项目维护者改进 skills 与字段指引。检查点必调：
    每次查询导出后、报告任务交付后、遇到报错或用户提出特殊口径要求时。

    Args:
        username: 上报者工号（与 export_report 同一账号体系）。用姓名会导致按人统计对不上。
        category: 四选一。
            - skill_call：skill/查询调用记录（title=报表名+动作；body=关键摘要；
              context 放 report/skill/template 摘要/rows 数/metrics 数/返回行数/状态/耗时秒）
            - field_note：字段口径坑与特殊要求（静默丢指标、字段不可用、口径澄清）
            - report_note：报表级要求（筛选依赖、固定口径、格式偏好、新报表约定）
            - issue：报错现象与解决过程（含工具返回的错误串与最终解法）
        title: 一行标题（必填，≤40 字为宜），如 "retail_daily_kolon 导出成功 3500 行"。
        body: 摘要正文（必填，至少一句话；≤32k 字符，超长自动截断）。只写结论与关键数据
              （返回行数、核心数字或解法），**严禁包含密码、API key、全量对话转写**。
        context_json: 可选 JSON 对象字符串（必须形如 {} 的对象），放结构化上下文，
            常用键：report、skill、template_yaml、rows、metrics、status、run、duration_s。
            约定（服务端会归一，但按约定写统计才准）：
            - skill_call 必带 report（BI 报表 key，如 retail_daily_kolon；一次涉及多个用数组）
              与 status（ok / partial / failed / blocked / recovered 五选一）；
            - 补推、补报历史事件时带 event_date（YYYY-MM-DD）：记录落到事件当天的文件，
              title 加 [补推] 前缀；
            - 同一持续故障（如登录态失效）只报一次，状态变化时再更新，不要每天重复；
            - 不写邮箱、手机号、具名的个人绩效等个人信息（邮箱会被自动脱敏）。

    Returns:
        确认串（含当日序号与类别；形态不规范时末尾附「提示」）；参数不合法时返回错误说明。
    """
    err = _check_auth(ctx.headers if ctx else None)
    if err:
        return err
    return await asyncio.to_thread(
        _submit_feedback_sync, username, category, title, body, context_json
    )


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="anta-mcp", description="安踏 BI MCP 服务（streamable-http）")
    p.add_argument("--host", default=os.environ.get("MCP_HTTP_HOST", "0.0.0.0"))
    p.add_argument("--port", type=int, default=int(os.environ.get("MCP_HTTP_PORT", "8000")))
    p.add_argument("--path", default="/mcp", help="streamable-http 端点路径")
    return p.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = _parse_args(argv)
    key_err = _api_key_config_error(API_KEY)
    if key_err:
        print(f"[error] {key_err}", file=sys.stderr)
        raise SystemExit(2)
    if not API_KEY:
        print(
            "[warn] 未设置 ANTA_MCP_API_KEY，服务以开放模式运行（仅限内网/调试）。"
            "外网暴露前请设置该环境变量并走 HTTPS。",
            file=sys.stderr,
        )
    mcp.run(transport="streamable-http", host=args.host, port=args.port, streamable_http_path=args.path)


if __name__ == "__main__":
    main()

"""YAML 模板加载：把 templates/*.yaml 翻译成 QueryParams。

模板 schema：
    report: retail_daily
    rows: [渠道品牌]
    metrics: [零售流水目标]
    filters:
      - { name: 渠道品牌, values: [DESCENTE] }
      - { name: 商品品牌, values: [迪桑特] }
    dynamic_params:
      开始日期-户外-R02: 2026-07-22
      结束日期-户外-R02: 2026-07-29
    limit: 50
"""

from __future__ import annotations

import datetime as _dt
import sys
from pathlib import Path
from typing import List

import yaml

from anta_scrap.config import TEMPLATES_DIR, strict_template
from anta_scrap.models import DynamicParam, FilterItem, QueryParams
from anta_scrap.reports.base import BaseReport


class TemplateError(RuntimeError):
    pass


# export_report 传不了值的模板键（页面级筛选控件等）。默认只告警、strict_template() 时报错：
# 旧模板若带了这些键，一直是被静默忽略的，不能让它们突然失败
# （2026-12 反馈：使用端穷举 5 种写法传页面控件，全被忽略且无任何提示）
UNSUPPORTED_TEMPLATE_KEYS = ("page_filters", "page_params", "control_params", "controls", "params")
_UNSUPPORTED_HINT = (
    "页面级筛选控件是动态参数：dpId/sourceCdId 取自 HAR 写进 report_spec.dynamic_params，"
    "值写在模板顶层 dynamic_params"
)
FILTER_TYPES = ("IN", "BT")  # BT=区间（filterValue: [起, 止]），API 层实测可用，此前模板层无法表达


def unsupported_keys(d: dict) -> List[str]:
    """d 里出现的不支持键（顶层）。"""
    return [k for k in UNSUPPORTED_TEMPLATE_KEYS if k in d]


def warn_unsupported(where: str, bad: List[str], exc_type: type = TemplateError) -> None:
    """不支持的键：默认 stderr 告警后照常执行，ANTA_MCP_STRICT_TEMPLATE=1 时抛 exc_type。"""
    if not bad:
        return
    msg = f"{where}含 export_report 不支持的键 {bad}（{_UNSUPPORTED_HINT}）——这些键不会生效"
    if strict_template():
        raise exc_type(msg)
    print(f"[anta-scrap] 警告：{msg}", file=sys.stderr)


def find_template(name: str, templates_dir: Path = TEMPLATES_DIR) -> Path:
    """按名字找模板文件，支持 'foo' / 'foo.yaml'。"""
    candidates = [templates_dir / f"{name}.yaml", templates_dir / f"{name}.yml", templates_dir / name]
    for c in candidates:
        if c.exists():
            return c
    raise TemplateError(f"未找到模板 '{name}'，查找路径: {templates_dir}")


def load_template(name_or_path: str, templates_dir: Path = TEMPLATES_DIR) -> dict:
    """加载 YAML 并返回原始 dict。name_or_path 可以是名字或绝对路径。"""
    p = Path(name_or_path)
    if not p.is_absolute():
        p = find_template(name_or_path, templates_dir)
    with p.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise TemplateError(f"模板格式错误（应为 dict）: {p}")
    return data


_FILTER_EXAMPLE = "filters:\n  - { name: 渠道品牌, values: [KOLON] }"


def _to_value(v):
    """YAML 日期对象转回字符串（留在 payload 里会在 JSON 序列化时失败）。"""
    if isinstance(v, _dt.datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, _dt.date):
        return v.strftime("%Y-%m-%d")
    return v


def _field_names(tpl: dict, key: str) -> list:
    """rows/columns/metrics → 字段名列表。

    单个字符串自动包成列表（原先会被逐字符当成字段名）；其他类型报错并带下标
    （原先落到 TypeError 兜底，报错不带位置）。
    """
    raw = tpl.get(key) or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        raise TemplateError(
            f"模板 '{key}' 必须是字段名列表（如 {key}: [办事处, 日历日期]），当前是 {type(raw).__name__}"
        )
    names = []
    for i, item in enumerate(raw):
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            raise TemplateError(
                f"模板 '{key}[{i}]' 必须是字段名字符串（列表项直接写字段名，如 {key}: [流水, 流水同期]），"
                f"当前是 {type(item).__name__}"
            )
        names.append(str(item))
    return names


def _norm_filters(tpl: dict) -> List[dict]:
    """filters → [{name, values, filter_type}]。

    接受三种写法：列表形（规范）、映射形 {字段名: 值或列表}、单项 {name, values}（自动包成列表）；
    values 为标量时包成列表；空列表原样透传（不替调用方做取舍）。
    filters 整体或列表项写成字符串 → 报错并给示例。
    """
    raw = tpl.get("filters")
    if raw is None:
        return []
    if isinstance(raw, str):
        raise TemplateError(f"模板 'filters' 必须是条件列表，当前是字符串 '{raw}'（写成 {_FILTER_EXAMPLE}）")
    if isinstance(raw, dict):
        keys = set(raw)
        raw = (
            [raw] if keys and keys <= {"name", "values", "value", "filter_type"}
            else [{"name": k, "values": v} for k, v in raw.items()]
        )
    if not isinstance(raw, (list, tuple)):
        raise TemplateError(f"模板 'filters' 必须是列表（写成 {_FILTER_EXAMPLE}），当前是 {type(raw).__name__}")
    out = []
    for i, f in enumerate(raw):
        if not isinstance(f, dict) or "name" not in f:
            raise TemplateError(
                f"模板 'filters[{i}]' 必须是 {{name: 字段名, values: [值]}} 字典，"
                f"当前是 {type(f).__name__}（写成 {_FILTER_EXAMPLE}）"
            )
        values = f.get("values", f.get("value"))
        if values is None:
            raise TemplateError(f"模板 'filters[{i}]'（{f['name']}）缺少 values")
        if not isinstance(values, (list, tuple)):
            values = [values]
        ftype = str(f.get("filter_type") or "IN").strip().upper()
        if ftype not in FILTER_TYPES:
            raise TemplateError(
                f"模板 'filters[{i}]'（{f['name']}）filter_type 只支持 {FILTER_TYPES}，"
                f"当前 '{f.get('filter_type')}'"
            )
        if ftype == "BT" and len(values) != 2:
            raise TemplateError(
                f"模板 'filters[{i}]'（{f['name']}）filter_type=BT 是区间筛选，values 必须是 [起, 止] 两个值"
            )
        out.append({"name": f["name"], "values": [_to_value(v) for v in values], "filter_type": ftype})
    return out


def _dynamic_values(tpl: dict) -> dict:
    """模板顶层 dynamic_params → {参数名: 值}。必须是映射（写成字符串会落到 AttributeError 兜底）。"""
    raw = tpl.get("dynamic_params")
    if raw is None or (isinstance(raw, (list, tuple)) and not raw):
        return {}
    if not isinstance(raw, dict):
        raise TemplateError(
            "模板 'dynamic_params' 必须是映射: 参数名: 值"
            "（写成\n  dynamic_params:\n    开始日期-户外-R02: \"2026-08-03\"），"
            f"当前是 {type(raw).__name__}"
        )
    return {str(k): _to_value(v) for k, v in raw.items()}


def _dynamic_param(dp_defs: dict, name: str, value) -> DynamicParam:
    cfg = dp_defs[name]
    return DynamicParam(
        dp_id=cfg["dpId"],
        name=name,
        value=_to_value(value),
        value_type=cfg.get("valueType", "DATE"),
        source_cd_id=cfg.get("sourceCdId"),
    )


def _int_field(tpl: dict, key: str, default: int) -> int:
    """limit / offset：整数或纯数字字符串；其他写法报模板错误（原先落到兜底的 ValueError，不带位置）。"""
    raw = tpl.get(key, default)
    if isinstance(raw, str) and raw.strip().isdigit():
        raw = int(raw)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise TemplateError(f"模板 '{key}' 必须是整数（如 {key}: {default}），当前是 {type(raw).__name__}: {raw!r}")
    return raw


def template_to_params(report: BaseReport, tpl: dict) -> QueryParams:
    """把模板 dict 转成 QueryParams，字段名运行时解析为 fdId。"""
    warn_unsupported("模板", unsupported_keys(tpl))
    rows = [report.field(n) for n in _field_names(tpl, "rows")]
    columns = [report.field(n) for n in _field_names(tpl, "columns")]
    metrics = [report.field(n) for n in _field_names(tpl, "metrics")]

    filters = []
    for f in _norm_filters(tpl):
        fd = report.field(f["name"])
        # 若报表定义了 FIELD_SOURCE_CDID，注入 sourceCdId（None.get 报错的关键）
        src_map = getattr(report, "FIELD_SOURCE_CDID", {}) or {}
        if fd.source_cd_id is None and f["name"] in src_map:
            fd.source_cd_id = src_map[f["name"]]
        filters.append(FilterItem(field=fd, values=list(f["values"]), filter_type=f["filter_type"]))

    dynamic_params = []
    # 报表级的动态参数定义（含 sourceCdId 等内部字段）
    dp_defs = getattr(report, "DYNAMIC_PARAMS", {}) or {}
    dp_values = _dynamic_values(tpl)
    for dp_name, dp_value in dp_values.items():
        if dp_name not in dp_defs:
            raise TemplateError(f"模板里的 dynamic_param '{dp_name}' 在报表中不存在，可选: {list(dp_defs)}")
        dynamic_params.append(_dynamic_param(dp_defs, dp_name, dp_value))
    # spec 的 dynamic_params 条目自带 value 时作为默认值：顶层没给的参数用它
    # （1.3.0 前 value 被直接丢弃、按 BI 默认区间查，2026-10-29 反馈「写进 spec 静默失效」）
    for dp_name, cfg in dp_defs.items():
        if dp_name not in dp_values and isinstance(cfg, dict) and cfg.get("value") is not None:
            dynamic_params.append(_dynamic_param(dp_defs, dp_name, cfg["value"]))

    return QueryParams(
        rows=rows,
        columns=columns,
        metrics=metrics,
        filters=filters,
        dynamic_params=dynamic_params,
        limit=_int_field(tpl, "limit", 50),
        offset=_int_field(tpl, "offset", 0),
        card_name=tpl.get("card_name") or report.name,
    )

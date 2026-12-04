"""移动 BI 查询客户端:报表元数据、数据查询、KPI。

接口形态(2026-12-04 浏览器抓包实测):
  GET  /prod-api/user-data/api/bi/report?id={rpt_id}&pageId=&flag=window   元数据(versionId 现取)
  POST /prod-api/user-data/api/query
       {curPage,pageSize,queryCode,queryCondition:{...},versionId,orders:[]}
  响应 envelope:{success,code,data:{content:{list,total,...}}};失败 {code:700,errsMsg}
  鉴权:Authorization: <裸JWT>(无 Bearer 前缀)

versionId 随报表发布变化,一律从元数据现取,不硬编码。
"""

from __future__ import annotations

import httpx

from anta_scrap.mbi.auth import MBI_BASE, MBI_USER_AGENT, _auth_headers

# 集团巡店报表(附近 1km 门店经营总览)的固定标识
REPORT_ID = 743
TABLE_QUERY_CODE = "5a7b527eae73437da313a38fcbd8247a"   # 门店清单表格
KPI_QUERY_CODE = "0a12df72c67c4ca1a67fee21e3c42619"     # 商场数/门店数
TIME_TYPE_YTD = "5"                                      # 年累计口径(报表无时间筛选,固定值)

# 门店维度筛选参数 → 表格 queryCondition 键(与 BI 配置态一致,勿改拼写)
FILTER_PARAMS = ("brand_code", "city_cd", "trade_area_code", "market_cd", "store_lvl_cd")


class MbiAPIError(RuntimeError):
    """mbi 查询/元数据接口失败(带 code 与 errsMsg)。"""

    def __init__(self, code, message: str, status: int = 200):
        super().__init__(f"code={code}: {message}")
        self.code = code
        self.status = status


class MbiClient:
    """轻量 httpx 封装;每请求携带 Authorization 裸 JWT 与 referer。"""

    def __init__(self, jwt: str, timeout: float = 30.0):
        self._jwt = jwt
        # UA 必须与登录链一致(后端把 token 绑定到 UA,不一致返回 750)
        self._client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": MBI_USER_AGENT},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "MbiClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---------- 元数据 ----------

    def report_meta(self, report_id: int = REPORT_ID) -> dict:
        """报表元数据(含 page.versionId、筛选器与卡片定义)。"""
        r = self._client.get(
            f"{MBI_BASE}/prod-api/user-data/api/bi/report",
            params={"id": report_id, "pageId": "", "flag": "window"},
            headers=_auth_headers(self._jwt),
        )
        return _unwrap(r, "报表元数据")

    def version_id(self, report_id: int = REPORT_ID) -> str:
        """page.versionId,查询体必带;每次现取,防报表发布后失效。"""
        meta = self.report_meta(report_id)
        page = meta.get("page") or {}
        vid = page.get("versionId")
        if vid is None:
            raise MbiAPIError("missing", "元数据里没有 page.versionId")
        return str(vid)

    # ---------- 查询 ----------

    def query(
        self,
        query_code: str,
        condition: dict,
        page: int,
        size: int,
        version_id: str,
        orders: list | None = None,
    ) -> dict:
        """通用查询:返回 data.content({list,total,pageNum,pageSize})。"""
        payload = {
            "curPage": page,
            "pageSize": size,
            "queryCode": query_code,
            "queryCondition": condition,
            "versionId": version_id,
            "orders": orders or [],
        }
        r = self._client.post(
            f"{MBI_BASE}/prod-api/user-data/api/query",
            json=payload,
            headers={**_auth_headers(self._jwt), "Content-Type": "application/json"},
        )
        data = _unwrap(r, "数据查询")
        content = (data or {}).get("content") or {}
        return {
            "list": content.get("list") or [],
            "total": content.get("total", 0),
            "page": content.get("pageNum", page),
            "page_size": content.get("pageSize", size),
        }

    # ---------- 语义化封装 ----------

    def store_table(
        self,
        condition: dict,
        page: int,
        size: int,
        version_id: str,
    ) -> dict:
        """门店清单表格(28 字段)。"""
        return self.query(TABLE_QUERY_CODE, condition, page, size, version_id)

    def store_kpi(self, condition: dict, version_id: str) -> dict:
        """KPI(商场数/门店数),单行 dict;空结果返回 {}。queryCondition 与表格一致。"""
        res = self.query(KPI_QUERY_CODE, condition, 1, 1000, version_id)
        rows = res.get("list") or []
        return rows[0] if rows else {}

    def selector_values(self, query_code: str, condition: dict, version_id: str, size: int = 200) -> dict:
        """筛选值域(品牌/城市/距离等选择器与数据同端点)。"""
        return self.query(query_code, condition, 1, size, version_id)


def _unwrap(resp: httpx.Response, what: str) -> dict:
    """校验 envelope:非 200 / success=false / code 700 系抛 MbiAPIError(751=凭证无效)。"""
    if resp.status_code != 200:
        raise MbiAPIError(resp.status_code, f"{what} HTTP {resp.status_code}: {resp.text[:200]}", resp.status_code)
    body = resp.json()
    if not body.get("success"):
        code = body.get("code")
        msgs = body.get("errsMsg") or {}
        message = str(msgs.get(str(code)) or msgs.get(code) or msgs or f"{what}失败")
        raise MbiAPIError(code, message, resp.status_code)
    return body.get("data") or {}

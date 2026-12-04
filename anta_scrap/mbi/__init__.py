"""移动 BI(mbi.anta.com)接入:鉴权、客户端与集团巡店报表查询。

与 datav.anta.com 是两套系统:不同 OAuth client(100048 vs 100068)、不同
鉴权头(Authorization 裸 JWT vs token/user-id/x-dom-id)、不同查询 API
(user-data/api/query vs api/write/file/{card_id})。此模块独立封装,不与
datav 报表体系(BaseReport/GenericReport)混用。

实测记录(2026-12-04,浏览器抓包 + 探针验证,详见 captures/mbi_report_743/):
  登录链  GET auth.anta.com/oauth2.0/authorize(client_id=100048)→ CAS 登录页
          → POST 登录表单 → callbackAuthorize(ST 票)→ 302 到 mbi block 携 code
          → POST /prod-api/admin/api/login {"code": …} → data 换 JWT
  查询    POST /prod-api/user-data/api/query,Authorization: <裸JWT>(无 Bearer 前缀)
"""

from anta_scrap.mbi.auth import MbiPasswordRequired, MbiSessionError, login_mbi, resolve_mbi_credentials
from anta_scrap.mbi.client import MbiAPIError, MbiClient

__all__ = [
    "MbiAPIError",
    "MbiClient",
    "MbiPasswordRequired",
    "MbiSessionError",
    "login_mbi",
    "resolve_mbi_credentials",
]

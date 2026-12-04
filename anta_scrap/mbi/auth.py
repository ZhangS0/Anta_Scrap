"""移动 BI(mbi.anta.com)登录链路与凭证缓存。

流程(2026-12-04 实测,captures/mbi_report_743/ 有抓包记录):
  1. GET  auth.anta.com/oauth2.0/authorize(client_id=100048,CasOAuthClient)
       → 302 到 CAS 登录页(auth.anta.com/login?service=…callbackAuthorize…)
  2. POST 登录表单(与 datav 同一张 CAS 表单,字段复用 auth/login.py 的解析)
       → 跳转链:callbackAuthorize(ST 票)→ 302 到 mbi block,Location 携 code=<…>
  3. POST mbi /prod-api/admin/api/login {"iamCode":…,"flag":"iam","thirdSystem":true}
       → data.token 换发应用 JWT(键名 iamCode 是关键,SPA block 路由源码证实;
         用错键名统一报 667「用户不存在」)
  4. GET  /prod-api/admin/api/user/current(Authorization: <裸JWT>)→ success 即有效

注意:Authorization 头是裸 JWT,**不带** "Bearer " 前缀(实测带前缀返回 751 凭证无效);
且**后端把 token 绑定到 User-Agent**——登录与后续所有请求必须用同一 UA(实测 UA 不一致
返回 750「登录已过期」)。全模块统一用 MBI_USER_AGENT。
凭证缓存 ~/.anta_scrap/mbi_credentials.json(0600),与 datav 的 credentials.json 分文件,
互不干扰。
"""

from __future__ import annotations

import re
import time
from urllib.parse import urlencode, urljoin

import httpx

from anta_scrap.auth import login as datav_login
from anta_scrap.auth.token_store import _read_json, _write_json, load_account, save_account

# 登录与查询共用 UA(见模块 docstring 的 UA 绑定实测)
MBI_USER_AGENT = datav_login._DEFAULT_USER_AGENT

# mbi 的 OAuth client 配置(浏览器实测;datav 是 100068,勿混用)
CLIENT_ID = "100048"
MBI_BASE = "https://mbi.anta.com"
REDIRECT_URI = "https://mbi.anta.com/anta-bi-mobile/block?redirect=/catalog"
AUTHORIZE_URL = "https://auth.anta.com/oauth2.0/authorize?" + urlencode(
    {
        "client_id": CLIENT_ID,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "client_name": "CasOAuthClient",
    }
)

# 集团巡店报表服务账号:集中出数用,与主服务 .env 账号错开,避免 CAS 顶号互踢。
# 勿把该账号再用于浏览器/CLI 人工登录(文档已在 skill 与 captures 注明)。
SERVICE_ACCOUNT = "2015030199"


class MbiSessionError(RuntimeError):
    """mbi 登录链失败(CAS 拒绝/code 换取失败/凭证无效)。"""


class MbiPasswordRequired(RuntimeError):
    """该账号无本地可用密码,需调用方传入。"""


def login_mbi(username: str, password: str, *, show_sensitive: bool = False) -> str:
    """跑完整 CAS→code→JWT 链路,返回 mbi 应用 JWT。

    show_sensitive=True 时在异常里回显响应片段,便于排查(不含凭证值本身)。
    """
    if not password:
        raise MbiPasswordRequired(f"账号 {username} 未提供密码")
    with httpx.Client(
        follow_redirects=False,  # 手动跟跳转,便于截获 Location 里的 code
        timeout=30.0,
        headers={
            "User-Agent": MBI_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    ) as web:
        # 步骤 1:authorize → CAS 登录页
        r = _follow_redirects(web, web.get(AUTHORIZE_URL))
        if "auth.anta.com/login" not in str(r.url) or r.status_code >= 400:
            raise MbiSessionError(
                f"OAuth 发起后未落到 CAS 登录页: {r.status_code} {r.url}"
                + (f" 响应片段: {r.text[:300]}" if show_sensitive else "")
            )
        login_page_url = str(r.url)
        execution = datav_login._extract_execution(r.text)
        login_trace_id = datav_login._extract_login_trace_id(r.text) or ""

        # 步骤 2:POST 登录表单(与 datav 同一张 CAS 表单),截获跳转链里的 code
        form = {
            "pVersion": "1.1",
            "pReadTime": "",
            "pStatus": "",
            "pSkip": "1",
            "execution": execution,
            "_eventId": "submit",
            "geolocation": "",
            "loginWay": "7",
            "clientId": "",
            "redirect_uri": "",
            "service": login_page_url,
            "dingLoginTmpCode": "",
            "username": username,
            "password": password,
            "captcha": "",
            "mobile": "",
            "clCaptcha": "",
            "smsCaptcha": "",
            "loginTraceId": login_trace_id,
        }
        login_resp = web.post(login_page_url, data=form, headers={"Referer": login_page_url})
        if login_resp.status_code not in (301, 302, 303):
            raise MbiSessionError(
                f"登录未跳转(status={login_resp.status_code}),账号密码可能错误或触发验证码。"
                + (f"响应片段: {login_resp.text[:300]}" if show_sensitive else "")
            )
        # 跟完跳转链:callbackAuthorize 发 code → Location 指向 mbi block 携 code
        code, block_url = _follow_until_code(web, login_resp)
        if not code:
            raise MbiSessionError(
                "登录跳转链结束未截获 code。"
                + (f"最终: {login_resp.status_code}" if show_sensitive else "")
            )

    # 步骤 3:iamCode 换应用 JWT。SPA 的 block 路由组件源码(2026-12-04 抓取)证实
    # payload 为 {iamCode, flag:"iam", thirdSystem:true},body 键不是 code(用错返回 667)
    jwt = _exchange_iam_code_for_jwt(code, show_sensitive=show_sensitive)

    if not jwt:
        raise MbiSessionError("换取未返回 JWT(data 里无 JWT 形态字段)。")
    if not verify_mbi_jwt(jwt):
        raise MbiSessionError("换取的 JWT 验活失败(user/current 不通过)。")
    return jwt


def _exchange_iam_code_for_jwt(code: str, *, show_sensitive: bool = False) -> str:
    """POST /prod-api/admin/api/login,iamCode 换应用 JWT(data.token,见 SPA 源码)。

    实测(2026-12-04,SPA bundle src/views/block/index.vue):
      dispatch("login", { iamCode, flag: "iam", thirdSystem: true })
    用错键名(如 code)统一返回 667「用户不存在」。
    """
    with httpx.Client(timeout=30.0, headers={"User-Agent": MBI_USER_AGENT}) as cli:
        resp = cli.post(
            f"{MBI_BASE}/prod-api/admin/api/login",
            json={"iamCode": code, "flag": "iam", "thirdSystem": True},
            headers={
                "Referer": f"{MBI_BASE}/anta-bi-mobile/catalog",
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json;charset=UTF-8",
            },
        )
    if resp.status_code != 200:
        raise MbiSessionError(
            f"iamCode 换 JWT HTTP {resp.status_code}"
            + (f": {resp.text[:300]}" if show_sensitive else "")
        )
    data = resp.json()
    if not data.get("success"):
        raise MbiSessionError(
            "iamCode 换 JWT 失败: " + str(data.get("errsMsg") or data.get("code"))
            + (f" 原始: {resp.text[:300]}" if show_sensitive else "")
        )
    return _extract_jwt_from_data(data.get("data"))


def _extract_jwt_from_data(data) -> str:
    """从 /admin/api/login 的 data 里定位 JWT(优先常见键名,兜底扫 JWT 形态值)。"""
    if not isinstance(data, dict):
        return ""
    preferred = ("token", "accessToken", "access_token", "jwt", "authorization")
    for key in preferred:
        v = data.get(key)
        if isinstance(v, str) and _looks_like_jwt(v):
            return v
    for v in data.values():
        if isinstance(v, str) and _looks_like_jwt(v):
            return v
    return ""


def _looks_like_jwt(v: str) -> bool:
    return v.count(".") == 2 and len(v) > 100 and " " not in v


def _follow_until_code(web: httpx.Client, resp: httpx.Response, max_hops: int = 10) -> tuple[str, str]:
    """手动跟登录后的 3xx 跳转链,遇到 mbi block 的 code= Location 即停。

    返回 (code, block完整URL);未截获返回 ("", "")。
    """
    for _ in range(max_hops):
        if resp.status_code not in (301, 302, 303, 307, 308):
            return "", ""
        loc = urljoin(str(resp.url), resp.headers.get("location", ""))
        if "mbi.anta.com" in loc and "code=" in loc:
            m = re.search(r"[?&]code=([^&]+)", loc)
            return (m.group(1) if m else ""), loc
        resp = web.get(loc)
    return "", ""


def _follow_redirects(web: httpx.Client, resp: httpx.Response, max_hops: int = 10) -> httpx.Response:
    """手动跟随 3xx 跳转链(兼容相对路径),返回第一个非 3xx 响应。"""
    for _ in range(max_hops):
        if resp.status_code not in (301, 302, 303, 307, 308):
            return resp
        loc = urljoin(str(resp.url), resp.headers["location"])
        resp = web.get(loc)
    return resp


def verify_mbi_jwt(jwt: str) -> bool:
    """GET /admin/api/user/current 验活(Authorization: <裸JWT>,200+success 即有效)。"""
    with httpx.Client(timeout=15.0, headers={"User-Agent": MBI_USER_AGENT}) as cli:
        r = cli.get(
            f"{MBI_BASE}/prod-api/admin/api/user/current",
            headers=_auth_headers(jwt),
        )
        if r.status_code != 200:
            return False
        try:
            return bool(r.json().get("success"))
        except Exception:
            return False


def _auth_headers(jwt: str) -> dict:
    """mbi API 的鉴权与公共头。Authorization 是裸 JWT,无 Bearer 前缀(实测)。"""
    return {
        "Authorization": jwt,
        "Referer": f"{MBI_BASE}/anta-bi-mobile/catalog",
        "header-language": "zh-CN",
    }


# ---------- 凭证缓存 ----------


def _credentials_path():
    from pathlib import Path
    import os

    return Path(os.path.expanduser("~")) / ".anta_scrap" / "mbi_credentials.json"


def _load_cached_jwt(username: str) -> str:
    data = _read_json(_credentials_path(), {}) or {}
    entry = data.get(username)
    if isinstance(entry, dict):
        jwt = entry.get("jwt", "")
        if isinstance(jwt, str) and _looks_like_jwt(jwt):
            return jwt
    return ""


def _save_cached_jwt(username: str, jwt: str) -> None:
    store = _read_json(_credentials_path(), {}) or {}
    store[username] = {"jwt": jwt, "username": username, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    _write_json(_credentials_path(), store)


def resolve_mbi_credentials(username: str = SERVICE_ACCOUNT, password: str | None = None) -> str:
    """多用户会话解析:缓存 JWT 验活通过即用;失效则用「传入或已存」密码重登。

    语义对齐 auth/session.resolve_credentials。返回 mbi JWT;无密码抛 MbiPasswordRequired。
    """
    cached = _load_cached_jwt(username)
    if cached and verify_mbi_jwt(cached):
        return cached

    effective_pwd = password or None
    if not effective_pwd:
        acct = load_account(username)
        if acct:
            effective_pwd = acct.get("password")
    if not effective_pwd:
        raise MbiPasswordRequired(
            f"账号 {username} 首次登录或凭证失效且无本地密码,请传入 password"
        )

    jwt = login_mbi(username, effective_pwd)
    _save_cached_jwt(username, jwt)
    # 密码兜底记忆(dom_id 沿用 accounts.json 现值;mbi 链路本身不用 dom_id)
    acct = load_account(username) or {}
    save_account(username, effective_pwd, acct.get("dom_id") or "guanbi")
    return jwt

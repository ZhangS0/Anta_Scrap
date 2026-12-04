"""移动 BI 集团巡店报表探针：登录链 + 查询能力逐项断言。

用途：
  - 服务端改动/升级后回归巡店查询链路；
  - 线上怀疑 token 失效、报表改版（versionId 变化）时快速定位是哪一环坏了。

用法（项目根目录）：
  source .venv/Scripts/activate
  python scripts/mbi_probe.py            # 全部断言，全绿退出码 0，任一失败退出码 1
  python scripts/mbi_probe.py --skip-login-chain   # 跳过假 code 负向测试（省一次 CAS 登录）

断言清单：
  1. 登录链负向：假 iamCode 换 JWT 必须失败（667/9999）
  2. 全量查询：anta → total>0 触 100 带截断告警，行字段 28 个
  3. 品牌+城市：kolon + 110100（北京）→ total ≥ 1
  4. 坐标+距离：取门店行坐标 → 附近 1km 查询 → total ≥ 1
  5. KPI：带 geo+distance → 商场数/门店数齐备
  6. fields 裁剪：返回行只含指定列
  7. 翻页：page=1 与 page=2 首行不同（total > page_size 时才断言）
  8. fetch_all 取全量（仅 --full，约 1~4 分钟）：kolon total > 100 且无未补全切片

凭证：服务账号 2015030199（resolve_mbi_credentials 自动登录/缓存）。
任何输出都不含凭证值（token/密码不打印）。
"""

from __future__ import annotations

import argparse
import sys
import time

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, fn):
    """跑一个断言，记录 PASS/FAIL 与耗时；FAIL 打印异常摘要。"""
    t0 = time.time()
    try:
        detail = fn() or ""
        RESULTS.append((name, True, detail))
        print(f"PASS  {name}  ({time.time() - t0:.1f}s) {detail}")
    except Exception as e:  # noqa: BLE001 - 探针要兜住一切失败并继续
        RESULTS.append((name, False, f"{type(e).__name__}: {e}"))
        print(f"FAIL  {name}  ({time.time() - t0:.1f}s)  {type(e).__name__}: {str(e)[:200]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-login-chain", action="store_true", help="跳过假 code 负向测试")
    parser.add_argument("--full", action="store_true", help="追加 fetch_all 断言（约 1~4 分钟）")
    args = parser.parse_args()

    from anta_scrap.mbi import MbiClient, MbiSessionError, resolve_mbi_credentials
    from anta_scrap.mcp_server import _store_inspection_sync

    # 0. 凭证（登录/缓存快路径）
    jwt_holder: dict = {}

    def get_jwt():
        if "jwt" not in jwt_holder:
            jwt_holder["jwt"] = resolve_mbi_credentials("2015030199")
        return jwt_holder["jwt"]

    print("=== 移动 BI 集团巡店报表探针 ===")

    # 1. 登录链负向：假 iamCode 必须 667 失败
    if not args.skip_login_chain:

        def fake_code_fails():
            from anta_scrap.mbi.auth import _exchange_iam_code_for_jwt

            try:
                _exchange_iam_code_for_jwt("OC-FAKE-0000-测试用无效票")
            except MbiSessionError as e:
                # 后端对无效票的错误码不唯一（667 用户不存在 / 9999 登录失败均出现过），
                # 负向断言的本质是「假 code 换不到 JWT」
                return f"被拒绝（{str(e)[:60]}）"
            raise AssertionError("假 code 竟然换取成功，鉴权链路异常")

        check("1. 登录链负向（假 iamCode → 667）", fake_code_fails)

    # 2. 全量查询（anta 全国必然触 100 上限，应带截断告警）
    def full_query():
        from anta_scrap.mcp_server import _store_inspection_sync

        out = _store_inspection_sync(brand_code="anta", page_size=5, caller_id="probe")
        import json

        d = json.loads(out)
        if not d["total"]:
            raise AssertionError("anta 全量查询 total=0")
        if d["total"] >= 100 and "truncation_warning" not in d:
            raise AssertionError("total 触 100 但缺少 truncation_warning（截断告警失效）")
        fields = len(d["rows"][0])
        if fields != 28:
            raise AssertionError(f"行字段数 {fields} ≠ 28（报表可能改版）")
        return f"total={d['total']} 告警={'有' if 'truncation_warning' in d else '无'} 字段28"

    check("2. 全量查询（anta，触顶告警+28 字段）", full_query)

    # 3. 品牌+城市
    def brand_city():
        out = _store_inspection_sync(brand_code="kolon", city_cd="110100", caller_id="probe")
        import json

        total = json.loads(out)["total"]
        if total < 1:
            raise AssertionError(f"北京可隆 total={total}")
        return f"total={total}"

    check("3. 品牌+城市（kolon+北京）", brand_city)

    # 4. 坐标+距离 & 5. KPI（共用一次取坐标）
    coords: dict = {}

    def fetch_coord():
        import json

        out = _store_inspection_sync(
            brand_code="kolon", city_cd="110100",
            fields="店铺名称,地理经度,地理纬度", page_size=1, caller_id="probe",
        )
        row = json.loads(out)["rows"][0]
        coords["lat"], coords["lng"] = float(row["地理纬度"]), float(row["地理经度"])
        return f"坐标取自 {row['店铺名称']}"

    check("4a. 取门店坐标", fetch_coord)

    def nearby():
        import json

        out = _store_inspection_sync(
            geo_lat=str(coords["lat"]), geo_lng=str(coords["lng"]),
            distance_km="1", caller_id="probe",
        )
        total = json.loads(out)["total"]
        if total < 1:
            raise AssertionError(f"附近1km total={total}（含自身门店应 ≥1）")
        return f"total={total}"

    check("4b. 坐标+距离（附近1km）", nearby)

    def kpi():
        import json

        out = _store_inspection_sync(
            geo_lat=str(coords["lat"]), geo_lng=str(coords["lng"]),
            distance_km="1", with_kpi=True, caller_id="probe",
        )
        kpi = json.loads(out).get("kpi") or {}
        if "门店数" not in kpi or "商场数" not in kpi:
            raise AssertionError(f"KPI 缺字段: {kpi}")
        return f"kpi={kpi}"

    check("5. KPI（商场数/门店数）", kpi)

    # 6. fields 裁剪
    def field_clip():
        import json

        out = _store_inspection_sync(
            brand_code="kolon", city_cd="110100",
            fields="店铺名称,年累流水", page_size=3, caller_id="probe",
        )
        rows = json.loads(out)["rows"]
        if not rows:
            raise AssertionError("无行可校验")
        extra = [k for row in rows for k in row if k not in ("店铺名称", "年累流水")]
        if extra:
            raise AssertionError(f"裁剪失败，多余字段: {set(extra)}")
        return f"{len(rows)} 行仅含 2 列"

    check("6. fields 裁剪", field_clip)

    # 7. 翻页（total > page_size 才有第二页可断言）
    def pagination():
        import json

        out1 = _store_inspection_sync(brand_code="anta", page=1, page_size=2, caller_id="probe")
        d1 = json.loads(out1)
        if d1["total"] <= 2:
            return f"total={d1['total']} 不足一页，跳过翻页断言"
        out2 = _store_inspection_sync(brand_code="anta", page=2, page_size=2, caller_id="probe")
        d2 = json.loads(out2)
        k1 = d1["rows"][0].get("门店编码")
        k2 = d2["rows"][0].get("门店编码")
        if k1 == k2:
            raise AssertionError(f"第 1/2 页首行相同（门店编码 {k1}），翻页失效")
        return f"total={d1['total']}，两页首行不同"

    check("7. 翻页", pagination)

    # 8. fetch_all 取全量（--full 才跑：347 城市切片约 1~4 分钟）
    if args.full:

        def fetch_all():
            import json

            out = _store_inspection_sync(brand_code="kolon", fetch_all=True, caller_id="probe")
            d = json.loads(out)
            if d["total"] <= 100:
                raise AssertionError(f"fetch_all kolon total={d['total']} ≤100，取全量失效")
            if d.get("capped_splits"):
                raise AssertionError(f"存在未补全切片: {d['capped_splits'][:3]}")
            city_sample = {r.get("城市") for r in d["rows"][:50]}
            return f"total={d['total']}（>100 证明绕过上限）splits={d['splits']} 城市{len(city_sample)}+"

        check("8. fetch_all 取全量（kolon，需 --full）", fetch_all)

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n=== 结果：{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过 ===")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

# 集团巡店报表(rptId 743)接口抓包留档

探索日期:2026-12-04。方式:浏览器(2015030199 登录移动 BI)+ 页面内网络捕获 + SPA bundle
静态分析(assets/index-DrNyHAzZ.js 等)。凭证值一律不入库,本文只记录接口形态。

## 报表标识

- 报表:rptId=743,code=`jt_xd_report`,名称「巡店报表」,标题「附近 1km 门店经营总览 · 2026 年累计口径」
- pageId=1618,versionId=1285(**随发布变化,每次从元数据现取,勿硬编码**)
- 页面结构:筛选布局容器(FilterConditions)+ 卡片列表 + 门店清单(文本标签+ViewTable)

## 站点与鉴权

- 站点:https://mbi.anta.com/anta-bi-mobile/(集团移动 BI,嵌"小安"App 的 Vue H5)
- 与 datav.anta.com 是两套系统:OAuth client 100048(datav=100068);应用层 JWT 存
  localStorage + cookie `BI_DASHBOARD_TOKEN`
- API 鉴权:`Authorization: <裸JWT>`(**无 Bearer 前缀**,带前缀返 751)
- **token 绑定 User-Agent**:登录与后续请求 UA 不一致返回 750「登录已过期」
- 应用 JWT:HS 型,235 字符,有效期 48h,claims 含 iss=sub=工号、userId、jti

## 登录链(anta_scrap/mbi/auth.py 已实现)

1. GET `auth.anta.com/oauth2.0/authorize?response_type=code&client_id=100048`
   `&redirect_uri=<enc(https://mbi.anta.com/anta-bi-mobile/block?redirect=/catalog)>`
   `&client_name=CasOAuthClient` → 302 CAS 登录页
2. POST CAS 登录表单(与 datav 同一张表单,pVersion/loginWay=7/execution 等)
3. 跟 3xx 链:callbackAuthorize(ST 票)→ 302 Location 指向
   `mbi.anta.com/anta-bi-mobile/block?redirect=/catalog&code=OC-xxxx-…`,截获 code(**不必 GET block**)
4. POST `/prod-api/admin/api/login` **`{"iamCode": <code>, "flag": "iam", "thirdSystem": true}`**
   → `{success,data:{token}}`
   - **键名是 iamCode 不是 code**——SPA block 路由组件
     `src/views/block/index.vue`(assets/index-DmDw3g4n.js)源码:
     `dispatch("login", { iamCode, flag: "iam", thirdSystem: true })`
   - 键名错误/假 code 统一失败:667「用户不存在」或 9999「登录失败!」
5. GET `/prod-api/admin/api/user/current`(Authorization 裸 JWT)→ success 即有效

踩坑记录(2026-12-04):
- `{}` / `{"code":…}` / cookie 会话 / Bearer 前缀 全部失败,只有 iamCode 三件套可行
- web 流程下 SPA 的 payload 就是上述三件套(store login action,runTokenRelogin 走
  authorize 重定向回 block 路由);另有 fr/dd 免登形态(loginName),**勿用**(绕过权限设计)
- datav 侧核验:2015030199 的 `/api/user/menu`、`/api/user/recent` 均 1004「无权访问」
  (与 MAIA 账号行为一致)→ **巡店报表无 datav PC 入口,mbi 是唯一查询路径**

## 查询接口

`POST /prod-api/user-data/api/query`,envelope `{success,code,data:{content:{list,total,...}}}`,
失败 `{code:700,errsMsg:{<code>:消息}}`;错误码 750/751/752/401=token 失效(重登即可)。

请求体:
```json
{"curPage":1,"pageSize":100,
 "queryCode":"<卡片queryCode>",
 "queryCondition":{"brand_code":["kolon"],"city_cd":["110100"],
                   "distance_cd":["1"],"geo_lat":"24.5","geo_lng":"118.17",
                   "timeType":"5"},
 "versionId":"1285","orders":[]}
```

queryCode 一览:
| 用途 | queryCode |
|---|---|
| 门店清单表格(28 字段) | `5a7b527eae73437da313a38fcbd8247a` |
| KPI 商场数/门店数 | `0a12df72c67c4ca1a67fee21e3c42619` |
| 品牌值域 | `56b6c64465f9449f8c4d0b0f8ec6c6c0` |
| 城市值域 | `ceb0c81dac4442b3becc78b0c8e65b70`(347 项,行政区划码) |
| 距离值域 | `c4b4a463a90b447ab15af913b89b8566`(all/1/5/10/20) |
| 商圈值域 | `1768f1c5571c40aba1011389b22a7ee5` |
| 商场值域 | `d202eb67be154790b57398c1f62c79b0` |
| 店型值域 | `ccc4918817df4ee7a824170c1d5e3fbc` |
| 距离默认值(动态,依赖 SYS_CUR_GEOLAT/LNG) | `85963e17ad4740d5a3b40f3684e64787` |

关键行为(实测):
- **无需 GPS 即可全量查询**:仅 brand_code → 全国门店(total=100,分页取全)
- `distance_cd` 必须配 `geo_lat/geo_lng`,缺坐标恒 0 行;坐标可取自行内「地理经度/地理纬度」
- KPI(商场数/门店数)**仅在 distance+geo 条件下返回行**,纯品牌/城市条件返回空
- timeType 固定 "5"(年累计),报表无时间筛选;browser 里 numeric/字符串坐标均可

## 表格 28 字段(中文键名,响应即此形态)

商圈编码、商圈、商场、品牌、门店编码、店铺名称、子品牌、子品牌编码、店型、
营业面积、年累流水、年累有效流水、本期有效销售月数、上月年累流水、上月有效销售月数、
年租金、本期财务收入、上月财务收入、年累同店、年度流水目标、最新开业时间、扩展类型、
地理经度、地理纬度、年累店效、年累坪效、年累租售比、年累达成率

样本行(2026-12-04):
- 北京燕莎奥特莱斯/可隆:年累流水 9,617,063,年累达成率 1.2409(124.09%)
- 附近 1km(北京燕莎坐标):total=8,KPI 商场数 1/门店数 8

## 品牌值域(全部 7 个)

anta=安踏,dst=迪桑特,fila=斐乐,kolon=可隆,maia=玛伊娅,spd=斯潘迪,wfc=狼爪

## 权限

- 2015030199(吴进权,上海零售财务管理部):有集团巡店权限(服务账号,专用)
- 1385118(张):无集团巡店权限(目录无此项);迪桑特/可隆品牌级巡店有入口但未接入
- 品牌/城市/商圈等筛选值域接口按服务账号权限返回全国数据

## 已知平台限制与数据质量问题(2026-12-04 使用端反馈)

### 平台限制:表格查询 100 行硬上限(优先级最高)

- `user-data/api/query` 对表格卡(5a7b527e…)底层结果 **LIMIT 100**:`total` 恒 ≤100、
  翻页(offset>100)返回 0 行、pageSize>100 也只回 100 行,**无截断标记**——静默漏数
- 实测:anta/dst/fila/kolon/spd 单查 total 均恰为 100;**fetch_all 城市拆分实测真实值:
  可隆全国 236 家、安踏+斐乐合计约 1.4 万家**(截断显示 100)
- 值域查询(城市 347 项等)**不截断**,城市/品牌/商圈拆分是可靠的取全量路径
- 工具侧缓解(1.4.1 已实现):触顶返回 `truncation_warning`;`fetch_all` 自动按
  城市→触顶城市×品牌→商圈 三阶段拆分取全量;`name_keyword` 子串过滤

**建议向 BI 平台维护方反馈(接口层修复):**
1. 去掉或大幅提高 100 行上限;保留则必须返回真实 total + truncated 标记
2. 让 page/offset 真正生效(当前第 101 行起翻页恒为空)
3. 表格行增加「城市编码/城市名」字段(现无城市列,无法按行自校验归属)
4. 坐标有效性校验:坐标与商场所在城市不一致时置空或标记(见下)
5. 空值与 0 区分:租金/财务收入缺失应返回 null(租售比 null),不要用 0
6. 目标值维护校验:达成率超阈值(如 150%)标记「目标疑似维护异常」

### 数据质量问题(源数据,抽到的实例)

1. **坐标错填**:青岛海信嘉年华的地理坐标填成上海人民广场(31.23037/121.4737)——
   污染周边查询;周边/商圈结论必须按店铺名称复核城市
2. **店名未随商场更新**:合肥之心城大洋店(店名带大洋、商场字段是之心城)
3. **缺失填 0**:年租金 0 + 本期财务收入 0 → 租售比 0(应视为缺失,不是零租金)
4. **目标偏低**:武汉中山大洋百货 FILA 达成率 202.3%,年度目标仅 106 万(同商圈
   其他店 300~500 万)——超额是目标维护问题

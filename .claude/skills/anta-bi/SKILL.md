---
name: anta-bi
description: 安踏 BI（datav.anta.com）数据查询与导出。当用户要查询或导出零售日报、迪桑特(DESCENTE)/可隆(KOLON)/MAIA/FILA 品牌的流水、目标达成、客流、库存售罄、会员、电商推广等经营数据时使用。
---

# anta-bi：安踏 BI 报表查询

查询通过 **MCP 工具 `export_report`** 完成（MCP 服务由项目所有者在部署机常驻，本端只是客户端）。登录在服务端完成、返回 CSV 全文文本。
本 skill 覆盖：**报表/字段说明**（`references/`）+ **MCP 使用与排错**（本文件）+ **工具脚本**（`scripts/`，仅标准库+git，随 skill 分发）：`anta_mcp_call.py`（MCP 直连逃生通道，见工作流第 0 步）、`update_agent.py`（工具版本检查与更新）。

## 报表路由（按需求选一个，只 Read 对应指引）

| 报表 key | 品牌 | 报表 | 适用场景 | 指引 |
|---|---|---|---|---|
| `retail_daily_descente` | **迪桑特** | 零售运营分析-日报 | DESCENTE 流水、目标、客流 | `references/retail_daily_descente.md` |
| `retail_daily_kolon` | **可隆 KOLON** | 零售运营分析-日报 | KOLON 流水、目标，含试衣指标、店效分级 | `references/retail_daily_kolon.md` |
| `channel_monthly_descente` | **迪桑特** | 渠道运营分析-月报 | 月度店数/店效/坪效/开关店/改造（时间用 日历月份 筛选，YYYY-MM） | `references/channel_monthly_descente.md` |
| `channel_monthly_kolon` | **可隆 KOLON** | 渠道运营分析-月报 | KOLON 月度全貌（250 度量）：销售/同店/客流/店数/店效/坪效/同比，时间用 日历月份 筛选 | `references/channel_monthly_kolon.md` |
| `r03_sales_stock_descente` | **迪桑特** | R03-任意时间段销存结构分析 | 商品/SKU 级销存：货号/中类/系列的流水、库存、动销率、库销比、齐码率；同期对比期可自定义 | `references/r03_sales_stock_descente.md` |
| `r03_sales_stock_kolon` | **可隆 KOLON** | R03-任意时间段销存结构分析 | KOLON 商品/SKU 级销存，SKC 按门店/办事处/区域/全国四级口径，含同期款对比 | `references/r03_sales_stock_kolon.md` |
| — | — | 指标含义字典（流水/达成/连带率/试衣率怎么算） | 用户问指标定义、需甄别相近指标时 **Grep 查** | `references/metrics-glossary.md` |

> **品牌归属**：迪桑特(DESCENTE)——日报/月报/销存结构；可隆(KOLON)——日报/月报/销存结构。两品牌各三个内置报表，一一对应。
> MAIA（8 个）、FILA（7 个）及迪桑特/可隆的会员、小票、售罄率等专报都是下方「已接入的新报表」（spec 路径）。

> **两类报表**：表内 6 个为**内置**报表，模板直接 `report: <报表 key>`；其余新报表的连接知识由其指引的
> 「报表连接 spec」小节承载，模板改为内联 `report_spec` 块（从该小节原样复制，形态见工作流第 2 步）。
> MCP 对二者一视同仁——新报表接入是纯文档动作，不需要改服务端。

> **已接入的新报表（26 个，指引含 spec + 已验证坑）**：指引在 `references/` 同名 md，模板按第 2 步内联 report_spec 查询。
>
> | 品牌 | 报表 key（括号内为指引标题里的名称） |
> |---|---|
> | **迪桑特 3** | `sell_through_rate_descente`（售罄率，周报/预警日报在用）、`receipt_analysis_descente`（小票分析）、`member_order_product_descente`（会员订单商品分析） |
> | **可隆 8** | `ecom_daily_kolon`（电商销售日报）、`new_store_tracking_kolon`（新开店追踪）、`receipt_analysis_kolon`（小票分析）、`member_dashboard_kolon`（会员 dashboard 指标）、`miniapp_guide_settlement_kolon`（小程序-导购结算）、`calltask_kolon`（私域 CALLTASK）、`private_settle_detail_kolon`（私域导购结算明细）、`promo_goods_sales_stock_kolon`（广宣品销存结构） |
> | **MAIA 8** | `r01_product_maia`（零售商品分析）、`r02_gripper_maia`（零售抓手分析）、`m01_inventory_maia`（库存结构分析）、`c01_channel_maia`（渠道报表）、`er01_ecom_orders_maia`（电商订单分析）、`er02_shop_traffic_maia`（电商店铺流量流水）、`er03_product_traffic_maia`（商品流量流水）、`er04_promotion_maia`（推广效果分析） |
> | **FILA 7** | `r03_gripper_fila`（零售四大抓手·固定同期）、`r04_store_product_fila`（店铺商品零售·天/货号）、`r06_holiday_product_fila`（节假日商品零售）、`m01_inventory_fila`（库存结构分析）、`m04_sell_through_fila`（售罄率分析）、`m05_assessed_sell_through_fila`（考核售罄率）、`c01_channel_fila`（渠道运营分析·不含租售比） |
>
> 品牌专属报表**只能用该品牌账号**查——BI 权限按「账号 × 页面」分配（2026-12-03 实测：迪桑特/可隆账号查
> MAIA 报表、MAIA 账号查可隆日报，均返回 1004 无权访问）。

> **自加报表的发现规则（通用）**：`references/` 目录下凡含「报表连接 spec」小节的 md 都是
> 可查报表——上表未列出的，按文件名路由（`<key>.md` 对应 spec 的 `key`）。接入新报表只会
> **新增**这类文件（anta-bi-onboard 流程），不修改本文件，故工具更新（update_agent apply）
> 不会丢失任何自加报表。

两个零售日报共享同一 BI 页面、字段体系相近；区别：DESCENTE 卡有商品品牌筛选、客流指标更全，KOLON 卡多试衣指标、挑战目标、店效分级维度。其余三个报表各自独立页面。

## 查询工作流（5 步）

0. **开工预检**：MCP 工具不可用/会话未注册 anta-bi（`Unknown MCP server` / `No MCP server is registered`）时**不阻塞任务**——改用直连通道（脚本随本 skill 分发，在项目根目录运行）：`python .magic/skills/anta-bi/scripts/anta_mcp_call.py export_report --args '{"username": "<工号>", "template_yaml": "<模板>"}'`（submit_feedback 同理；端点自动从当前项目向上找 `.mcp.json`，可用 `--url` 覆盖）。返回文本与 MCP 工具一致。
1. **路由**：按品牌/需求从上表选报表，Read 对应指引（单次最多读 1 个）。
2. **编制/复用模板**：按指引选维度/指标/筛选/日期拼 YAML，字段名必须与指引**逐字一致**（中文全名）。**模板复用**：正式报表任务（会沉淀 plan、重复执行）的模板编制成功后**保存到 `workspace/<报告名>_<报告id>/templates/<模板名>.yaml`**（日期等易变参数留注释占位），此后读取该文件、只改参数再传工具，不重新编制；临时探查才内联。格式见指引，示例：
   ```yaml
   report: retail_daily_kolon
   rows: [日历日期]
   metrics: [流水, 流水同期, 流水同比]
   filters:
     - { name: 渠道品牌, values: [KOLON] }
   dynamic_params:
     开始日期-户外-R02: "2026-08-03"
     结束日期-户外-R02: "2026-08-09"
   ```
   新报表（指引含「报表连接 spec」小节）用内联 spec 块替代 `report` 行，其余键不变：
   ```yaml
   report_spec:                        # 整块从该报表指引原样复制
     key: new_store_tracking_kolon
     card_name: 新开店追踪表
     page_id: f61508f44232c46be9f61d99
     card_id: e56bdeed7b88b44b1ac10ca0
     # dynamic_params / field_source_cdid / har_fields_file 视指引内容携带
   rows: [日历月份]
   metrics: [月流水本期]
   ```
   **模板写法硬规则**（服务端 1.3.0 起写错会返回带位置和示例的 `模板错误`；旧服务端报 `未知错误: TypeError`，按同一规则改）：
   - `rows`/`columns`/`metrics` 是**字段名列表**；`filters` 是**列表**（`{字段名: [值]}` 映射写法 1.3.0 起自动归一，旧服务端会 TypeError）。
   - **页面上的控件（日期/区间选择器）= 动态参数**：`dpId`/`sourceCdId` 取自指引 spec 的 `dynamic_params`，**值写在模板顶层** `dynamic_params:`，不要写成 `params:`/`controls:`/`page_filters:`——这类键服务端不认（1.3.0 起告警、旧版静默忽略），结果是按页面默认区间查询。指引进 `dynamic_params` 条目里自带的 `value` 自 1.3.0 起作为默认值生效，顶层给了值以顶层为准。
   - **区间筛选**用 `filter_type: BT` + 起止两个值（1.3.0 起；如 ER04 的 `统计日期`）；默认 `IN` 是精确匹配，两个值不等于区间。
   - `limit`/`offset` 只影响卡片查询，**CSV 导出恒为全量**；控行数用日期窗口/筛选。
   - **多值筛选后核对「返回键数 = 请求数」**：2026-11-06 有反馈 R03 传 158 个货号只回 136 个、无报错，分批后全量返回（维护者 12-03 复测 40 / 158 个值、含 3 维度 × 3 个月窗口均全量返回，**未复现**）。出现缺失时先排除「该值在窗口内本无数据」「行级数据权限」，仍缺失就分批（每批 ≤20 个值）重查对比，并报 `issue` 附模板。
   - **同期/配货季/考核日类日期参数必须显式传**：漏传按页面默认值（T-1、当月、当年等）查询，不报错；缺同期字段的报表（售罄率专报）用「改结束日期为去年同期」二次查询。
   - **可隆区域枚举 2026-11 改名**：西北→陕甘、香港→港澳、青海→青宁；**旧名筛选静默返回空**。筛选前先 `rows: [区域]` 取当前值域，不要照抄旧模板里的区域名。
3. **调用 MCP 工具 `export_report`**：**只有 5 个入参** `username` / `template_yaml` / `password` / `dom_id` / `output_name`。日常**只传 `username`（工号）+ `template_yaml`**。`password` 仅在该账号**首次登录或登录失败**时补传（首次可向用户索取，之后服务端记住密码并自动复用）；`dom_id`/`output_name` 一般不传。工具**不落盘、不返回文件路径**——没有 `output_file_path` 之类的参数，传了也不会生效，落盘由本端做（第 4 步）。
4. **返回结果**：导出是异步任务，数秒~1 分钟（遇 BI 瞬时错误服务端会自动重试，最长再加约 1 分钟）。返回**文本**有四种形态，逐个判别后落盘：
   - **裸 CSV 文本**（最常见）。
   - **被平台客户端 JSON 包裹**：拿到的是 `{"content": "CSV..."}` 这样的 JSON 字符串。
   - **平台转存的 JSON 文件路径**：结果太大时客户端自动落盘，返回里只剩一句提示（如
     `full result was saved to a JSON file. Path: /app/.runtime/mcp_outputs/export_report-xxxx.json`）。
     读该文件，CSV 在 `obj["result"]["content"]`（内容块列表，取各块 `text`；有的客户端再包一层 `data`）。
     ⚠ 同一 run 多个大结果会生成**多个随机文件名**的文件——按内容里的品牌/报表标记校验归属，并确认文件
     修改时间是本次的（2026-11-02 有实例只看返回 ok 就沿用上一轮旧文件，看板静默用了旧窗口数据）。
   - **SSE 流式响应**（自己写 HTTP 直连时才会遇到）：长响应分多个 event，按 `\n\n` 切分解析会截断
     （`Unterminated string`）——用流式逐行收集 `data:` 行；`anta_mcp_call.py` 已内置正确解析，优先用它。

   落盘前先解包（**只做文本处理，不触发任何查询**）：
   ```python
   import json, re, pathlib

   def unwrap(text):
       """裸 CSV / JSON 包裹 / 平台转存的文件路径 → CSV 文本。"""
       s = text.strip()
       m = re.search(r"(Path:\s*|^\s*)(\S+\.json)$", s) if "\n" not in s else None   # ① 只返回了文件路径
       if m and pathlib.Path(m.group(2)).is_file():
           s = pathlib.Path(m.group(2)).read_text(encoding="utf-8")
       if s.startswith("{"):                                                        # ② JSON 包裹 / 文件内容
           try:
               o = json.loads(s)
               if isinstance(o.get("data"), dict): o = o["data"]                    # 兼容 {data: {result: …}}
               if isinstance(o.get("result"), dict): o = o["result"]
               if isinstance(o.get("content"), str): return o["content"]             # {"content": "CSV…"}
               if isinstance(o.get("content"), list):                                # [{"type": "text", "text": …}, …]
                   return "".join(b.get("text", "") for b in o["content"] if isinstance(b, dict))
           except Exception:
               pass                                                                 # 不是 JSON 包裹，原样使用
       return text
   ```
   **纪律：先把拿到的文本原样落盘到 `out/<报告名>/<run>/raw_response.txt`，再在本地解包成 CSV；解包失败绝不允许重新调 export_report**（那会重复触发 BI 导出任务），只对已有文本做格式处理。每次导出后核对：①CSV 表头与请求的 metrics 一致（KOLON 系会静默丢列）；②返回行数/主键数符合预期（多值筛选偶发丢行、行级数据权限）；③日期范围（rows 含日期维度时）；④**CSV 行序不保证稳定**（BI 侧行为：同一查询两次导出的行顺序可能不同，2026-12-03 实测新旧服务端均如此）——跨 run 比对、追加合并、按主键关联前先排序，不要按行号对齐。解包后以 markdown 表格/摘要向用户呈现关键数据；数据量大时先汇总再展示。
5. **反馈上报**：每次导出后调 MCP `submit_feedback` 报 `skill_call`（title=`<报表 key> + 动作`；context 放 `report`/`rows 数`/`metrics 数`/`返回行数`/`status`/`耗时秒`）。**约定**（服务端会归一并统计，缺项会被追问）：
   - `skill_call` **必带 `report`（报表 key）和枚举 `status`**：`ok` / `partial`（部分成功，body 写明缺什么）/ `failed` / `blocked`（权限、服务端不可达等外部原因）/ `recovered`（补推成功）。一次调了多个报表 → `report` 用数组。
   - **补推**历史日期的数据：`context` 带 `event_date: "YYYY-MM-DD"`（数据所属日），否则会被统计成当天的新增。
   - 查询失败或触发本文件排错对照任一条 → 改报 `issue`（含错误串与解法）；**持续故障只报一次**（如服务端挂起、钉钉登录态失效），恢复后补一条 `recovered`，不要每个任务重复报。
   - 用户口头澄清了某字段口径/报表要求 → 顺手报 `field_note`（title=字段名）/ `report_note`（title=报表 key + 主题），写**结论**而非对话过程。
   - **不要写入邮箱、手机号、密码、API key、具名个人绩效**（服务端会把邮箱脱敏为 `***@***`）。
   - 失败不阻塞：按 AGENTS.md 反馈义务补推。

## 排错对照（对应工具返回的错误串）

- `需要密码: ...` → 该账号首次登录或凭证失效且无本地密码，向用户索取后补传 `password`
- `登录失败...账号密码可能错误或触发验证码` → 账密错或触发验证码，向用户确认后重试
- `模板错误: ...缺少 report 字段` → template_yaml 里漏了 `report`
- `模板错误: 未知报表 'xxx'` → report key 不在内置 6 个。目标报表的指引若含「报表连接 spec」小节 → 去掉 report 行、改内联 report_spec 块；若确为内置报表 → 核对拼写（可选值=路由表）
- `模板错误: 模板缺少报表标识...` → 模板既无 report 也无 report_spec；内置报表写 report 字段，新报表从指引复制 report_spec 块
- `模板错误: report_spec 无效...` → spec 块缺 page_id/card_id、动态参数缺 dpId、har_fields_file 路径不存在等；回该报表指引「报表连接 spec」小节逐键核对后原样复制
- `模板错误: 模板 'filters' 必须是…` / `模板错误: 模板 'metrics[2]' 必须是字段名字符串` / `模板错误: 模板 'dynamic_params' 必须是映射` / `模板错误: 模板含 export_report 不支持的键 ['params']` → **模板写法问题**，报错里带位置和正确示例，按第 2 步「模板写法硬规则」改。旧服务端（< 1.3.0）遇到同类写法报 `未知错误: TypeError: string indices must be integers` 之类，原因和改法相同。（「不支持的键」仅在服务端设了 `ANTA_MCP_STRICT_TEMPLATE=1` 时报错，默认只在服务端日志告警、照常查询）
- `未知错误: <异常类型>: <消息> @ 文件:行号 函数 ← 文件:行号 函数` → 服务端未归类异常，`@` 后是服务端代码位置（1.3.0 起）。消息含 `TypeError`/`KeyError`/`AttributeError` 的，先对照第 2 步硬规则检查模板键的类型；其余把整串（含 `@` 位置）报一条 `issue`，不要对同一下模板反复重试
- `凭证失效: ...` → 缓存的 JWT 已过期且自动恢复失败（JWT 14 天有效期；新会话首次调用会自动恢复，**会话中途失效不恢复**）。处置：原样重跑一次命令；仍失败则补传 `password`
- `查询/导出失败: POST https://datav.anta.com/api/export/file/common/... -> 500` 或消息含 `httpx`（连接中断/读超时）→ BI 下载接口瞬时故障。服务端 1.3.0 起对 5xx/断连自动重试 3 次（退避 2s/5s）并自动重新触发一次导出；仍失败 → 等 30 秒重跑同一命令，一般即恢复。连续多次仍失败再报 `issue`
- **MCP 连接失败 / `Server disconnected` / `RemoteDisconnected` / `RemoteProtocolError` / `Empty reply from server`（HTTP 000 / curl 52）** → **服务端进程挂起**（TCP 端口可达但 HTTP 空响应；2026-10-23 曾挂起约 62 小时、11-02 约 108 分钟，均靠重启进程恢复，不会自愈）。处置：①不要在同一下模板上反复重试、不要反复重注册 MCP；②报**一次** `issue`（标题含「MCP 服务端挂起」+ 时间），不要每个任务重复报；③部署机的看门狗（1.3.0 配套脚本，由所有者安装）一般 3~5 分钟内自动重启，稍后重试；④恢复后补一条 `recovered`，并按各任务的 run 规则补跑停摆期间的数据
- `查询/导出失败: 导出任务失败`，且该卡片在页面元数据里 `isDsReadable: false` → BI **该数据集对当前账号没有导出权限**（页面能看、不能导出 CSV；与 1004 不同，页面可访问、查询能发起）。换有导出权限的账号，或请 BI 管理员开「数据集导出」权限；模板怎么改都没用，改用替代报表聚合
- `字段未找到...` → 字段名与 BI 不一致，核对该报表 reference 清单
- `查询/导出失败: 卡片查询错误，错误详情: None.get` → metric 名写错或该字段不在卡片配置态
- `查询/导出失败: 导出任务失败` → 多为选了该卡片不可导出的指标（KOLON 常见，见各报表指引「已知缺陷」）；逐个减指标定位坏指标
- `查询/导出失败: ... /api/page/... -> 500: error_code=1004 无权访问/无授权权限` → BI 服务端该账号无此报表页面权限（非模板/字段问题；权限按 账号×报表 分配）。处置：①向项目所有者确认权限矩阵/换有权限账号（矩阵由所有者在部署侧维护）；②该账号可见页面清单由项目所有者在部署机收集；③必要时由项目所有者联系 BI 管理员开权限
- **查询成功但区域行少 / 区域筛选返回空表头** → 账号**行级数据权限**受限（如仅华东区；2026-09-03 实测 2024071793 查迪桑特日报区域仅返回华东 1 行、筛华北返回空表头）。与 1004 页面权限不同：查询不报错但数据**静默缩减**，极易当全国数据交付。处置：采集前先 `rows [区域]` 查一次核对区域覆盖；确认账号数据范围向项目所有者查询
- **返回表头少于请求的 metrics** → 缺的指标被服务端**静默丢弃**（不报错！）。每次导出后必须核对 CSV 表头与请求 metrics 一致，缺列就换指标（KOLON 常见，如同比类/客流类）
- **筛选的值多、返回键数少于请求数** → 先排除两件事：①请求的值在该窗口内本来就没有数据（`rows: [该字段]` 不带筛选查一次值域）；②行级数据权限（见上）。2026-11-06 有过一次 R03 传 158 个货号只回 136 个的反馈（分批后全量；维护者 12-03 复测未复现）。排除①②后仍缺失：分批（每批 ≤20 个值）重查，并报 `issue` 附模板
- **返回的日期范围不是请求的区间** → 日期参数没传或没生效（见第 2 步硬规则：值写顶层 `dynamic_params`、参数名逐字照指引）；`rows` 里加日期维度直接核对
- **换日期后结果不变 / 同比列为空 / 当月库存列全 0** → 页面默认值在生效或该报表固有口径（R03 当月窗口库存恒 0，分母改用售罄率专报快照）；见各报表指引「实测坑」
- **怀疑日期筛选没生效** → 临时把 rows 改成 `[日历日期]` 查一次，直接看返回的日期范围
- **落盘的 CSV 里混着 JSON 转义（`\r\n`、文件开头是 `{"content"`）** → 平台客户端把结果 JSON 包裹了一层，属正常现象；按工作流第 4 步先落盘原始返回再本地解包，**不要重新查询**
- `未授权...` → 调 MCP 时没带 `Authorization: Bearer <ANTA_MCP_API_KEY>`（服务端已启用令牌时）

## 上下文纪律（重要）

- **禁止整读** `references/metrics-glossary.md`（指标定义很长）；查指标用 Grep 关键词定位。
- 报表指引每次查询只读需要的 1 个；SKILL.md 本身不展开字段清单。

## 备注

- MCP 服务与字段解析（fdId）在项目 `anta-scrap`（`anta-mcp`）内，本 skill 无需关心。
- 本地调试用项目内 `anta-cli`（非本 skill 范畴）。
- 要**新增可查询报表**（有 HAR/查询参数）→ 用 `anta-bi-onboard` skill（**纯文档接入**：写含「报表连接 spec」小节的指引即可生效，不改服务端、不需重启），本 skill 不承载接入流程。

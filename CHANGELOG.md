# 更新日志

本项目的用户可见变更按版本记录。版本号真源在根目录 `VERSION`（pyproject 动态读取）。
已配置的部署实例用 `python scripts/update.py check` 对比版本、`apply` 快进更新——
`check` 只读可定时跑，`apply` 需人确认；详见 `docs/SCHEDULED_REPORTS.md`「版本更新检查」。

**兼容约定（上游自律，保证各部署实例安全更新）**：

- BI 报表 key 只新增、不改名不删除；
- skill 指引文件只新增、不重命名；
- 🔴 破坏性变更必须在本文件标注并附迁移说明。

影响范围图标：🔴 需重启 MCP 服务端 ｜ 🟡 需用户动作（如重装依赖）｜ 🟢 无感（更新即生效）

## [1.4.1] - 2026-12-04

修复巡店报表的静默截断问题（使用端反馈）：后端对表格查询有 **100 行硬上限**
（total 恒 ≤100、翻页取不到第 101 行、无截断标记），实测安踏/可隆等品牌全国门店
真实数远超 100（可隆真实 236 家、安踏+斐乐约 1.4 万家）。

🔴 **服务端（需重启 MCP 生效）**

- **`query_store_inspection` 新参数 `fetch_all`**：按 城市→触顶城市×品牌→商圈 三阶段
  自动并发拆分取全量（实测可隆 236 家 vs 截断 100），每行注入「城市」列，`capped_splits`
  报告仍触顶的切片；与 geo/distance 互斥；约 1~4 分钟。
- **新参数 `name_keyword`**：门店名称/商场子串过滤（如「大洋」）；存在性判断配 fetch_all 用。
- **触顶告警**：单页查询 total 触 100 时返回体带 `truncation_warning`，杜绝静默截断。
- 旧调用方式（不传新参数）行为不变；探针新增 `--full` fetch_all 断言（9 断言）。
- 已知平台限制与数据质量问题（坐标错填/缺失填 0/目标偏低等，含给 BI 平台方的接口层
  修复建议）记录于 `captures/mbi_report_743/README.md`。

🟢 **使用端（私密 skill，本地更新）**

- `anta-store-inspection` SKILL.md 新增「100 行截断纪律」：存在性/计数类问题必用
  fetch_all 或拆分，禁止拿单次查询当全量下结论；补数据质量提醒与配方④（找店一条命令）。

## [1.4.0] - 2026-12-04

新增移动 BI（mbi.anta.com）集团巡店报表（rptId 743，门店经营总览，2026 年累计口径）的查询能力。
**对既有使用端完全无感**：纯增量（新工具 + 新独立 skill），既有工具/模板/CSV 契约零变化；
工具已存在但使用端不装对应 skill 就不会感知（隐藏报表机制）。

🔴 **服务端（需重启 MCP 生效）**

- **新工具 `query_store_inspection`**：移动 BI 集团巡店报表查询（门店清单 28 字段 + 附近 N 公里
  坐标查询 + KPI 商场数/门店数），服务账号 2015030199 集中出数，调用端无需自身权限；
  `caller_id` 仅留痕（~/.anta_scrap/mbi_query_log.jsonl）。入参与字段说明见独立 skill。
- **新模块 `anta_scrap/mbi/`**：移动 BI 登录链（CAS client 100048 → OC code →
  `/prod-api/admin/api/login` iamCode 三件套换 JWT，UA 绑定）+ 查询客户端 + 凭证缓存
  （~/.anta_scrap/mbi_credentials.json，与 datav 凭证分文件）。751/750 token 失效自动重登重试一次。
- 接口抓包与踩坑记录：`captures/mbi_report_743/README.md`；回归探针 `scripts/mbi_probe.py`（8 断言）。

🟢 **使用端（按需安装，不装无感）**

- 新独立 skill `anta-store-inspection`（**私密 skill：不入上游仓库、不进 update_agent 白名单**，
  由维护者私有渠道分发拷贝，见其 INSTALL.md）：安装后门店相关问数（周边门店/商圈对比/城市门店
  清单/店型结构/商场盘点）首选 `query_store_inspection`。**可独立使用**：自带 `anta_mcp_call.py`
  副本与 MCP 注册说明（`claude mcp add` 命令 + `.mcp.json` 形态，服务器键名固定 `anta-bi`），
  不依赖 anta-bi skill 是否安装。
- `anta-bi` skill 零改动；agent_setup 体系零改动。

## [1.3.0] - 2026-12-03

来源：2026-10-19~12-03 使用端反馈日志复盘（约 1,400 条、38 个上报账号）。**使用端无需同步更新**——服务端改动向后兼容：
`/mcp` 路径、两个工具的名字与入参、CSV 内容都不变；原本会失败的模板写法变宽松；报错文案只在原本就失败的路径上变化。
唯一会改变既有模板结果的点：`report_spec.dynamic_params` 条目里的 `value` 原先被丢弃，现在作为默认值生效。

🔴 **服务端（需重启 MCP）**

- **BI 瞬时错误自动重试**（`export.py`）：下载接口 5xx/断连最多 3 次（退避 2s/5s），轮询遇断连继续等待到时限，
  下载仍失败且预算允许时自动重新触发一次导出；4xx（模板错误、1004 权限）不重试。最坏总耗时仍低于平台 600s 超时。
- **模板校验**（`templates.py`）：`filters` / `dynamic_params` / `rows·metrics` 等写法错误，从
  `未知错误: TypeError: string indices must be integers` 变为带位置与示例的 `模板错误: 模板 'filters' 必须是…`；
  `filters` 额外接受映射形 `{字段名: 值或列表}` 与单个 `{name, values}`；`filter_type: BT` 区间筛选透传到 BI
  （ER04 按日期区间取数已实测：`2026-10-01~10-07` 精确 7 天）。23 份既有模板的 `template_to_params` 输出与改动前完全一致。
- **`report_spec.dynamic_params` 条目的 `value` 生效**作为默认值（顶层未给时；顶层给了以顶层为准）。
- **`GET /health`** → `{"status":"ok","version","uptime_s","pid"}`；设了 `ANTA_MCP_API_KEY` 时同样要带
  `Authorization`（否则 401）。进程挂起时端口仍可达但 HTTP 无响应，所以探活要看这一层。
- **`submit_feedback` 服务端归一**（不拒绝任何提交）：`context.status` 同义词归一为
  `ok|partial|failed|blocked|recovered`（原文存 `status_raw`）；`skill_call` 缺 `report` 时按标题前缀推断并标
  `report_inferred`；带 `context.event_date` 时写入该日文件；邮箱脱敏为 `***@***`；username 非工号形态时返回串末尾提示。
- 未归类异常的返回串末尾附服务端代码位置 `@ 文件:行号 函数 ← 文件:行号 函数`，便于使用端报 issue。
- 模板/spec 里出现不支持的键（`page_filters` / `page_params` / `control_params` / `controls` / `params`）：
  默认只在服务端日志告警、照常执行；设 `ANTA_MCP_STRICT_TEMPLATE=1` 才报错。新环境变量 `ANTA_FEEDBACK_DIR`（反馈目录覆盖，测试用）。

🟡 **部署机（需人工动作）**

- `start_anta_mcp.bat` **key 为空拒启**（它监听 0.0.0.0，不再默认开放模式）；本地调试要开放须显式
  `ANTA_MCP_ALLOW_OPEN=1`。**部署前把 `ANTA_MCP_API_KEY` 设为用户级持久环境变量**（否则 bat 会等键盘输入，
  看门狗拉起的新窗口也会卡住）。
- 新增 `scripts/mcp_watchdog.py`：每 60 秒 `GET /health`，连续 3 次无响应 → 留现场（`~/.anta_scrap/watchdog/incident-<时间>.txt`：
  占端口 PID、进程树、启动时间）→ `taskkill /F /T` 结束整条启动链 → 以新控制台窗口重启 bat → 等恢复并记日志。
  针对 10-23（约 62 小时）与 11-02（约 108 分钟）两次靠人工重启才恢复的挂起。安装见 `docs/SCHEDULED_REPORTS.md`「SOP 4」。
- 新增 `scripts/feedback_stats.py`（反馈日志统计，只读）：按日/数据所属日/类别/账号/报表/状态汇总、去重、
  status 归一、识别服务端挂起区间。

🟢 **skill 与文档（`update_agent apply` 分发，无感）**

- `anta-bi/SKILL.md`：「已接入的新报表」更新为全部 26 个（MAIA 8 / FILA 7 / 迪桑特 3 / 可隆 8，含品牌账号硬边界——
  跨品牌查询实测 1004）；`export_report` 只有 5 个入参、不落盘（没有 `output_file_path`）；返回四种形态与可直接用的解包函数；
  模板写法硬规则（页面控件=动态参数、值写顶层；区间用 BT；日期参数必传；可隆区域改名）；反馈写法约定；
  排错对照新增：模板写法错误、`未知错误 … @`、`凭证失效`、下载接口 500、服务端挂起（只报一次 issue）、`isDsReadable=False`。
- 指引修正（均为维护者 2026-12-03 真实导出核实）：R03-迪桑特 `商品品牌` 值域必须带前缀（`迪桑特-大货/高尔夫/儿童/BLANC`，
  旧示例写 `迪桑特` 返回 0 行）；日报 `连带率同比` 的请求名是 `连带率同比_1`（CSV 列名仍为 `连带率同比`）；
  ER04 `统计日期` 支持 `filter_type: BT`；可隆区域枚举 2026-11 改名（西北→陕甘、香港→港澳、青海→青宁，旧名静默返回空）；
  可隆日报没有「商品品牌」字段（加了导出 FAILED）、`城市` 维度 FAILED 用 `城市_映射`；售罄率专报
  `入库售罄率开累` 有还原/未还原 O2O 两版、小类/中类维度补记、只认 `结束日期-户外-R02`；会员 dashboard
  「多数指标有同期变体，并非全部」；小票分析日期值写顶层 `dynamic_params`、filters 是列表。
- **未复现项如实标注**：「IN 值 >20 丢行」（三次复测 158 个值全量返回）、「内置 retail_daily_kolon 忽略日期参数」
  （内置与 spec 结果一致）、「小票分析小类维度 FAILED」（复测正常）。
- `anta-bi-onboard`：补「免 HAR 接入」方法（页面元数据在线探索，sourceCdId=选择器卡片自身 cdId）与「使用端自加报表回流」要求；
  `bi-report-rerun`：重跑四项自检（窗口一致性、累加 vs 直查对账、层级合计断言、拼接口径一致）；
  `bi-report-build`：必问的五项展示口径；`hamilton-report`：低基数同比、合计行取 BI 上层级、比率用加权。
- 使用端 `AGENTS.md` 反馈义务同步（`skill_call` 必带 report + 枚举 status、`event_date`、持续故障只报一次、不写邮箱/具名绩效）；`USAGE.md` 报表速查改完整清单、FAQ 加服务端不可达 / 1004 / 数据范围。
- 维护者文档：`SCHEDULED_REPORTS.md` 按日志重建任务矩阵（16 个例程，含账号与主/备通道）；SOP 3 更新
  （授权码 900 秒 × 2 轮、`invalidParameter.authCode.notFound`、`image_upload_failed`、连续 ≥3 天切备用通道——
  11-16 起东北区日报已改邮件主通道）；新增 SOP 4「服务端应用层挂起」、SOP 5「定时未唤醒 / 清洗回退」；
  自检清单补 BI 结算回补取证（单日 ≥0.5% 先取证）、星期错位、周一错峰。`ACCOUNT_PERMISSIONS.md` 补 10~12 月观察、
  数据集级导出权限（`isDsReadable=False`）、品牌专属账号；`PAGE_DISCOVERY.md` 默认页示例更正为 1.2.2 对调后的值。

## [1.2.8] - 2026-12-01

- 🟢 新增报表指引 `member_order_product_descente`（迪桑特会员订单商品分析，spec 路径接入，验证账号 服务账号 1385118；
  54 次真实导出验证：27 个指标全量巡检（CSV 表头与 alias 映射逐字一致）+ 18 个筛选逐项实测 + 指引 spec 原文终验 3 项）：
  订单 × 商品行级成交明细 + 会员视角指标（新老客 / 会员等级 / 人均消费 / 客单 / 高卡级占比 / 儿童新客），99 个配置态维度
- 🟢 **实测沉淀**（已写入指引）：
  ① **两个日期参数 `开始日期-户外会员` / `结束日期-户外会员` 每次必传**——缺省宏是 10 年窗口，不传等于 2016 年以来全量；
  这两个参数不在普通参数选择器卡里，藏在卡片 `dsInfo.config.dynamicParameters`，由页面「会员付款日期」日历控件的
  `settings.asFilter.columnMappings` 喂值（**只有日历控件、没有参数卡的页面也能这样接入**）；
  ② **明细级查询必须叠加筛选**（单日订单×货号全量导出 191 秒后响应中断 `IncompleteRead`），聚合查询 4~17 秒；
  ③ 字段名坑：`付款日期 ` 带尾随空格、新老客维度请求名是 `member_new_old_cust1`、43 个字段 CSV 列名为别名；
  ④ 页面「会员注册日期」日历是字段区间（BT），执行器不支持，只能导出后按 `会员注册时间` 列过滤
- 🟢 页面元数据与筛选值域留档 `captures/descente_onboard/`
- 🔴 无服务端代码变更，无需重启 MCP；使用端 `update_agent` 更新后即可用新报表

## [1.2.7] - 2026-11-30

- 🟢 **新增 FILA 品牌 7 个报表指引**（`anta-bi/references/`，全部 spec 路径接入，验证账号 FILA 同事 2018110665；
  共 302 次真实导出验证：851 个配置态指标全量巡检（CSV 表头与 alias 映射逐字一致）+ 139 个筛选逐一实测 + 指引 spec 原文终验 11 项）：
  - `r04_store_product_fila`（R04-店铺商品零售(天/货号)：天×货号×门店明细，96 指标 + 33 筛选）
  - `r03_gripper_fila`（R03-零售四大抓手(固定同期)：小票结构/鞋服配组合/客单目标，364 指标；**纯门店级、无商品维度**）
  - `r06_holiday_product_fila`（R06-节假日商品零售：营销活动期销售，66 指标；无日期参数，小时参数值须为字符串）
  - `m01_inventory_fila`（M01-库存结构分析：库存快照 10 指标，仅结束日期参数）
  - `m04_sell_through_fila`（M04-售罄率分析：累计售罄 56 指标，本期+同期两个日期参数）
  - `m05_assessed_sell_through_fila`（M05-考核售罄率：上市后 7~150 日窗口 126 指标，无日期参数）
  - `c01_channel_fila`（C01-渠道运营分析(不含租售比)：门店级渠道月报 133 指标，月参数值为完整日期）
- 🟡 **新品牌账号首次使用**：FILA 报表需用有 FILA 页面权限的工号（如 2018110665）查询，`username` 传该工号即可
  （该账号凭证已在服务端缓存，免密）；其它品牌账号无这些页面权限
- 🟢 **FILA 系列实测沉淀的通用坑**（已写入 7 份指引）：
  ① **行/筛选/指标只能用卡片配置态名字**——页面筛选器绑定的维度表名字（渠道品牌名称/大类名称/业务区域名称/CMS门店代码…）必 FAILED，
  spec 已把「配置态名字 → 页面选择器」映射好，筛选直接写配置态名字；
  ② **筛选值以主数据集实际值域为准**——页面选择器候选读的是维度表，与实际值域不同（门店类型明细实际 `正价店`、选择器却显示 `京东/代销店`），照搬候选值静默返回空，先 `rows: [维度]` 查值域；
  ③ 明细级报表不筛=全量（R04 3 天 57 万行/391 秒、M04 38 万行/322 秒）；
  ④ C01 月参数必须完整日期（`"2026-10"` 静默空）、R06 小时参数值必须是字符串、R03 无 `销售金额`（用 `本期销售金额`）且有 3 个维度名带前导空格
- ⚠ **M05 只能查最新一期**：数据集 `数据日期` 仅昨天一天，页面期别选择器绑定维度表走执行器 FAILED——历史期目前取不到（需页面切换期别的 HAR 才能支持）
- 🟢 页面元数据与筛选值域留档 `captures/fila_onboard/`（7 页 JSON + 字段清单 + 选择器真值）
- 🔴 无服务端代码变更，无需重启 MCP；使用端 `update_agent` 更新后即可用新报表

## [1.2.6] - 2026-10-29

- 🟢 新增报表指引 `promo_goods_sales_stock_kolon`（可隆广宣品任意时间段销存结构分析，spec 路径，7 轮真实导出验证 + 指引 spec 原文终验）：5 指标（销售数量/库存数量/实物库存数量/在途库存数量/赠送率）+ 63 配置态维度 + 11 个实测可用筛选
- 🟢 实测沉淀两条口径坑：**库存是快照口径只挂最新快照日**——查库存结束日期必须设到最新一天，按「日历日期」维度查库存除快照日外全 0（应用结构维度店仓/大类/大区）；**商品主数据侧筛选跨数据集 FAILED**（商品大类/商品中类/产品系列不可用，货号/性别/商品品牌可用，商品结构收窄改用 rows 维度导出后过滤）
- 🟢 标注迪桑特姊妹页（`x64ed563b…`）与本页 spec 不通用（渠道品牌仅 DESCENTE，指标 15 个不同）
- 🔴 无服务端代码变更，无需重启 MCP；使用端 `update_agent` 更新后即可用

## [1.2.5] - 2026-10-26

- 🟢 新增 4 个可隆报表指引（`anta-bi/references/`，全部 spec 路径 + 真实导出冒烟，页面元数据推导法接入）：
  - `member_dashboard_kolon`（会员dashboard指标自定义：466 配置态指标/23 维/14 筛选；无日期参数，时间靠 周期×周期类型×统计类型 筛选；7 个指标缺 fieldFormat 不可用）
  - `miniapp_guide_settlement_kolon`（小程序-导购结算·导购卡：24 指标，指标名自带周期口径（日/周/月/年），时间不可调；配置态指标 fieldFormat 全缺但实测可导出——常规定律例外）
  - `calltask_kolon`（私域CALLTASK：42 指标全部可用，时间走 任务下发月份 YYYYMM；alias 坑 任务类型名称→任务类型）
  - `private_settle_detail_kolon`（私域导购结算明细：行级明细 29 维 5 指标，单大区+品类导出即 50 万字符，必带筛选；alias 坑 结算_货号→货号）
- 🟢 **沉淀通用坑「数字形态筛选值必须加引号」**：`values: [202610]`（int）不报错但**静默返回空**，必须写 `values: ["202610"]`——已写入全部 6 个相关指引（含小票分析两份交叉补记）
- 🟢 会员指标业务口径留档 `captures/可隆会员相关指标定义.xlsx`（15 个报表域 667 行；dashboard/CALLTASK 指引已引用）
- 🔴 无服务端代码变更，无需重启 MCP；使用端 `update_agent` 更新后即可用新报表

## [1.2.4] - 2026-10-16

- 🟢 新增 8 个 MAIA 品牌报表指引（`anta-bi/references/`，spec 路径接入，验证账号 2024070158；
  全部端到端终验——用 workspace 模板文件走完整加载→导出，CSV 表头与请求字段逐字一致）：
  - `r02_gripper_maia`（R02-零售抓手分析：同店/目标达成/客流转化，126 指标 + 4 日期参数）
  - `r01_product_maia`（R01-零售商品分析：商品结构/款号货号明细，36 指标，货号粒度单日 ~2.2k 行）
  - `m01_inventory_maia`（M01-库存结构分析：在途/在仓/财务库三口径 21 指标；
    **库存快照口径——仅结束时间参数，无开始时间**）
  - `c01_channel_maia`（C01-渠道报表：月度渠道全貌/店效坪效/开关店改造，141 指标；
    **年月参数格式 YYYY-MM**）
  - `er01_ecom_orders_maia`（ER01-电商订单分析：订单/换货/退单+退货率，48 指标；
    **日期类型参数**可选 出入库时间/支付时间/创建时间）
  - `er02_shop_traffic_maia`（ER02-店铺流量流水：GMV/UV/PV、会员老新客、抖音分渠道，88 指标）
  - `er03_product_traffic_maia`（ER03-商品流量流水：商品漏斗+推广效果；**单日全量 ~7.2k 行，
    务必用日期窗口+筛选收窄**）
  - `er04_promotion_maia`（ER04-推广效果分析：费用/展现/点击/成交/ROI/CPC/CPM，17 指标；
    **无日期动态参数**——页面为日历区间控件、模板过滤器仅支持 IN，按「全量导出（229 行）
    + 本地按 统计日期 切片」交付；API 层 BT 区间实测可用，待 executor 支持 `filter_type`
    透传后可升级为服务端区间过滤）
- 重点坑（均已写入各指引）：**C01 字段名陷阱**——行/筛选凡用维度表名字（店铺名称/店铺编码/
  店铺等级/店铺类型明细）必然导出 FAILED，必须用主数据集名字（门店名称/门店编码/门店等级/
  门店类型明细），空结果时可能侥幸成功易误判；**列名映射多**——指标 CSV 列名=alias
  （ER02 50 个、M01 17 个、C01 10 个、ER01 9 个、ER03 7 个），核对表头前先看各指引映射表；
  MAIA 账号页面发现 `/api/user/menu` 返回 1004，已走候选页验证兜底（实测正常）
- 🟢 无服务端代码变更，无需重启 MCP；使用端 `update_agent` 更新后即可用新报表
  （各指引「报表连接 spec」小节可直接复制）。workspace 资产目录 8 个（模板+plan）、
  `captures/maia_onboard/` 页面元数据与连接 truth 留档一并入库

## [1.2.3] - 2026-10-12

- 🟢 新增报表指引 `receipt_analysis_kolon` / `receipt_analysis_descente`（KOLON 与迪桑特小票分析，`anta-bi/references/`）：spec 路径接入，小票/子订单粒度明细。可隆 10 指标 + 26 筛选 + 2 日期参数、迪桑特 12 指标（多 `导购人数`、`26-BLANC外套-销售数量`）+ 22 筛选 + 2 日期参数全部实测；迪桑特侧实测**非配置态维度任务 FAILED**、**导出列名可能为 alias**（零售门店编码→门店编码），两条坑已写入指引并交叉提醒可隆侧。字段池指标缺 fieldFormat 不可用、双数据集同名字段已设 default_ds_id 消歧。查询过程 HAR 留档 `captures/小票分析-可隆.har`、`captures/小票分析-迪桑特.har`（可隆真实 page_id 为 24 位 `w3f8213abbaf84ebbb742849`，URL 手输易多字符）
- 🔴 无服务端代码变更，无需重启 MCP；使用端 `update_agent` 更新后即可用新报表

## [1.2.2] - 2026-09-27

重大更正：**KOLON 日报「客流/试衣/派生同比/店效分级/挑战类不可用」的根因是页面实例，非字段限制**。
用户提供网页导出 HAR 揭示：旧默认页 `ne63f6cf` 卡片配置异常（跨数据集/缺 level，导出不物化），
而 `e71d78d5` 页（候选页，用户网页所在）同 card_id 一切正常——对照实测客流（进店客流 863,465/
成交率 5.65%）、试衣（7,567 人次）、派生同比、店效分级 A/B/C 行、挑战目标（列名 alias「挑战
流水目标」）全部返回。2026-08-19 以来的「已知缺陷」结论据此作废并改写。

- 🟢 `retail_daily_kolon` 指引 spec 的 page_id 对调至 `e71d78d5`：使用端更新后，客流/试衣/
  店效分级/挑战类**即刻恢复可用**（走 spec 路径）；已知缺陷节改写为页面实例差异说明 + 实测对照表
- 🔴 内置子类 `page_id` ↔ `candidate_page_ids` 对调（同上）：**需部署重启 + 清理部署机
  `~/user_page_mappings.json` 中本报表缓存映射**（缓存优先于默认页，旧缓存仍会路由到坏页面）；
  完成前内置 key 查客流/试衣仍可能丢列，过渡期一律走 spec 路径
- 网页导出 HAR 已归档 `captures/零售运营分析-日报-KOLON 网页导出_20260927.har`（truth 留档）

## [1.2.1] - 2026-09-24

- 🟡 **新增存量实例升级引导 `agent_setup/UPGRADE_PROMPT.md`**：早期配置的实例没有
  update_agent.py（无法自助更新），项目所有者把该文件发给存量 agent 按步执行一次
  （浅克隆→合并覆盖→写版本标记），即升级到最新并**获得自助更新能力，此后不再需要**。
  含升级前自查（自加报表指引会保留；改过 SKILL.md/AGENTS/USAGE 的先自行备份——本次
  无基线不自动备份）。已用 v1.0.0 旧布局模拟实例全链路验证（自加报表/产物保留、
  升级后 check 显示已是最新）

## [1.2.0] - 2026-09-24

自加报表（anta-bi-onboard 产出）在更新下的零丢失保障：

- 🟢 **根治路由入口丢失**：onboard 流程不再修改 anta-bi SKILL.md 路由表（上游分发文件，
  更新会被整文件覆盖）——改为 SKILL.md 新增「自加报表通用发现规则」：`references/` 下凡含
  「报表连接 spec」小节的 md 都是可查报表，按文件名路由。接入新报表 = 只新增一个文件，
  结构上不可能被更新丢失；存量已被覆盖丢失路由行的孤儿指引同样由此救活
- 🟢 **update_agent.py 新增本地修改备份**（基线快照机制）：每次 apply 后记录全部安装文件
  sha256 到 `.magic/update-baseline.json`；下次 apply 时本地 hash ≠ 基线 = 用户改过该文件
  → 覆盖前自动备份到 `.magic/update-backup/<旧版本>_<时间戳>/` 并列出，供手动合并改动。
  覆盖 SKILL.md/AGENTS.md/USAGE.md 等一切分发文件的本地定制
- 🟡 存量实例注意：首次跑新版 apply 时没有基线，**无法检测/备份此前做过的本地修改**（只建立
  基线，之后才有保护）——若你在 SKILL.md/AGENTS.md 里加过路由行或定制规则，第一次更新前
  自行留一份副本；自加报表指引是新增文件，不受此限制

## [1.1.0] - 2026-09-24

使用端视角整备：使用端 = 按 INIT_PROMPT 配置的其他 AI agent（浅克隆后只装五个 skill +
AGENTS/USAGE 到 `.magic/skills/`，纯 MCP 客户端，无 scripts/docs/.git）。

- 🟢 **直连逃生通道首次真正可达使用端**：`anta_mcp_call.py` 移入 anta-bi skill（`scripts/`）随分发；
  端点探测改为从 agent 项目根向上找 `.mcp.json`，兜底默认部署端点
- 🟢 **新增使用端更新器** `anta-bi/scripts/update_agent.py`（check/apply）：临时浅克隆通道对比
  版本标记；apply 白名单覆盖五个 skill + AGENTS/USAGE，**保护性覆盖**（上游已删而你自加的
  报表指引/skill 保留并列出）；workspace/、out/、feedback-pending.jsonl、.mcp.json、凭证零触碰
- 🟢 INIT_PROMPT 配置完成即写入版本标记（`.magic/skills/anta-bi/VERSION`）
- 🟢 SKILL.md 第 0 步直连路径与 1004/行级权限排错处置改为使用端可达口径（权限矩阵向项目所有者确认）
- 🟢 AGENTS.md 新增「工具版本与更新」小节；USAGE.md「九、版本与更新」改使用端命令
- 🟢 部署形态定位写入 CLAUDE.md（服务端部署源 + 使用端分发源两重身份，功能必须随 skill 分发）
- 🟡 **存量已配置实例**：拿不到新 INIT_PROMPT（它不入 git）——由项目所有者重新分发一次
  INIT_PROMPT，或在使用端手动 `git clone --depth 1` 拷一次 `.claude/skills/anta-bi/scripts/`
  到 `.magic/skills/anta-bi/scripts/` 并写入 VERSION 标记；之后即可自助 check/apply
- 🔴 无服务端代码变更，无需重启 MCP

## [1.0.0] - 2026-09-23

首个带版本与更新机制的发布（此前变更见 git log）。

- 🟢 新增版本与更新机制：`VERSION` + 本文件 + `scripts/update.py`（check/apply）+ `scripts/check_update.bat`
- 🟢 新增 `scripts/anta_mcp_call.py`：MCP 会话未注册 anta-bi 服务器时的 JSON-RPC 直连通道（仅标准库，端点自动读 `.mcp.json`）
- 🟢 新增 `docs/SCHEDULED_REPORTS.md`：例行/定时报表任务运维手册（5 任务矩阵 + MCP 未注册/Bearer/dws 三类故障 SOP + [补推] 约定）
- 🟢 新增 3 个新报表指引（`anta-bi/references/`）：`sell_through_rate_descente`（售罄率，6 坑）、`ecom_daily_kolon`（电商日报，5 坑）、`new_store_tracking_kolon`（新开店追踪）
- 🟢 字段坑沉淀：迪桑特日报「迪桑特」行=4 子品牌汇总（求和翻倍）、可隆月报品牌大区维度导出 FAILED（线上拆分走 R03）、同店增长基数必须用「同店流水同期」、可隆客流同比命名（`月进店客流同比` 不带"人次"）、DUALIS 系列大写精确匹配等
- 🟢 `bi-report-rerun` 交付自检新增迪桑特日报双筛断言（防漏筛翻倍复发）
- 🔴 `mcp_server.py` 启动校验 `ANTA_MCP_API_KEY`：`${...}` 占位符 / `smenc:` 密文形态**拒绝启动**（提示用 env-manager set_env 存真实 key）。**更新后需重启 MCP 生效**；占位符部署须先存真实 key 再重启
- 🔴 导出任务 FAILED 自动重试 1 次（`export.py:trigger_and_poll`，查询幂等；1004/字段错误等确定性失败不重试）。**需重启 MCP 生效**，对调用方透明

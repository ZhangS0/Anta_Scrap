# 例行/定时报表任务运维手册

2026-09 起系统进入例行化运营。本手册的任务矩阵与 SOP 按 **2026-10-19~12-03 反馈日志**重建
（约 1,400 条反馈、38 个上报账号）。故障处置遵循一条铁律：**数据链路与推送链路解耦**——
采集/聚合/HTML 生成成功即算任务主体完成，推送失败单独补推，不重跑查询。

## 任务矩阵（2026-12-03 按日志重建；账号为反馈里实际出现的取数账号）

| 任务 | 频率/时间 | 报告 id | BI 查询量 | 取数账号 | 主交付通道 | 备用通道 |
|---|---|---|---|---|---|---|
| 经营预警日报（迪桑特/可隆各一份） | 每日 09:00 | a7k3 | 18-28 次（两品牌日报三窗口 + 店铺月累 + 新开店 + R03 今年/去年 + 售罄） | 2025121342（11 月起；10 月为 2015030199） | 钉钉正式群推送（HTML） | 产物归档 run 目录 |
| 东北区迪桑特×可隆日报（四表：品牌级/办事处级 × 单日/月累 + 年累 + 拼接图） | 每日 09:00（定时任务 id 968174747992829952） | 各品牌销售情况整理 | 7-10 次 | 2018040015 | **邮件**（Exchange REST NTLM，4 附件；11-16 起） | 钉钉（11-11 起登录态失效，待补发清单 `feedback-pending.jsonl`） |
| 迪桑特 vs 可隆日流水对比长图（原「迪桑特华北日流水日报」，11-24 起改版） | 每日 22:00 | — | 2-10 次 | 2024121683 | 钉钉群发（长图） | 产物留档 |
| 鞋通报每日跟进（晨间 / 15 点实时 / 22 点三档） | 每日 09:00 / 15:00 / 22:00 | — | 每档 1-4 次（retail_daily_kolon、receipt_analysis_kolon） | 2024021172 | 钉钉（截图 + 文字 / HTML） | — |
| 迪桑特业绩追踪表 | 每日 08:30 | descente_perf_tracking_k7m2 | 4-8 次 | 2013030096 | HTML / xlsx | — |
| 可隆业绩追踪表 | 每日 09:00 | — | — | 2013030096 | HTML / xlsx | — |
| KOLON 销售 MTD 日报（kolon-mtd-daily：mtd_region / mtd_trend） | 每日 09:0x | amqk | 2-4 次 | 2021070678（10-22 起观察；此前 1385118 于 12:0x） | HTML → `D:\AI构建\KL日报` | — |
| 可隆华东每日完整看板 / 可隆华东日报 | 每日 09:00 | kolon_full_report / kolon_east_daily_rpt1 | 41-46 次 | 2023072116（11 月起；9 月的 8a3f 任务账号 2023090512 + 1385118，10-19 后未再出现） | 钉钉本人 + 群（HTML） | — |
| 迪桑特华东区月度流水达成（9 模板）+ 年累 KPI 对比 | 每日 09:00 随日报滚动 | descente_east_aug_9ai9 / kpi_compare_ytd_p5om | 9 模板分 3 批 | 1385118 | HTML | — |
| 迪桑特周报（descente-weekly-report skill） | 每周一 09:00 | — | 31 组查询 | 2024061301 | 合订 HTML | — |
| 迪桑特 WAR ROOM 双周拐点看板 | 双周（复用周报 run） | descente_war_room | 10 次 | 2024061301 | HTML | — |
| 可隆&迪桑特华北对比分析周报 | 每周一 10:00 | — | 20-38 次 | 2022062107 / 2026030868 | 钉钉群 + xlsx | 产物落盘待补发 |
| 可隆华北流水预算达成周报（预算版 / 计薪版） | 每周一 | kolon_huabei_monthly_budget_60ur / kolon_dst_same_store_m8k2 | 13 份 CSV | 2025082007 | 钉钉群 + HTML | — |
| 可隆华东店铺开关改清单周报 | 每周一 10:00 | — | 少量 | 2023090512 | HTML | — |
| 周会-兄弟品牌达成对比 | 每周一 09:00（定时任务 id 960549243671556096） | a8f3 | 4 次 | 全国口径账号 | HTML | — |
| 迪桑特月度经营仪表盘 | 每月（25 日前后非整月版 + 次月初整月版） | — | ~20 次 | — | HTML | — |

> 「—」= 反馈里未记录，不臆测。新任务/换账号请让 agent 在 `report_note` 里带上定时任务 id 与取数账号，
> 维护者据此更新本表。

## 故障 SOP

### 1. 会话未注册 anta-bi MCP（历史最高频：9/4、9/6、9/7、9/16 四次）

- **现象**：`No MCP server is registered for the current chat` / `Unknown MCP server: anta-bi` / `server not found`
- **根因**：MCP 按会话注册；`message_schedule` 定时会话不注入 `mcp_servers.json`（平台侧 client_config 来源问题），部分交互会话也只注入了 integrated_code_mode
- **处置**：改用直连通道 `python .magic/skills/anta-bi/scripts/anta_mcp_call.py export_report --args '{...}'`（端点自动读 `.mcp.json`，等价 MCP 调用，见 anta-bi skill 工作流第 0 步）；治本需平台侧在定时会话的 client_config 注入 mcp_servers.json（平台配置项，非本仓库代码）
- **上报**：报 issue，title 加 `[补推]` 前缀

### 2. Bearer 鉴权阻断（9/4-9/7 连续 3 期）

- **现象**：所有调用返回 `未授权：缺少或错误的 Authorization 头`；`mcp_servers.json` 里 Authorization 为字面量 `${ANTA_MCP_API_KEY}` 未替换，或本地仅存 `smenc:` 密文无明文
- **处置**：真实 key 必须走 `env-manager set_env` 持久化（个人级即可），**绝不把 key 写进报告、模板或对外输出**；服务端现已对占位符/密文形态启动即拒（`mcp_server.py:_api_key_config_error`，2026-09-23 起）
- **注意**：重启 MCP 服务端前确认 key 为真实明文，否则服务拒启（这是有意设计）。**1.3.0 起**服务端 key 为空也拒启
  （需显式 `ANTA_MCP_ALLOW_OPEN=1` 才允许开放模式），部署机须把 `ANTA_MCP_API_KEY` 设成用户级持久环境变量

### 3. dws 钉钉登录态过期（9 月 4 次；**11-11 起连续 23 天以上**，推送阻塞最久的一次）

- **现象**：`dws auth status` 为 `authenticated:false / reason=token_refresh_failed`；上传报
  `旧版登录态无法由当前认证服务刷新` / `MCP token exchange failed: invalidParameter.authCode.notFound`；
  token 失效时图片消息报 `image_upload_failed`（是登录态问题的下游症状，不要单独排查上传）
- **根因**：设备流授权需人工扫码，`message_schedule` 是非交互源。实测两轮授权码各等 **900 秒**无人扫码，
  `context deadline exceeded`（exit_code=2）
- **处置**：
  1. 定时任务里**最多试 2 轮**即停止（无人值守环境下再试无意义）；**不要每天重试、每天报一条 issue**
     （11-16~11-30 同一故障被报了 10 条「连续第 N 天失败」的 issue）——持续故障只在**第一天**报一条 issue，
     之后每天在交付用的 `report_note` 里把推送环节标 `blocked` 即可；
  2. 交付物照常归档，写 `feedback-pending.jsonl` 待补发清单（文件 + MD5）；
  3. **连续 ≥3 天未恢复 → 切换备用通道**，不要继续空等：11-16 东北区日报实测
     `mail.anta.com` 的 Exchange REST API（NTLM 认证）可用，`POST /api/v2.0/me/sendmail` 可带 4 个附件，
     已改为邮件主通道；切通道的决定与收件人须由用户在交互会话里确认；
  4. 在**交互会话**里提醒用户执行 `dws auth login --device --profile "<profile>:<工号>"`；授权后只补
     「上传 + 推送」，**不重跑查询**。
- **预防**：每日任务自检加 `dws auth status`；授权有效期按实际观察约 1-2 周，到期前 3 天在推送消息里提醒

### 4. MCP 服务端应用层挂起（10-23 ~62 小时、11-02 ~108 分钟；🔴 部署机故障）

- **现象**：使用端所有调用 `Server disconnected` / `RemoteDisconnected` / `RemoteProtocolError` /
  `Empty reply from server`（curl 52，HTTP_CODE=000）；**TCP 端口可达**但 `/mcp`、`/`、`/health`
  一律空响应。进程卡死而非退出，所以「端口通」不代表活着。期间 `submit_feedback` 也发不出，
  维护者收不到任何实时信号
- **根因**：Windows 部署机 `start_anta_mcp.bat` 控制台窗口启动、无保活；具体卡死点未定位
  （2026-12-03 起 `/health` 与看门狗的现场文件用于下次取证）
- **处置**：
  1. **使用端**：不要在同一模板上反复重试、不要反复重注册 MCP；报**一次** issue（标题含
     「MCP 服务端挂起」+ 时间）——10-23 那次同一故障被各任务累计报了 20 多条 issue，信息量只有一条；
     恢复后补 `recovered`，并按各任务的 run 规则补跑停摆期间的数据
  2. **部署机**：关闭旧 bat 窗口 → 重新双击 `start_anta_mcp.bat`（10-23 那次就是这样恢复的，不会自愈）
- **预防（1.3.0）**：装看门狗 `scripts/mcp_watchdog.py`——每 60 秒 `GET /health`（设了 key 时带 key，
  401 也算存活），连续 3 次无响应 → 留现场（`~/.anta_scrap/watchdog/incident-<时间>.txt`：占端口 PID、
  进程树、启动时间）→ `taskkill /F /T` 结束整条启动链 → 以**新控制台窗口**重启 bat → 等恢复并记日志。
  两次重启最小间隔 300 秒（防重启风暴），重启后 120 秒内未恢复记失败并告警
  ```bat
  :: 手动验证（项目根目录）：0=存活 1=挂起
  .venv\Scripts\python.exe scripts\mcp_watchdog.py --once --dry-run
  ```
  **开机自启**（bat 控制台形态下推荐「启动」文件夹，任务在登录会话里运行，拉起的 bat 窗口才在桌面可见）：
  `Win+R` → `shell:startup` → 新建 `anta_mcp_watchdog.bat`：
  ```bat
  @echo off
  cd /d "C:\path\to\Anta_Scrap"
  .venv\Scripts\python.exe scripts\mcp_watchdog.py --port 8002
  ```
  或用任务计划程序（**必须 `/IT` 且用登录用户**——用 SYSTEM 跑读不到用户级环境变量
  `ANTA_MCP_API_KEY`，拉起的新窗口会卡在输入 key 的提示上；创建登录时触发的任务可能需要管理员权限，
  不行就用上面的启动文件夹）：
  ```bat
  schtasks /Create /SC ONLOGON /IT /TN "AntaMCPWatchdog" /F /TR "cmd /c cd /d C:\path\to\Anta_Scrap && .venv\Scripts\python.exe scripts\mcp_watchdog.py --port 8002"
  ```
  可选：设环境变量 `ANTA_WATCHDOG_WEBHOOK`（钉钉群机器人地址）后，挂起/恢复会推送到群里。
  前提：部署机已把 `ANTA_MCP_API_KEY` 设为用户级持久环境变量（脚本启动与每次重启前都会检查）。

### 5. 定时任务未唤醒 / 采集不完整导致清洗回退（使用端，11-19、11-30 各一次）

- **现象 A（未唤醒）**：09:07 定时消息已投递但容器没被唤醒（进程 00:37 已退出、09:34 才重启），
  当天没有任何脚本执行——**无反馈、无报错、无产物**，最隐蔽
- **处置 A**：发现时手工补跑当天 run；`report_note` 标 `[补跑]` 并带 `event_date`。维护者用
  `python scripts/feedback_stats.py --by day` 看某例行任务哪天没有记录即可发现断档
- **现象 B（清洗回退）**：采集中途断连（`IncompleteRead`、600s 超时）后续跑成功，但因采集中断没写
  `_meta.json`，清洗脚本回退用了**前一天**的数据日，报告日期错一天
- **处置 B / 加固**：清洗前断言 meta 的数据日 == 期望报告日，不等就停下报错，而不是静默取旧文件；
  断点续跑成功后补写 meta。服务端 1.3.0 起对 BI 下载接口 5xx/断连自动重试 3 次并自动重触发一次导出，
  此类中断会明显减少

## [补推] / [补跑] 约定

任务当期失败、事后恢复补跑时，feedback 的 title 统一加 `[补推]`（只补推送）或 `[补跑]`（重新采集）
前缀，body 写明补跑的口径窗口与最终交付物，context 带 `run` 与 `event_date`（数据所属日）。这样维护者
统计时能把「当期失败」与「补交付」对上，且补推不会被算成当天的新增产出。

## 反馈纪律（例行任务）

- **持续故障只报一次** issue（服务端挂起、登录态失效、权限缺失都是「状态」不是「事件」）；恢复报一条
  `recovered`。每天一条「连续第 N 天」的 issue 没有信息量，还会把 issue 统计淹掉
- `skill_call` 必带 `report` 与枚举 `status`（`ok|partial|failed|blocked|recovered`）；一次查多个报表用数组
- 不写邮箱、手机号、具名个人绩效

## 任务自检清单（每个例行任务通用）

1. 采集前：`dws auth status` 检查（有推送环节的任务）
2. 采集后：核对 **CSV 表头 = 请求 metrics**（静默丢列）、**返回行数/主键数符合预期**（多值筛选偶发丢行、
   行级数据权限静默缩数据）、**日期范围覆盖预期**（rows 含日期维度时直接看）
3. 迪桑特日报类查询：确认含 `渠道品牌=DESCENTE` + `商品品牌=迪桑特` 双筛（漏筛流水翻倍，2026-09-04
   定时任务复发过；2026-11-23 再验：单筛 9,053.62 万正好是双筛 4,526.81 万的两倍）；可隆日报**没有**
   「商品品牌」字段，加了这个筛选导出会 FAILED
4. 聚合后与上一 run 交叉核对重叠日数值：单日偏差 <0.5% 属 **BI 结算回补**（T+1 尾差，方向多为向上），
   以最新为准并在脚注披露；**≥0.5% 或方向反转先取证**（间隔 1 分钟复拉两次确认稳定、判断是一次性回补
   还是持续漂移）再决定是否交付/重发。实例：10-29 单日 +212.5 万/+9.92%（T+1 早晨未结算完整）；
   双 11 后 11-01~03 上调 +4.23% / +0.66% / +2.02%，当日暂停交付、取证确认一次性回补后次日沿用修订值。
   累加类指标与 BI 直查对账，缺直查文件不得静默回退到累加值
5. **单日同比注意星期错位**：同期 = 去年同日历日，跨年星期会错开（周一 vs 周日）。单日同比要叠加
   「去年同星期日均」校验或标注（11-02 周一同比 -36%、12-01 -33%/-40% 都是错位造成的假跌）
6. 交付后：`submit_feedback` 报结果；失败按上面 SOP 处置并 `[补推]`/`[补跑]` 回填
7. **周一上午错峰**：周一 09:00~10:00 同时跑着 6 个周报类任务 + 全部日报，BI 最慢（11-30 采集两次
   `IncompleteRead`、一次 600s 超时）。周报类任务尽量排到 10:30 以后，或采集步加大超时、做断点续跑

## 版本更新检查（check 可定时，更新永远需人确认）

两个视角两套工具，按部署形态选用：

- **使用端 agent 项目**（工具装在 `.magic/skills/`）：`python .magic/skills/anta-bi/scripts/update_agent.py check [--json]`
  ——临时浅克隆上游对比版本标记，只读不碰本地；apply 为保护性覆盖（只更新五个 skill +
  AGENTS/USAGE，workspace/自加内容零触碰）。
- **本仓库（维护者/部署机，完整 git clone）**：`python scripts/update.py check [--json]`
  ——git ff 更新语义，含服务端代码，apply 后需重启 MCP（见 CHANGELOG 🔴 标注）。

定时接入两例：

- **agent 平台（使用端）**：message_schedule 每日一次
  `python .magic/skills/anta-bi/scripts/update_agent.py check --json`，本地版本 ≠ 上游版本
  才向用户播报并询问是否 `apply`；一致则静默结束。
- **部署机本地**：双击 `scripts\check_update.bat` 手动查；要定时就挂任务计划程序
  （程序：`c:\path\to\Anta_Scrap\scripts\check_update.bat`，触发器：每日任意时间）。

## 维护者：日志统计

```bash
python scripts/feedback_stats.py --since 2026-10-19 --until 2026-12-03          # 总览 + 按日
python scripts/feedback_stats.py --by day,report --since 2026-11-01            # 按日 + 按报表
python scripts/feedback_stats.py --by user,status --top 15                     # 按账号 + 按状态
python scripts/feedback_stats.py --issues --outages --since 2026-10-19         # issue 清单 + 服务端挂起区间
python scripts/feedback_stats.py --since 2026-11-01 --json                      # 机器可读
```
`--by` 可选 `day`（写入日）/`event-day`（数据所属日，取 `event_date`）/`category`/`user`/`report`/`status`，
逗号分隔多选。只读脚本，自动去重（10 秒窗口内的重复提交）、归一 status、按标题前缀推断缺失的 report、
拆分多报表数组。**服务端挂起期间连 `submit_feedback` 都发不出**——某天记录数骤降为 0（如 10-24、10-25）
本身就是服务端不可用的信号。

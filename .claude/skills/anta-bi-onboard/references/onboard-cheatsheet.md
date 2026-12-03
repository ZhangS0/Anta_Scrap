# BI 接入关键约定速查（onboard 报错时读）

提炼自项目 `CLAUDE.md`，只列接入新报表会踩的坑；系统细节以 CLAUDE.md 为准。

1. **凭证 header 必须是 Base64**：`user-id`/`x-dom-id` 都是 base64 值（如 `Z3VhbmJp`=guanbi），
   由 `client.py` 自动注入，子类不用管——但手工 curl 验证时必须带 Base64 形态。
2. **所有 `/api/*` 请求必须带 referer**：`client.py` 自动注入；不在 `/api/page/...` 路径上的
   接口（如 task 轮询）要显式传 `referer: https://datav.anta.com/page/{page_id}`。
3. **filter / dynamicParams 的 sourceCdId 不在页面元数据里**：必须从 HAR/请求负载写进指引
   「报表连接 spec」小节的 `field_source_cdid` / `dynamic_params`（调用方模板内联进 report_spec）；
   缺失时 BI 报 `卡片查询错误，错误详情: None.get`。
4. **配置态 metric 必须透传 raw**：HAR 字段项（`templates/specs/<key>.har_fields.json`，由 spec 的
   `har_fields_file` 指向；或 `har_fields` 内联）原样进索引（`FieldDef.raw`），精简掉
   `fieldFormat` 等属性会触发 None.get。
5. **响应有三种形态**：标准 `{result, response}`；带 `raw-backend-response: TRUE` 头的包装态；
   任务接口裸态（`status` 在顶层）。`client._check_ok` / `poll_task` 已兼容，新代码别破坏。
6. **导出三步走**：`POST /api/write/file/{card_id}?typeOp=CSV` → 轮询 `GET /api/task/{id}` →
   `POST /api/export/file/common/{id}`（body 带 downloadFileName/time）。
7. **KOLON 系报表静默丢指标**：不支持的指标不报错、只从 CSV 表头消失；冒烟后必须核对表头。
8. **字段名逐字一致**：模板写中文字段名，运行时 `report.field(name)` 解析 fdId；
   同名异数据集用 `default_ds_id` 优先，仍歧义时 `field(name, ds_id=...)` 显式指定。

## 免 HAR 接入（页面元数据在线探索；2026-10~12 已用于 MAIA 8 + 可隆 8 + FILA 7 + 迪桑特会员）

流程仍是 SKILL.md 的四步，只是第 1 步的输入换成**报表页面 URL**（含 24 位 page_id）+ 该品牌有权限的账号。
页面元数据接口本身就是足够的 truth 来源，不需要 `har_fields` 数据文件。

- **拉元数据**：`resolve_credentials(工号, None, None)`（已存账号免密码）+ `client.get_json("/api/page/{page_id}")`，
  响应留档 `captures/<批次>/`。批量接入时写个临时脚本一次拉全部页面，再逐份成文。
- **主数据卡片** = `content.meta.chartMain` 存在的那张（名字多与页面同名；批量时取 zoneData 字段最多的），
  其 `zoneData.{row,column,metric}` 即配置态字段清单。`metric_aliases`（name≠alias）就是
  「请求名 → CSV 列名」映射，**必须写进指引**，否则核对表头会误判丢列。
- **sourceCdId / 动态参数不用抓包**（第 3 条的补充）：页面上的 SELECTOR 卡片，
  `content.source.field` 给筛选字段绑定（fdId+dsId），`content.parameter` 给 dpId/valueType，
  **sourceCdId 就是选择器卡片自身的 cdId**。selectorType 有 `DS_ELEMENTS`（字段筛选）与
  `CALENDAR`（日期单值/区间控件）两种；CALENDAR 的值仍写模板顶层 `dynamic_params`。
- **只有日历控件、看不到其它参数时**：查 columnMappings 与 `dsInfo.config.dynamicParameters` 找隐藏参数。
- **取值域**：筛选器合法值可 `POST /api/selector/{cdId}/data`（body
  `{"fieldQuery":{"offset":0,"limit":40}, ...}`）探测，列表按新到旧排序、最新值在 offset 0。
  冒烟前先 `rows: [筛选字段]` 查一次值域，再带筛选对比行数确认筛选真的生效。
- **数字形态的筛选值必须写成带引号的字符串**（int 静默返回空）；多值筛选后核对返回键数 = 请求数
  （有过一次大批量丢行的反馈，维护者复测未复现）。
- 跨表同名字段若用了非主数据集的名字 → 导出直接 FAILED（不是丢列）；先用无筛选对照查询区分
  「字段问题」与「限流/卡顿」。
- 页面发现接口（`/api/user/menu` 等）对 MAIA 账号返回 1004 属正常，spec 里 page_id 写死即可。
- 终验要用**模板文件本身**走 load_template → export 全流程（别只测内联模板）。

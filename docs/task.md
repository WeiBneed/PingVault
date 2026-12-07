# SubRadar 开发进度与精密切片提交清单（Task Tracker）

> [!IMPORTANT]
> **大厂级防模糊研发纪律与 AI 强制执行铁律（每次新对话必读）**：
> 1. **章节精准制导（Section Pinning，严禁泛读盲写）**：开始任何子步前，**必须先按该子步标注的 `📖 必读锚点` 精读** `docs/engineering_spec.md` 对应章节与 `docs/prototype.html` 精确行号区间（必要时回查 `docs/mvp_spec.md`），100% 严格对齐表字段、`snake_case` 接口契约、标准错误码与 CSS/SVG 参数，**严禁简化交互、严禁篡改契约、严禁用简易样式敷衍**。
> 2. **小步高内聚闭环（3～5 文件硬上限）**：全项目拆分为 **14 个精密切片子步（`M1.1 ～ M4.4`）**，每步仅聚焦 **3～5 个核心业务文件（约 300～600 行）**。**每次仅执行当前未完成的 1 个最小子步（如 `M1.1`）**，跑通准出门禁（DoD）并勾选 `[x]` 后，**立即停止跨步编码**，向用户汇报改动摘要与验收结果，提示执行本地 `git commit`（每完成一个大里程碑提醒 `git push`），获用户确认后再进入下一子步。
> 3. **安全防泄密红线**：主干 `main` 开发，提交前强制核验 `git status`，严禁将 `.env`、`data/*`（仅保留 `data/.gitkeep`，严禁提交 `.master_key` 与 `*.db`）、`node_modules/`、`frontend/dist/`、`.venv/` 纳入版本库。
> 4. **代码可审阅性与关键中文注释**：新建或修改核心模块、ORM/Schema、业务组件与重要函数时，**必须同步编写简明准确的中文模块头职责说明与关键边界注释**（重点交代算法边界、安全豁免、并发锁、精度处理与非直观设计原因，严禁逐行复述语法的无意义废话注释），方便人工 Code Review 快速审查。

---

## 准出门禁速查命令（Definition of Done）

* **后端子步门禁（必跑）**：
  * 静态检查：`.venv\Scripts\ruff.exe check backend`（零告警）
  * 自动化测试：`cd backend && ..\.venv\Scripts\pytest.exe -v`（100% 通过，必须使用 `tmp_path` 与 Mock 隔离，严禁污染 `data/` 或依赖外网）
* **前端子步门禁（必跑）**：
  * 类型检查与构建：`cd frontend && npm run build`（内含 `vue-tsc --noEmit && vite build` 零报错，零外部 CDN 运行时依赖）

---

## [x] 阶段 0：产品定稿与工程规范基线（已推送 `origin/main`）
- [x] 完成产品范围定稿（`docs/mvp_spec.md`）、工程实施圣经（`docs/engineering_spec.md`）与高保真交互原型（`docs/prototype.html` + `docs/assets/`）
- [x] 配置防泄密 `.gitignore`，初始化本地 `main` 分支并推送至远端仓库（Commit `9246343`）

---

## [x] M0：工程初始化与基础设施底座（已提交 `34f84ca`）
- [x] 根目录与环境模板：`.env.example`、`data/.gitkeep`、一键开发脚本（`scripts/dev.ps1` / `scripts/dev.sh`）
- [x] 后端底座（`backend/`）：`FastAPI` + `pyproject.toml` + `config.py` + `logging.py`（正则脱敏）+ `exceptions.py` + `locks.py` + `security.py`（`AES-256-GCM`）+ `ssrf.py` + `database.py`（SQLite WAL + FK）+ 7 张核心表 ORM 与 `0001_initial_schema.py` + `/api/v1/health` + 28 项核心单测全绿
- [x] 前端底座（`frontend/`）：`Vite + Vue 3 + TS + Pinia + Router + Tailwind` + 常驻 `<OceanBackground />` + 侧栏/顶栏毛玻璃骨架（含本机实时日期+星期）+ 5 路由空壳与健康探活

---

## [x] M1：订阅账单、退订模板库与总览大盘（共 3 个精密切片）

### [x] M1.1：后端模板库、离线汇率、订阅滚动与大盘/种子 API
- **📖 必读锚点**：`engineering_spec.md` **§4.2(表1/表7)**、**§5.1–§5.2**、**§5.5(demo/seed & reset)**、**§6–§7**、**§9.1**、**§11.2(第5条)**、**§12.4**
- **📂 核心改动边界（后端）**：`services/templates_data.py`、`services/fx_service.py`、`services/subscription_service.py`、`services/backup_service.py`（先实现 Demo 种子与重置）、`schemas/subscription.py`、`schemas/dashboard.py`、`api/v1/subscriptions.py`、`api/v1/dashboard.py`、`api/v1/system.py`（挂载 demo 路由）
- **🎯 防模糊关键红线**：
  - [x] 内置完整 **18 个高频国内外服务模板**（含 `aliases` 别名词典、默认币种/金额、分步中文退订指引与官方 `http/https` 外链校验）
  - [x] `fx_service.py` 支持 6 币种（`CNY/USD/EUR/HKD/JPY/GBP`）异步拉取、`app_settings` 缓存与断网静态汇率无缝兜底，全链路 `Decimal` 运算
  - [x] `subscription_service.py` 实现月末安全截断自动滚动（如 `1月31日 -> 2月28/29日`、闰年 `2月29日`）及 `is_trial=True` 跨到期日自动转正置 `False`；`GET /dashboard/summary` 与 `GET /subscriptions` 查询前自动触发过期校准
  - [x] `POST /api/v1/demo/seed` 非空库未传 `force=true` 返 `409 DATA_NOT_EMPTY`，确认后一次性注入演示**订阅 + 待确认草稿 + 异常探针与历史点**；`DELETE /api/v1/demo/reset` 校验 `{"confirm_text": "RESET"}`
- **✅ 准出门禁**：新增 `tests/test_subscription_rollover.py` 与 `tests/test_m1_api.py` 全部通过，`ruff check backend` 零告警
- **🔖 本地提交**：`feat(m1.1): implement templates, offline FX, subscription rollover and dashboard API`

### [x] M1.2：前端动效/图表公共组件与总览大盘页
- **📖 必读锚点**：`engineering_spec.md` **§2.2**、**§5.1**、**§10.1–§10.2**；`prototype.html` **L123-L215**（翻页牌与电流边框 CSS）、**L440-L460**（`splitFlapHTML`）、**L558-L575**（`donutSVG`）、**L620-L770**（`renderDashboard`）
- **📂 核心改动边界（前端，仅 5 个业务组件/页面）**：扩展 `types/api.ts` & `stores/appStore.ts`；新建 `components/common/SplitFlapText.vue`、`components/common/ElectricBorderCard.vue`、`components/common/EmptyStateCard.vue`、`components/charts/DonutChart.vue`；重写 `pages/DashboardPage.vue`
- **🎯 防模糊关键红线**：
  - [x] `<SplitFlapText />` 逐字符拆分（`.` `,` `/` 空格走紧凑无底槽 `.flap-dot`），`:value` 更新时**仅对发生变化的字符位**触发 `480ms` 3D X 轴翻转与 `45ms` 错峰延迟，拒绝整串闪烁重渲染
  - [x] `<ElectricBorderCard />` 严格实现 `none / warn / danger / cyan` 四态 `conic-gradient` 旋转边框，**健康卡片严禁滥用电流边框**
  - [x] `<DonutChart />` 纯原生 SVG `<circle stroke-dasharray>` 实现，支持鼠标悬停扇区放大 `stroke-width` 并在圆心动态显示该分类名称与金额
  - [x] `DashboardPage.vue` 含首次无数据 `<EmptyStateCard />`（一键加载 Demo 按钮含 `409` 二次确认流 + 导入 CSV 入口）、4 张 KPI 翻页卡、30 天紧凑时间线（含具体日期与翻页倒计时）、分类支出环形图与异常探针速览卡
- **✅ 准出门禁**：`cd frontend && npm run build` 零报错，空态一键加载 Demo 后大盘翻页数字、环形图与侧边栏徽章实时点亮
- **🔖 本地提交**：`feat(m1.2): build split-flap, electric border, donut chart and dashboard page`

### [x] M1.3：前端滑出抽屉、模板新增弹窗与订阅账单管理页
- **📖 必读锚点**：`engineering_spec.md` **§2.2(SubscriptionsPage / SubscriptionModal / CancelGuideDrawer)**、**§5.2**、**附录 D-03**；`prototype.html` **L371-L435**（抽屉与弹窗结构）、**L771-L820**（`renderSubscriptions`）、**L1192-L1235**（`openCancelDrawer`）、**L1325-L1346**（模板回填）
- **📂 核心改动边界（前端，仅 4 个组件/页面 + App 挂载）**：新建 `components/common/SlideDrawer.vue`、`components/modals/SubscriptionModal.vue`、`components/drawers/CancelGuideDrawer.vue`；重写 `pages/SubscriptionsPage.vue`；在 `App.vue` 挂载顶栏「新增订阅」弹窗事件；在 `DashboardPage.vue` 点击时间线项联动打开退订抽屉
- **🎯 防模糊关键红线**：
  - [x] `<SlideDrawer />` 支持 `ESC` 键关闭、半透明毛玻璃遮罩点击关闭与滑入滑出过渡动画
  - [x] `SubscriptionModal.vue` 顶部渲染可横向/换行滚动的 18 个内置模板胶囊，点击自动回填名称、分类、币种、默认金额、`今天+周期` 真实日期与退订步骤；兼容新增与编辑双模式
  - [x] `CancelGuideDrawer.vue` 展示原币种与折合人民币成本、倒计时、分步关闭自动续费指引、安全外链跳转（仅放行 `http://` 或 `https://`），底部提供 **`[我已完成退订（标为已取消）]`** 止损归档按钮（调 `PATCH` 置 `status='cancelled'` 并同步刷新全局徽章）
  - [x] `SubscriptionsPage.vue` 实现关键字模糊搜索、分类筛选、计费周期筛选及三态筛选（默认 `active`，可切 `paused / cancelled / 全部`）
- **✅ 准出门禁**：`cd frontend && npm run build` 零报错，新增/编辑/筛选/退订归档全闭环验证通过
- **🔖 本地提交**：`feat(m1.3): implement subscription management page, template modal and cancel guide drawer`（**M1 里程碑完成，可推送 `origin/main`**）

---

## [x] M2：微信/支付宝 CSV 解析、截图 AI 识别与待确认审核台（共 3 个精密切片）

### [x] M2.1：后端微信/支付宝双编码 CSV 解析与周期挖掘算法引擎
- **📖 必读锚点**：`engineering_spec.md` **§3(csv_import)**、**§9.2(第1阶段)**、**§11.2(第3条 `test_csv_import.py`)**、**§12.2**
- **📂 核心改动边界（纯算法与解析层，4 个实现文件 + 1 个测试文件）**：`services/csv_import/__init__.py`、`services/csv_import/base.py`、`services/csv_import/wechat_parser.py`、`services/csv_import/alipay_parser.py`、`services/csv_import/detector.py`、`tests/test_csv_import.py`
- **🎯 防模糊关键红线**：
  - [x] 文件解码严格按 `utf-8-sig -> gb18030` 回退，仍失败抛 `CSV_FORMAT_INVALID (400)`
  - [x] 动态扫描前 35 行定位真实表头（忽略顶部账户说明与尾部统计汇总），仅保留 `收/支 == "支出"` 且交易状态不含 `退款 / 关闭` 的流水，剥离 `¥` 与千分位逗号转 `Decimal`
  - [x] 精确实现双规则挖掘：① **单笔强特征直提**（命中 `自动续费/免密支付/自动扣费/周期扣款/连续包月/连续包年` 出现 1 次即提取，置信度 `78%`，同时满足规律间隔升至 `95%+`）；② **多笔间隔挖掘**（月 `[27,33]`、季 `[87,94]`、年 `[360,370]` `>=2` 次；周 `[6,8]` 须 `>=3` 次且金额完全相等防外卖误判），推算未来 `next_billing_date` 并匹配内置模板别名归一化
- **✅ 准出门禁**：`tests/test_csv_import.py`（构造真实格式 `UTF-8-SIG` 微信与 `GB18030` 支付宝样本，覆盖退款剔除、涨价识别、单笔关键词、周度防误判）全绿，`ruff check backend` 零告警
- **🔖 本地提交**：`feat(m2.1): add dual-encoding WeChat/Alipay CSV parsers and recurring billing detector`

### [x] M2.2：后端视觉提取、基础设置接口与收件箱两级查重事务 API
- **📖 必读锚点**：`engineering_spec.md` **§4.2(表2/表7)**、**§5.3**、**§5.5(settings & ai/test)**、**§7.2**、**§8.1(`SUBRADAR_ALLOW_LOCAL_AI_URL`)**、**§9.2**、**§12.3**
- **📂 核心改动边界（后端）**：`services/vision_import.py`、`services/inbox_service.py`、`schemas/inbox.py`、扩展 `schemas/system.py`、`api/v1/imports.py`、`api/v1/inbox.py`、扩展 `api/v1/system.py`（挂载 `GET/PUT /settings` 与 `POST /settings/ai/test`）
- **🎯 防模糊关键红线**：
  - [x] `vision_import.py`：未配置 `ai.api_key` 立即返 `400 AI_NOT_CONFIGURED`；Base URL 校验遵循 `SUBRADAR_ALLOW_LOCAL_AI_URL`（为 `true` 时豁免本机 Ollama）；Prompt 严禁编造看不见的扣款日（缺失输出 `null`）；解析响应正则剥离 ```` ```json ```` 围栏并逐条容错校验（单条脏数据跳过不毁整张图）；上游超时/401/429 统一映射 `502 AI_UPSTREAM_ERROR`
  - [x] `inbox_service.py`：草稿写入幂等防重（同 `source_type` + 同归一化名称更新原 `pending` 草稿）；两级查重（① `template_key`；② 归一化名称）动态计算 `is_duplicate`、`matched_subscription_id`、`original_amount`
  - [x] `POST /inbox/{id}/confirm`：`next_billing_date` 缺失返 `422 VALIDATION_ERROR`；默认合并更新原订阅（保留原分类、退订指引与备注），传 `save_as_new=True` 则新建独立订阅；`POST /inbox/confirm-all` 自动跳过无日期项并返回 `skipped_missing_date_count`
- **✅ 准出门禁**：新增 `tests/test_m2_vision_and_inbox.py`（覆盖 AI 未配置/围栏剥离/脏数据容错 Mock、上传幂等、合并更新 vs `save_as_new`、批量跳过缺失日期）全绿，`ruff check backend` 零告警
- **🔖 本地提交**：`feat(m2.2): implement vision import, AI settings endpoints and inbox deduplication API`

### [x] M2.3：前端图片压缩、拖拽/粘贴上传弹窗与待确认审核台
- **📖 必读锚点**：`engineering_spec.md` **§2.2(ImportUploadModal / InboxPage)**、**§5.3**、**§7.2**；`prototype.html` **L943-L1006**（`renderInbox`）、**L1237-L1286**（审批与导入交互）
- **📂 核心改动边界（前端，仅 3 个核心文件 + 全局挂载）**：新建 `lib/imageCompress.ts`、`components/modals/ImportUploadModal.vue`；重写 `pages/InboxPage.vue`；在 `App.vue` 联通顶栏「导入 CSV / 截图识别」按钮与大盘空态导入按钮
- **🎯 防模糊关键红线**：
  - [x] `imageCompress.ts`：上传截图前经前端 Canvas 等比缩放（长边 `≤ 2048px`），控制体积并校检上限（CSV `≤20MB`、图片 `≤10MB`）
  - [x] `ImportUploadModal.vue`：支持文件拖拽、点击选文件及弹窗打开期间 `window` 级 **`Ctrl+V` 直接粘贴剪贴板截图**；当 `mode==='screenshot'` 且未配 AI Key 时渲染友好引导卡一键跳转 `/settings`；导入成功弹 Toast 并跳转 `/inbox`
  - [x] `InboxPage.vue`：顶部来源筛选 Tab（`全部 / CSV 周期发现 / 截图 AI 识别`）与「一键确认完整项」；每张草稿卡片支持行内编辑服务名、分类、金额、币种、周期、真实 Date Picker；**缺失日期或 `confidence < 80` 字段强制琥珀色高亮边框**；`is_duplicate` 展示原价 vs 新价对比条及「更新原订阅（默认）/ 另存为独立新订阅」切换；审批后同步刷新侧栏徽章与大盘翻页数
- **✅ 准出门禁**：`cd frontend && npm run build` 零报错，CSV 上传、剪贴板粘贴与收件箱行内编辑确认全链路通过
- **🔖 本地提交**：`feat(m2.3): build drag/paste import modal with canvas compression and inbox review page`（**M2 里程碑完成，可推送 `origin/main`**）

---

## [x] M3：资产探针（Mode A/B & RDAP/TLS）、暴涨止损与详情抽屉（共 4 个精密切片）

### [x] M3.1：后端八类资产探针适配器池与协议解析层
- **📖 必读锚点**：`engineering_spec.md` **§3(probes/*)**、**§11.2(第2条)**、**§12.1（八类探针协议对接总表）**、**附录 D-01**
- **📂 核心改动边界（纯适配器协议层，5 个实现文件 + 1 个测试文件）**：`services/probes/__init__.py`、`services/probes/base.py`、`services/probes/registry.py`、`services/probes/mode_a_adapters.py`、`services/probes/mode_b_adapters.py`、`services/probes/infra_adapters.py`、`tests/test_probe_adapters.py`
- **🎯 防模糊关键红线**：
  - [x] 所有外部请求前统一强制调用 `validate_target_ssrf()`（禁止内网/回环/元数据地址），`httpx.AsyncClient(follow_redirects=False, timeout=10.0)`
  - [x] **Mode A 四家**：`deepseek`（解析 `CNY` 优先并把 `topped_up_balance / granted_balance` 存入 `meta`）、`openrouter`（`total_credits - total_usage`）、`siliconflow`（默认 `api.siliconflow.cn`，支持 `target` 覆盖国际站并经 SSRF 校验，记录 `chargeBalance / giftBalance`）、`oneapi`（未填 `oneapi_user_id` 走 `/v1/dashboard/billing/*`；已填则带 `New-Api-User` 调 `/api/user/self` 换算真实配额）
  - [x] **Mode B 两家**：`openai`（`/v1/organization/costs` 当月累加，403 明确提示需 `sk-admin-` 组织 Key）、`anthropic`（`/v1/organizations/cost_report` 美分转美元累加，401/403 明确提示需 `sk-ant-admin` Key）
  - [x] **Infra 两类**：`rdap`（剥离协议路径提取注册根域名 + IANA `dns.json` 本地缓存/离线兜底路由计算到期剩余天数）、`ssl`（原生 `asyncio.open_connection` + `SSLContext(CERT_NONE)` 读取二进制 DER 证书并用 `cryptography.x509` 解析 `not_valid_after_utc` 与 `issuer`——**即使证书已过期或自签名也必须精确算出负天数如 `-3` 并标 `error`，绝不能因握手异常丢失过期天数！**）
- **✅ 准出门禁**：`tests/test_probe_adapters.py`（8 类探针完整报文 Mock 解析、OneAPI 双模式、过期负天数 TLS 证书、SSRF 拦截 `127.0.0.1`）全绿，`ruff check backend` 零告警
- **🔖 本地提交**：`feat(m3.1): implement 8 Mode A/B and RDAP/TLS probe adapters with SSRF protection`

### [x] M3.2：后端双重暴涨止损引擎、探针编排服务与 REST API
- **📖 必读锚点**：`engineering_spec.md` **§4.2(表3/表4)**、**§5.4**、**§9.3**、**§11.2(第4条 `test_spike_detector.py`)**
- **📂 核心改动边界（后端）**：`services/probes/spike_detector.py`、`services/probe_service.py`、`schemas/probe.py`、`api/v1/probes.py`、挂载至 `api/v1/router.py`
- **🎯 防模糊关键红线**：
  - [x] `spike_detector.py`：Mode A 余额上升标记 `is_recharged=True` 且 `delta_cost=0` 不拉低均值；Mode B 月初归零平滑取当月新值；严格判定「单小时增量 > `hourly_spike_limit`」**或**「累计采样满 72h + 当日消耗 > 最小底噪（`¥10` 或 `$2`）+ 当日消耗 > 近 7 日均值 3 倍」
  - [x] `probe_service.py`：单探针 `MemoryLockManager("probe:{id}")` 防重入（并发点击返 `409 DUPLICATE_RUNNING`），`check-all` 采用 `Semaphore(5)` 限流；**单次探测失败绝不覆盖原 `last_value`**（仅置 `last_status='error'`、`consecutive_failures += 1`），预留干净告警事件钩子供 `M4.1` 接入；90 天过期 `probe_history` 清理函数
  - [x] `GET /api/v1/probes` 使用**单次批量窗口查询**组装每张卡片的 `recent_heartbeats`（近 20 次）与 `sparkline`（近 8 点），**严禁 N+1 循环查库**，严禁响应泄露 `encrypted_secret`；`PATCH` 留空 `secret` 保留原密文；`GET /probes/{id}/detail` 返回 7 天曲线、`daily_avg_cost`、`estimated_days_left` 与最近 30 条日志
- **✅ 准出门禁**：新增 `tests/test_spike_detector.py` 与 `tests/test_m3_probes_api.py`（覆盖充值/跨月/冷启动底噪、失败保留 `last_value`、防重入锁、密文不泄露）全绿，`ruff check backend` 零告警
- **🔖 本地提交**：`feat(m3.2): add spike guard detector, probe orchestration service and REST endpoints`

### [x] M3.3：前端微缩折线、资产探针监控台与动态探针表单弹窗
- **📖 必读锚点**：`engineering_spec.md` **§2.2(ProbeModal)**、**§5.4**、**§7.2(`SSRF_BLOCKED`)**、**§10.2**、**附录 D-04**；`prototype.html` **L547-L557**（`sparklineSVG`）、**L821-L942**（`renderProbes`）
- **📂 核心改动边界（前端，仅 3 个组件/页面）**：新建 `components/charts/SparklineChart.vue`、`components/modals/ProbeModal.vue`；重写 `pages/ProbesPage.vue`
- **🎯 防模糊关键红线**：
  - [x] `<SparklineChart />`：`104×32` 视口轻量 SVG 面积折线，采样点 `< 2` 时渲染平缓虚线占位
  - [x] `ProbesPage.vue`：顶部 4 个分类 Tab（`全部 / 余额直查 Mode A / 消耗量账单 Mode B / 域名与 SSL`）+ 右上角常驻 `⚠ 部分厂商仅支持查消耗量` 悬浮说明气泡 + 「全部立即检测」与「新增探针」按钮；每张探针卡展示翻页数值、Mode B 月度预算进度条、20 格心跳色块条与微缩折线；探测中激活 `cyan` 扫描电流边框，预警/故障激活 `warn / danger` 电流边框
  - [x] `ProbeModal.vue`：按 `probe_type` 动态切换表单字段（Mode A 填 Key/低额线/暴涨上限，`oneapi` 额外展示站点 URL 与可选 `User ID`，`siliconflow` 支持可选国际站 URL；Mode B 提示 Admin Key 并填月度预算/告警线/暴涨上限；`rdap/ssl` 免 Key 填域名并默认预填全局 14 天阈值）；编辑时 Key 留空提示“留空保持原密钥不变”；**若后端返回 `400 SSRF_BLOCKED`，在目标 URL/域名输入框正下方常驻标红显示错误原因**
- **✅ 准出门禁**：`cd frontend && npm run build` 零报错，探针分类切换、增删改、单条/批量检测电流态与 SSRF 行内标红验证通过
- **🔖 本地提交**：`feat(m3.3): build sparkline chart, probes dashboard and dynamic probe modal`

### [x] M3.4：前端 7 天阈值趋势大曲线与探针详情滑出抽屉
- **📖 必读锚点**：`engineering_spec.md` **§2.2(ProbeDetailDrawer)**、**§5.4(`/probes/{id}/detail`)**、**§10.2(`TrendLineChart`)**；`prototype.html` **L1060-L1191**（`detailChartSVG` 与 `openProbeDrawer`）
- **📂 核心改动边界（前端，仅 2 个新组件 + 页面联动）**：新建 `components/charts/TrendLineChart.vue`、`components/drawers/ProbeDetailDrawer.vue`；在 `ProbesPage.vue` 与 `DashboardPage.vue`（异常探针卡）点击卡片联动滑出详情抽屉
- **🎯 防模糊关键红线**：
  - [x] `<TrendLineChart />`：`340×140` 响应式 SVG 趋势图，绘制橙色 `stroke-dasharray="4 3"` 水平预警阈值虚线，鼠标移入采样圆点浮层展示精确采样时间、数值与 `delta_cost`
  - [x] `ProbeDetailDrawer.vue`：展示核心指标翻页数字、日均消耗与预计可用天数、充赠余额拆分（如 DeepSeek 充值余额 vs 赠金 / SSL 颁发机构与精确到期日）、暴涨防护开启状态、7 天大曲线及最近 30 条巡检状态/耗时/错误日志流，底部提供快捷「立即重测 / 编辑配置 / 删除探针」按钮
- **✅ 准出门禁**：`cd frontend && npm run build` 零报错，点击任意 Mode A / Mode B / 域名 SSL 卡片滑出详情抽屉渲染完整曲线与日志
- **🔖 本地提交**：`feat(m3.4): implement interactive 7-day trend chart and probe detail drawer`（**M3 里程碑完成，可推送 `origin/main`**）

---

## [x] M4：多渠道通知调度、设置中心、备份恢复与容器交付（共 4 个精密切片）

### [x] M4.1：后端飞书/钉钉加签/SMTP 通知适配器与冷却去重分发引擎
- **📖 必读锚点**：`engineering_spec.md` **§4.2(表5/表6)**、**§5.5(notifications)**、**§9.3–§9.4**、**§12.5（钉钉 `SEC` 加签计算细则）**
- **📂 核心改动边界（后端）**：`services/notifications/__init__.py`、`services/notifications/base.py`、`services/notifications/feishu.py`、`services/notifications/dingtalk.py`、`services/notifications/smtp_email.py`、`services/notifications/alert_dispatcher.py`、`schemas/notification.py`、`api/v1/notifications.py`（同时将 `alert_dispatcher` 挂载进 `probe_service.py` 告警钩子）
- **🎯 防模糊关键红线**：
  - [x] `feishu.py` 发送结构化富文本卡片；`dingtalk.py` 支持可选 `SEC...` 密钥 `HMAC-SHA256 + Base64 + quote_plus` 加签拼接 `&timestamp=&sign=`，正文固定带 `【SubRadar】` 前缀双兼容；`smtp_email.py` 走异步或线程池防阻塞事件循环；Webhook URL 发送前均经 SSRF 校验
  - [x] `alert_dispatcher.py` 严格实现精确 `event_key`（普通订阅 `[7,3]` 天、试用 `[3,1,0]` 天按 `sub:{id}:due_{d}d:{date}` 区分；探针低额/超支/临期默认 `24h` 冷却；`usage_spike` 固定 `critical` 且缩短为 `6h` 冷却）；**仅 `status == 'sent'` 计入冷却抑制，上次 `failed` 的渠道下次巡检不受冷却限制自动补发**
  - [x] 编辑通知渠道时敏感字段（`webhook_url / secret / password`）留空或传原掩码保留库内密文不覆盖；`POST /notifications/{id}/test` 发送连通性测试并返耗时或 `400 NOTIFICATION_SEND_FAILED`
- **✅ 准出门禁**：新增 `tests/test_m4_notifications.py`（钉钉加签向量核验、24h/6h 冷却抑制、`failed` 自动补发、订阅临期不同天数不误抑、密文不泄露）全绿，`ruff check backend` 零告警
- **🔖 本地提交**：`feat(m4.1): add Feishu, DingTalk HMAC and SMTP adapters with cooldown alert dispatcher`

### [x] M4.2：后端 APScheduler 分级调度、背景魔数上传与脱敏备份/异机恢复
- **📖 必读锚点**：`engineering_spec.md` **§5.5(settings/background & backup)**、**§9.5（全量 JSON 备份与异机密钥降级恢复）**、**附录 D-04**
- **📂 核心改动边界（后端）**：完善 `services/scheduler.py`、完善 `services/backup_service.py`、扩展 `api/v1/system.py`（挂载 `/settings/background` 与 `/backup/export`、`/backup/import`）
- **🎯 防模糊关键红线**：
  - [x] `scheduler.py` 注册完整定时任务：① 每分钟/按间隔扫描到期需巡检的已启用探针（API 默认 60m、Infra 默认 720m）；② `Asia/Shanghai` 每日 `00:05` 执行订阅滚动续期、汇率更新与 90 天历史清理；③ 每日 `09:00` 执行订阅临期告警扫描，且**进程启动后延迟 `30s` 自动异步补扫一次**防关机漏报
  - [x] `POST /settings/background` 强制校验文件 **Magic Bytes（文件头魔数）**，仅放行 `jpeg/png/webp`（`≤10MB`）与 `mp4/webm`（`≤30MB`，超限返 `413 FILE_TOO_LARGE`），以随机名 `bg_<uuid8>.<ext>` 存入 `data/uploads/` 并自动删除上一份旧自定义背景防磁盘泄漏；`DELETE` 恢复默认海浪并删文件
  - [x] `GET /backup/export` 导出含 `schema_version: "1.0"` 的脱敏 JSON（**严禁含任何明文密钥**，仅含掩码与 `v1:` 密文）；`POST /backup/import` 单事务恢复，用当前实例 `.master_key` 试解密每条凭证——同密钥直接无损启用，**异机密钥捕获 `InvalidTag` 绝不中断导入**，自动将该记录密文置空、`is_enabled=False`、`last_status='error'` 并写入友好重填提示，最终汇总返回需补填凭证数量
- **✅ 准出门禁**：新增 `tests/test_m4_backup_and_upload.py`（魔数伪造拦截、旧背景文件自动清理、导出零明文核验、同密钥无损恢复与异密钥 `InvalidTag` 安全降级恢复）全绿，`ruff check backend` 零告警
- **🔖 本地提交**：`feat(m4.2): complete APScheduler jobs, magic-byte background upload and resilient backup`

### [x] M4.3：前端通知、AI 模型、深海自定义背景与备份设置中心
- **📖 必读锚点**：`engineering_spec.md` **§2.2(OceanBackground / SettingsPage)**、**§5.5**；`prototype.html` **L1007-L1059**（`renderSettings`）、**L1347-L1395**（背景切换与亮度控制）
- **📂 核心改动边界（前端，聚焦设置中心与全局外观水合）**：更新 `stores/appStore.ts` & `App.vue`（启动自动拉取 `/api/v1/settings` 水合深海背景、亮度与省电配置）；重写 `pages/SettingsPage.vue`（可按四大分区拆分为清晰的局部子组件）
- **🎯 防模糊关键红线**：
  - [x] 分区 ① **通知渠道管理**：支持飞书、钉钉（含可选 `SEC` 加签框）、SMTP 邮件渠道的新增/编辑（敏感项留空不改）、启停开关、删除与「发送测试消息」（内联显示耗时或上游失败详情）
  - [x] 分区 ② **全局告警策略**：订阅提前提醒天数（如 `7, 3`）、新建域名/SSL 默认预警初值天数、默认冷却小时数配置保存
  - [x] 分区 ③ **AI 视觉模型配置**：Base URL、Model、API Key 掩码回显、保存与「连通性测试」延迟反馈
  - [x] 分区 ④ **外观自定义与数据安全**：默认动态海浪/静态深海切换、上传本地图片/视频实时应用（切路由零中断）、亮度滑块（`40% ～ 115%` 实时预览并持久化）、省电模式开关、恢复默认背景；加载 Demo（含 `409` 二次确认）、导出 JSON 备份、导入 JSON 恢复（异机恢复弹窗提示需补填几个 Key）、输入 `RESET` 确认清空数据
- **✅ 准出门禁**：`cd frontend && npm run build` 零报错，四大设置分区保存/测试/上传/备份恢复及全站 5 路由切换背景不断流验证通过
- **🔖 本地提交**：`feat(m4.3): implement 4-section settings center with live ocean background and backup UI`

### [x] M4.4：多阶段单容器构建、快捷启动脚本与开源交付收口
- **📖 必读锚点**：`mvp_spec.md` **§一**；`engineering_spec.md` **§1**、**§2.1(SPA Fallback)**、**§11.3（`Dockerfile` & `docker-compose.yml` 硬性规范）**、**附录 D-02**
- **📂 核心改动边界（根交付工程文件，4 个文件）**：根目录新建 `Dockerfile`、`docker-compose.yml`、`start.bat`、`README.md`
- **🎯 防模糊关键红线**：
  - [x] 多阶段 `Dockerfile`：Stage 1 (`node:20-alpine`) 执行 `npm ci && npm run build`；Stage 2 (`python:3.11-slim`) 必装 `tzdata` 与 `ca-certificates`，拷贝前端静态产物至 `/app/static`，容器启动入口先执行 `alembic upgrade head`，再强制以 **`--workers 1`** 启动 `uvicorn`（严禁多 worker 导致 `APScheduler` 重复巡检）
  - [x] `docker-compose.yml`：映射 `8000:8000`、注入 `TZ=Asia/Shanghai` 与 `SUBRADAR_DATA_DIR=/app/data`、挂载 `./data:/app/data` 持久化卷并配置 `HEALTHCHECK`
  - [x] `start.bat`：Windows 双击/命令行一键启动入口（自动检测虚拟环境、执行迁移并启动服务）；`README.md` 包含项目定位、架构图、快速启动（本地脚本与 Docker Compose）、环境变量说明、安全设计（AES-256-GCM / SSRF / Local-First）与使用指南
- **✅ 终极准出门禁**：全量 `pytest` 测试套件 100% 全绿、`ruff check backend` 零告警、前端 `npm run build` 后由 FastAPI 单端口（`8000`）托管访问 `/` 与直接刷新 `/probes` 等子路径 100% 正常（SPA Fallback 生效）
- **🔖 本地提交**：`chore(m4.4): add single-container Docker delivery, start.bat and project README`

---

## [x] M5：跨三端原生桌面客户端与 GitHub Releases 自动发版（Windows / macOS / Linux，共 3 个精密切片）

### [x] M5.1：后端 PyInstaller 边车引擎封装与前端动态端口基址兼容
- **📖 必读锚点**：`engineering_spec.md` **§14.1（桌面双进程与动态端口架构）**、**§14.3（第1条 PyInstaller 冻结规范）**
- **📂 核心改动边界（前后端轻量适配，仅 4 个核心文件 + 1 个测试文件）**：新建 `backend/sidecar_main.py`、`scripts/build_sidecar.py`；微调 `backend/app/main.py`（CORS 放行 `tauri://localhost` 与 `http://tauri.localhost` 及自定义开发回环源）、`frontend/src/lib/api.ts` & `OceanBackground.vue`（兼容可选注入的 `window.__SUBRADAR_API_BASE__` 动态拼接 `/api` 与 `/uploads` URL，Web/Docker 模式保持相对路径零回归）；新增 `backend/tests/test_m5_sidecar.py`
- **🎯 防模糊关键红线**：
  - [x] `sidecar_main.py` 支持 `--host 127.0.0.1 --port <PORT> --data-dir <PATH>` 命令行参数，自动设置 `SUBRADAR_DATA_DIR`、完成数据库表结构幂等初始化并以单 Worker 启动 `uvicorn`（禁用外部命令行黑框与 `uvicorn` 默认 TTY 颜色报错）
  - [x] `scripts/build_sidecar.py` 自动识别当前平台 Rust Target Triple（`x86_64-pc-windows-msvc` / `aarch64-apple-darwin` / `x86_64-apple-darwin` / `x86_64-unknown-linux-gnu`），调用 `PyInstaller` 打包包含 `tzdata`、`aiosqlite`、`cryptography` 隐式依赖的单文件边车可执行程序并输出至 `src-tauri/binaries/`
  - [x] 前端所有 API 请求与自定义背景 `/uploads/...` 资源地址统一经辅助函数解析：桌面端自动冠以 `http://127.0.0.1:{PORT}`，Web/Docker 模式完全不变
- **✅ 准出门禁**：`tests/test_m5_sidecar.py` 全绿、`ruff check backend` 零告警、`cd frontend && npm run build` 零报错
- **🔖 本地提交**：`feat(m5.1): add PyInstaller sidecar entrypoint, target-triple builder and dynamic API base support`

### [x] M5.2：Tauri v2 原生桌面外壳、系统托盘常驻与三端应用图标
- **📖 必读锚点**：`engineering_spec.md` **§14.1**、**§14.2（标准数据隔离、单实例锁与系统托盘常驻）**
- **📂 核心改动边界（`src-tauri/` 桌面工程目录 + `.gitignore` 更新）**：新建 `src-tauri/Cargo.toml`、`src-tauri/build.rs`、`src-tauri/tauri.conf.json`、`src-tauri/capabilities/default.json`、`src-tauri/src/main.rs`、`src-tauri/icons/*`（由矢量深海雷达图标生成的全尺寸 `.ico` / `.icns` / `.png`）；更新 `.gitignore` 忽略 `src-tauri/target/` 与编译产物 `src-tauri/binaries/*`（保留 `.gitkeep`）
- **🎯 防模糊关键红线**：
  - [x] 启动时动态绑定 `127.0.0.1:0` 获取空闲端口，解析操作系统标准应用数据目录（`app_data_dir()/data`）静默拉起 `subradar-engine` 边车进程，轮询 `/api/v1/health` 就绪后注入 `window.__SUBRADAR_API_BASE__` 并显示主窗口
  - [x] 启用单实例保护（重复启动自动唤醒聚焦主窗口）；拦截窗口关闭事件隐藏至系统托盘（保持后台定时巡检在线），托盘菜单支持「显示主窗口」与「彻底退出」
  - [x] 退出应用时可靠终止并回收 `subradar-engine` 子进程，绝不在 Windows / macOS / Linux 残留后台孤儿进程
- **✅ 准出门禁**：Tauri 配置与图标资源结构完整合规，前端 `npm run build` 零报错（若本机已装 Rust `cargo` 则同步执行 `cargo check` 验证通过）
- **🔖 本地提交**：`feat(m5.2): initialize Tauri v2 desktop shell with dynamic sidecar port, system tray and icons`

### [x] M5.3：GitHub Actions 三端矩阵自动编译发版流水线与桌面使用指南
- **📖 必读锚点**：`engineering_spec.md` **§14.3（第2条 GitHub Actions 三端矩阵自动发版）**
- **📂 核心改动边界（CI/CD 与文档收口，2 个核心文件）**：新建 `.github/workflows/release-desktop.yml`（及可选日常 CI `.github/workflows/ci.yml`）；更新 `README.md`（在置顶位置新增桌面客户端 Releases 下载安装说明，覆盖 Windows `.exe`、macOS `.dmg` Gatekeeper 打开提示、Linux `.deb/.AppImage`）
- **🎯 防模糊关键红线**：
  - [x] `release-desktop.yml` 支持推送 `v*` Tag 自动触发与手动 `workflow_dispatch` 触发，配置 **Windows (`windows-latest`) + macOS (`macos-latest` Apple Silicon & Intel) + Linux (`ubuntu-22.04`)** 构建矩阵：自动安装 Python 3.11 + Node 20 + Rust，先运行 `scripts/build_sidecar.py` 冻结对应架构的 Python 边车，再通过 `tauri-apps/tauri-action` 编译生成 `.exe` / `.msi` / `.dmg` / `.deb` / `.AppImage` 安装包挂载至 GitHub Releases
  - [x] 新增 `.github/workflows/ci.yml` 对每次 Push / PR 自动运行后端 `ruff + pytest` 与前端 `npm ci && npm run build` 守护主干绿灯
- **✅ 终极准出门禁**：YAML 工作流语法与矩阵路径严格核验无误，全量 `pytest`、`ruff check backend`、`npm --prefix frontend run build` 100% 零告警通过
- **🔖 本地提交**：`ci(m5.3): add cross-platform Tauri release workflow for Windows/macOS/Linux and update README`（**M5 三端桌面化全量收官，推送 `origin/main` 并打标 `v1.0.0` 触发云端自动构建安装包！**）

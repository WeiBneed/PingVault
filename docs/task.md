# SubRadar 开发进度与原子提交清单（Task Tracker）

> [!IMPORTANT]
> **大厂级研发纪律与 AI 强制执行铁律（每次新对话必读）**：
> 1. **禁止盲写（SSOT 契约先行）**：开始任何子步编码前，**必须先完整阅读** `docs/mvp_spec.md` 与 `docs/engineering_spec.md` 对应章节（涉及前端组件/视图/动效时，**必须同步精读** `docs/prototype.html`），严格按规范锁定的表字段、REST API `snake_case` 契约、标准错误码与视觉 Design Tokens 实现，严禁自行猜测或篡改契约。
> 2. **原子子步闭环（Small CLs & Green Mainline）**：采用「纵向里程碑（M1–M4）+ 前后端双子步（`Mx-A` 后端与单测 / `Mx-B` 前端与交互）」开发法。**每次仅执行当前未完成的 1 个原子子步（如 `M1-A`）**，代码完成后必须跑通对应准出门禁（DoD），将本文件对应勾选框更新为 `[x]`，**立即停止跨子步编码**，向用户汇报验收结果并给出预设 `Conventional Commit` 命令，确认提交后再进入下一子步。
> 3. **安全防泄密红线**：主干 `main` 开发，提交前强制执行 `git status` 核验，严禁将 `.env`、`data/*`（仅保留 `data/.gitkeep`，严禁提交 `.master_key` 与 `*.db`）、`node_modules/`、`frontend/dist/`、`.venv/` 提交至 Git。
> 4. **代码可审阅性与关键中文注释**：新建或修改核心模块、ORM/Schema、业务组件与重要函数时，**必须同步编写简明准确的中文文档注释（Docstring / JSDoc）与关键边界行内注释**（重点交代模块职责、关键入参返回值、安全/并发/精度边界与非直观设计原因，避免无信息量的逐行废话注释），方便人工 Code Review 快速审查。

---

## 准出门禁速查命令（Definition of Done）

* **后端门禁（`Mx-A` 必跑）**：
  * 静态检查：`.venv\Scripts\ruff.exe check backend`（零告警）
  * 单元与集成测试：`cd backend && ..\.venv\Scripts\pytest.exe -v`（100% 通过，测试须隔离 `tmp_path` 严禁污染 `data/`）
* **前端门禁（`Mx-B` 必跑）**：
  * 严格类型与生产打包：`cd frontend && npm run build`（内含 `vue-tsc --noEmit && vite build` 零报错）

---

## [x] 阶段 0：产品定稿与工程规范基线（已推送 `origin/main`）
- [x] 完成产品范围定稿（`docs/mvp_spec.md`）、工程实施圣经（`docs/engineering_spec.md`）与高保真交互原型（`docs/prototype.html` + `docs/assets/`）
- [x] 配置防泄密 `.gitignore`，初始化本地 `main` 分支并推送至远端仓库
- **Git 提交节点**：`docs: add MVP spec, engineering spec and interactive prototype`（已完成 `9246343`）

---

## [x] M0：工程初始化与基础设施底座（Infrastructure & Smoke Test）
- [x] 根目录与环境模板：创建 `.env.example`、`data/.gitkeep`、本地一键开发启动脚本（`scripts/dev.ps1` / `scripts/dev.sh`）
- [x] 后端底座（`backend/`）：初始化 `FastAPI` + `pyproject.toml (ruff + pytest)` + `requirements.txt`；实现 `config.py`、`logging.py`（敏感凭证正则擦除 Filter）、`exceptions.py`（统一错误结构体）、`locks.py`、`security.py`（`data/.master_key` 持久化与 `AES-256-GCM`）、`ssrf.py`（异步 DNS + 内网/元数据 IP 拦截）
- [x] 数据库与迁移：实现 `database.py`（SQLite WAL + `foreign_keys=ON` + `busy_timeout=5000`）、全量 7 张核心表 ORM 模型（金额统一 `Numeric(12, 4)` + 强制复合索引）及 `Alembic` 初始迁移脚本 `0001_initial_schema.py`，`GET /api/v1/health` 与 SPA Fallback 跑通
- [x] 前端底座（`frontend/`）：初始化 `Vite + Vue 3 + TypeScript + Pinia + Vue Router + Tailwind CSS`，迁入 `docs/assets/` 深海视频与静态背景素材，实现外层常驻 `<OceanBackground />`、侧边栏/顶栏毛玻璃骨架、5 路由空壳导航与 `/api/v1/health` 连通校验
- [x] **M0 验收门禁**：`pytest`（`test_security.py` + `test_ssrf.py` + `test_health_and_db.py` 共 28 项用例）全绿、`ruff check` 零报错、`vue-tsc --noEmit && vite build` 零报错
- **Git 提交节点**：`feat(m0): initialize full-stack scaffold, DB schema and security core`

---

## [ ] M1：订阅账单、退订模板库与总览大盘（Subscriptions & Dashboard）

### [ ] M1-A：后端订阅服务、多币种汇率与大盘聚合接口（Backend & Tests）
- [ ] 内置模板与离线汇率：实现 `services/templates_data.py`（内置 18 个国内外高频模板、别名词典与中文分步退订指引）与 `services/fx_service.py`（6 币种 `CNY/USD/EUR/HKD/JPY/GBP` 异步更新、`app_settings` 缓存与离线静态兜底折算）
- [ ] 订阅核心与种子服务：实现 `services/subscription_service.py`（订阅 CRUD、扣费日过期月末安全截断自动滚动续期、`is_trial=True` 到期自动转正置 `False`）及基础 `services/backup_service.py` 演示数据注入（`POST /api/v1/demo/seed` 含 `409 DATA_NOT_EMPTY` 防护）与清空重置（`DELETE /api/v1/demo/reset` 含 `"RESET"` 校验）
- [ ] Schema 与 REST 路由：完成 `schemas/subscription.py`、`schemas/dashboard.py` 及 `GET /api/v1/templates`、`GET/POST/PATCH/DELETE /api/v1/subscriptions`、`GET /api/v1/dashboard/summary`（查询前自动校准过期续期，一次返回 `badges` / `kpis` / `fx_rates` / `upcoming_30d` / `abnormal_probes` / `category_breakdown`）
- [ ] **M1-A 验收门禁**：新增 `test_subscription_rollover.py`（覆盖 `1月31日 -> 2月28/29日`、平闰年、免费试用转正）及模板/订阅 CRUD/大盘汇总/Demo 种子 API 集成测试全绿，`ruff check backend` 零报错
- **Git 提交节点**：`feat(m1-api): implement subscription CRUD, rollover, FX service and dashboard API`

### [ ] M1-B：前端核心动效图表组件与大盘/订阅视图（Frontend & UI）
- [ ] 类型对齐与公共组件：同步扩展 `types/api.ts` 与 `appStore.ts`；严格对照 `prototype.html` 实现 `<SplitFlapText />`（仅变更位触发 480ms 3D 翻转与 45ms 错峰）、`<ElectricBorderCard />`（四态旋转电流边框，健康卡严禁滥用）、`<SlideDrawer />`（ESC 与遮罩关闭）、`<EmptyStateCard />`、`<DonutChart />`（原生 SVG 分类环形图 + Hover 圆心高亮），校准 `AppHeader.vue` 本机实时「今日日期+星期」与快捷操作联动
- [ ] 弹窗、抽屉与两大页面：完成 `SubscriptionModal.vue`（顶部 18 模板胶囊快选自动回填、真实日期选择器、试用开关）、`CancelGuideDrawer.vue`（折算成本、分步退订指引、安全外链校验、底部 **`[我已完成退订（标为已取消）]`** 止损归档按钮）、`DashboardPage.vue`（无数据空态引导卡支持一键加载 Demo、4 KPI 翻页卡、30 天紧凑时间线、分类环形图）与 `SubscriptionsPage.vue`（搜索、分类/周期/三态 `active|paused|cancelled` 筛选）
- [ ] **M1-B 验收门禁**：`npm run build`（`vue-tsc --noEmit && vite build`）零报错，空态引导 → 一键加载 Demo → 翻页数字与环形图渲染 → 模板新增/编辑 → 退订归档全链路交互验证通过
- **Git 提交节点**：`feat(m1-ui): build split-flap, donut chart, dashboard and subscription views`

---

## [ ] M2：微信/支付宝 CSV 解析、截图 AI 识别与待确认审核台（Smart Import & Inbox）

### [ ] M2-A：后端双编码 CSV 挖掘、视觉提取与查重合并引擎（Backend & Tests）
- [ ] CSV 解析与周期挖掘：实现 `services/csv_import/base.py`（`utf-8-sig / gb18030` 自适应解码）、`wechat_parser.py` & `alipay_parser.py`（前 35 行动态表头定位、剔除非支出与退款/关闭项）、`detector.py`（单笔「自动续费/免密支付/连续包月」等关键词 78% 置信度直提 + 多笔月/季/年/周规律间隔打分挖掘 + 草稿幂等防重）
- [ ] 视觉提取与基础 AI 设置：实现 `services/vision_import.py`（解密读取 `app_settings` 中 AI 配置、支持 `SUBRADAR_ALLOW_LOCAL_AI_URL` 豁免本机 Ollama、`AsyncOpenAI(timeout=45s)` 结构化提取、剥离代码块围栏与单条脏数据容错跳过、未配 Key 返 `400 AI_NOT_CONFIGURED`），并同步打通 `GET/PUT /api/v1/settings` 与 `POST /api/v1/settings/ai/test` 基础配置读写接口以支撑前端 `ai_configured` 状态判断
- [ ] 收件箱两级查重与审批接口：实现 `services/inbox_service.py`、`schemas/inbox.py` 及 `POST /api/v1/imports/csv`（≤20MB）、`POST /api/v1/imports/screenshot`（≤10MB）、`GET /api/v1/inbox`（动态刷新 `template_key` + 归一化名称两级查重与 `original_amount`）、`POST /api/v1/inbox/{id}/confirm`（必填 `next_billing_date`，支持默认合并更新原订阅或 `save_as_new=True` 另存独立新订阅）、`POST /api/v1/inbox/{id}/ignore`、`POST /api/v1/inbox/confirm-all`（自动跳过缺失日期草稿）
- [ ] **M2-A 验收门禁**：新增 `test_csv_import.py`（`UTF-8-SIG` 微信与 `GB18030` 支付宝样本、退款剔除、周期与单笔关键词识别、二次上传幂等）+ 视觉容错解析 Mock 测试 + 收件箱合并/另存/批量确认集成测试全绿，`ruff check backend` 零报错
- **Git 提交节点**：`feat(m2-api): add WeChat/Alipay CSV parser, vision import and inbox service`

### [ ] M2-B：前端拖拽/粘贴上传弹窗与待确认行内审核台（Frontend & UI）
- [ ] 前端压缩与上传弹窗：实现 `lib/imageCompress.ts`（Canvas 等比压缩长边 `≤ 2048px`）与 `ImportUploadModal.vue`（支持拖拽、本地选文件、弹窗激活期 **`Ctrl+V` 全局剪贴板直接粘贴截图**、`aiConfigured === false` 时展示前往设置引导卡、上传进度态、导入成功自动跳转 `/inbox`）
- [ ] 待确认审核台视图：完成 `InboxPage.vue`（顶部 `全部 / CSV 周期发现 / 截图 AI 识别` 来源筛选、「一键确认完整项」批量操作、草稿卡片行内编辑服务名/分类/金额/币种/周期/Date Picker、缺失日期或置信度 `<80%` 琥珀高亮框、`is_duplicate` 原价 vs 新价对比条、「更新原订阅 / 另存为独立新订阅」切换、确认入库实时刷新全局徽章与大盘翻页金额）
- [ ] **M2-B 验收门禁**：`npm run build` 零报错，CSV 导入、`Ctrl+V` 截图粘贴与收件箱合并/另存审批全链路交互验证通过
- **Git 提交节点**：`feat(m2-ui): build clipboard/drag import modal and inline inbox review page`

---

## [ ] M3：资产探针（Mode A/B & RDAP/TLS）、暴涨止损与详情抽屉（Probes & Spike Guard）

### [ ] M3-A：后端八类探针插件池、双重暴涨止损与编排接口（Backend & Tests）
- [ ] 探针插件架构与适配器：实现 `services/probes/base.py` & `registry.py`（`ProviderAdapter` 基类，统一前置 `ssrf.py` 校验、`follow_redirects=False`、`timeout=10s`）、`mode_a_adapters.py`（`deepseek` 含充赠拆分、`openrouter`、`siliconflow` 支持国际站 `target` 覆盖、`oneapi` 留空走 billing / 填 `oneapi_user_id` 走 `/api/user/self` 双模式）、`mode_b_adapters.py`（`openai` 组织 costs、`anthropic` 组织 cost_report 含 401/403 Admin Key 明确提示）、`infra_adapters.py`（`rdap` 根域名提取 + IANA `dns.json` 本地缓存兜底、`ssl` 异步非阻塞 TCP+TLS `CERT_NONE` 提取 DER 证书，兼容已过期负天数不中断）
- [ ] 暴涨止损与探测编排：实现 `spike_detector.py`（Mode A 充值负增量标记 `is_recharged` 剔除、Mode B 跨月归零补偿、单小时绝对上限 +「满 72h + 超底噪 `¥10/$2` + 超 7 日均值 3 倍」双重止损）与 `probe_service.py`（单探针内存锁防 `409 DUPLICATE_RUNNING`、`Semaphore(5)` 并发全量检测、失败保留原 `last_value` 不覆盖、`consecutive_failures` 计数、单次批量窗口查询组装 20 格心跳与 8 点微缩折线严禁 N+1、90 天历史清理）
- [ ] Schema 与 REST 路由：完成 `schemas/probe.py` 及 `GET/POST/PATCH/DELETE /api/v1/probes`（编辑 `secret` 留空保留原密文）、`GET /api/v1/probes/{id}/detail`（7 天时序点、日均消耗、预计可用天数、最近 30 条日志）、`POST /api/v1/probes/{id}/check`、`POST /api/v1/probes/check-all`
- [ ] **M3-A 验收门禁**：新增 `test_spike_detector.py`（充值负增量、跨月归零、`<72h` 冷启动与底噪防误报、单小时上限告警）+ 8 类适配器 Mock 解析单测 + SSRF 拦截 `127.0.0.1` 返回 `400 SSRF_BLOCKED` + 单次失败保留 `last_value` 集成测试全绿，`ruff check backend` 零报错
- **Git 提交节点**：`feat(m3-api): implement Mode A/B adapters, RDAP/TLS probes and spike guard`

### [ ] M3-B：前端探针监控台、动态表单与 7 天趋势详情抽屉（Frontend & UI）
- [ ] 原生 SVG 趋势图表：实现 `<SparklineChart />`（`104×32` 微缩折线，不足 2 点显示平缓虚线）与 `<TrendLineChart />`（`340×140` 响应式 7 天大曲线、橙色预警阈值水平虚线、鼠标悬浮圆点展示采样时间/数值/`delta` 浮层）
- [ ] 探针监控台、弹窗与详情抽屉：完成 `ProbesPage.vue`（4 分类 Tab、右上角常驻 `⚠ 部分厂商仅支持查消耗量` 悬浮说明、20 格心跳条、扫描中 `cyan` / 预警 `warn` / 故障 `danger` 电流态、单条与全部立即检测）、`ProbeModal.vue`（按 Mode A / Mode B / `oneapi` / `rdap` / `ssl` 动态渲染表单项、新建域名/SSL 默认预填 14 天阈值、触发 `SSRF_BLOCKED` 时输入框正下方常驻标红提示）与 `ProbeDetailDrawer.vue`（核心指标翻页、Mode B 预算进度条、充赠拆分、7 天大曲线、日均消耗与预计可用天数、30 条巡检日志流）
- [ ] **M3-B 验收门禁**：`npm run build` 零报错，探针增删改查、SSRF 行内标红提示、扫描电流态与详情抽屉曲线交互验证通过
- **Git 提交节点**：`feat(m3-ui): build probe dashboard, dynamic modal and 7-day trend drawer`

---

## [ ] M4：多渠道通知调度、设置中心、备份恢复与容器交付（Notifications & Delivery）

### [ ] M4-A：后端通知适配器、APScheduler 分级调度与备份/背景持久化（Backend & Tests）
- [ ] 多渠道通知与冷却分发：实现 `services/notifications/base.py`、`feishu.py`（富文本告警卡片）、`dingtalk.py`（支持可选 `SEC` HMAC-SHA256 加签 + `【SubRadar】` 前缀）、`smtp_email.py`（异步/线程池发信）与 `alert_dispatcher.py`（精确 `event_key` 去重、普通告警 24h 冷却 / 暴涨告警 6h 冷却、仅 `status=='sent'` 计入抑制、失败渠道下次巡检自动补发），完成 `schemas/notification.py` 及 `GET/POST/PATCH/DELETE /api/v1/notifications`、`POST /api/v1/notifications/{id}/test`
- [ ] 定时调度、背景上传与脱敏备份：完善 `services/scheduler.py` 注册正式作业（API 探针 1h、Infra 探针 12h、`Asia/Shanghai` 每日 `00:05` 续期与汇率刷新、`09:00` 临期扫描 + 服务启动 `30s` 延迟补扫 + 90 天历史清理）；实现 `POST/DELETE /api/v1/settings/background`（Magic Bytes 校验图片 `≤10MB` / 视频 `≤30MB`，随机文件名落盘 `data/uploads/` 并自动清理旧文件）；完善 `backup_service.py` 完成 `GET /api/v1/backup/export`（仅含掩码与 `v1:` 密文，严禁明文）与 `POST /api/v1/backup/import`（同主密钥无损恢复、异机密钥捕获 `InvalidTag` 安全降级置停用并汇总提示需补填凭证数）
- [ ] **M4-A 验收门禁**：飞书/钉钉加签/SMTP 格式与 Mock 发送测试、`alert_dispatcher` 24h/6h 冷却与失败补发测试、背景上传魔数校验测试、备份脱敏导出与同机/异机密钥降级恢复集成测试全绿，`ruff check backend` 零报错
- **Git 提交节点**：`feat(m4-api): add notification channels, APScheduler jobs, background upload and backup`

### [ ] M4-B：前端通知、AI 模型、深海背景与备份设置中心（Frontend & UI）
- [ ] 设置中心四大分区闭环：完成 `SettingsPage.vue` 完整交互：① **通知渠道管理**（飞书、钉钉含可选加签 Secret、SMTP 邮件增删改、启停开关、脱敏回显与「发送测试消息」延迟/错误内联反馈）；② **全局告警策略**（订阅提前提醒天数、域名/SSL 默认预警初值、默认冷却时长保存）；③ **AI 视觉模型配置**（Base URL、Model、API Key 掩码回显、保存与「连通性测试」）；④ **外观自定义与数据安全**（动/静深海背景切换、上传本地图片/视频实时切换零刷新、亮度滑块 `40%~115%`、省电模式、恢复默认背景；加载 Demo 二次确认、导出 JSON、导入 JSON 恢复及异机补填 Key 提示、输入 `RESET` 清空重置）
- [ ] **M4-B 验收门禁**：`npm run build` 零报错，5 大核心页面路由切换视频不断流、自定义背景持久化与全功能交互验证通过
- **Git 提交节点**：`feat(m4-ui): implement 4-section settings center with live background and backup UI`

### [ ] M4-C：单容器 Docker 构建、快捷启动脚本与开源文档收口（Release & Delivery）
- [ ] 容器与交付工程化：编写多阶段单容器 `Dockerfile`（Stage 1 `node:20-alpine` 构建前端静态产物；Stage 2 `python:3.11-slim` 安装 `tzdata` 与 `ca-certificates`，启动入口自动执行 `alembic upgrade head` 并强制 `--workers 1` 启动 `uvicorn` 防定时任务多实例重入）、`docker-compose.yml`（`TZ=Asia/Shanghai` + `./data:/app/data` 持久化挂载）、Windows 根目录快捷启动脚本 `start.bat` 及开源级 `README.md`
- [ ] **M4-C 终极验收门禁**：全量 `pytest` 测试套件 100% 通过，`ruff check backend` 零报错，前端生产打包交由 FastAPI 单端口（`8000`）托管及子路由直接刷新 SPA Fallback 验证通过，容器构建与健康探活验证通过
- **Git 提交节点**：`chore(release): add single-container Docker delivery, start script and README`（完成后可打标签 `v1.0.0`）

# SubRadar V1.0（MVP）正式工程实施规范（Engineering Specification）

> [!IMPORTANT]
> **文档定位与单一真相源（SSOT） `[已锁定]`**：本文档已完整吸收前期全部架构草稿、UI 线框及两轮工程盲区审查决议，与同目录的 `mvp_spec.md`（产品与里程碑总纲）、`prototype.html`（高保真视觉与动效参考）共同构成 **SubRadar M1–M4 正式编码阶段的唯一权威依据**。  
> **状态标识**：全文所有架构、表结构、接口契约与业务边界均处于 **100% `[已锁定]` 冻结状态**，严禁开发期擅自偏离。

---

## 一、最终项目目录结构与文件职责 `[已锁定]`

项目采用前后端同仓（Monorepo）结构，开发期前后端分离热更新（Vite Proxy `5173 -> 8000`），生产期由多阶段 Docker 构建将前端静态产物交由 `FastAPI` 单端口（`8000`）统一托管。

```text
d:\agent\SubRadar\
├── docs/
│   ├── mvp_spec.md                        # 产品定位、MVP 功能范围与 M1-M4 验收里程碑总纲
│   ├── engineering_spec.md                # 本文档（唯一权威工程实施规范）
│   ├── task.md                            # M0-M4 跨对话进度打卡与 Git 提交检查点清单
│   ├── prototype.html                     # 深海暗夜毛玻璃高保真交互原型参考
│   └── assets/                            # 默认深海静态插画与动态海浪 MP4 素材库（前端直接复用）
├── backend/
│   ├── alembic/                           # Alembic 数据库迁移脚本目录
│   │   ├── versions/                      # 版本迁移文件（M0 初始化全量 7 张表与索引）
│   │   └── env.py                         # 迁移运行环境配置
│   ├── alembic.ini                        # Alembic 配置文件
│   ├── pyproject.toml                     # Ruff 代码规范与 Pytest 异步测试配置
│   ├── app/
│   │   ├── main.py                        # FastAPI 应用入口、lifespan(DB/APScheduler)、静态资源与 SPA 托管
│   │   ├── core/
│   │   │   ├── config.py                  # Pydantic Settings 环境变量、时区与路径管理
│   │   │   ├── database.py                # SQLAlchemy 2.0 AsyncEngine + SQLite WAL/FK/busy_timeout 初始化
│   │   │   ├── exceptions.py              # AppException 基类、标准错误码枚举与全局异常处理器（含日志脱敏）
│   │   │   ├── locks.py                   # 进程内轻量异步互斥锁（防耗时任务并发重入）
│   │   │   ├── logging.py                 # RotatingFileHandler 日志初始化与敏感凭证正则擦除 Filter
│   │   │   ├── security.py                # 主密钥加载/生成(data/.master_key)、AES-256-GCM 加解密、掩码工具
│   │   │   └── ssrf.py                    # 异步 DNS 解析与私有/回环/元数据 IP 拦截器
│   │   ├── models/                        # SQLAlchemy 2.0 ORM 模型（严格对应 7 张核心表）
│   │   │   ├── __init__.py                # 统一导出 Base 与全部 Model 供 Alembic 扫描
│   │   │   ├── subscription.py            # Subscription 模型
│   │   │   ├── pending_item.py            # PendingItem 模型
│   │   │   ├── probe.py                   # Probe 与 ProbeHistory 模型
│   │   │   ├── notification.py            # NotificationChannel 与 AlertLog 模型
│   │   │   └── setting.py                 # AppSetting 模型
│   │   ├── schemas/                       # Pydantic v2 请求校验与响应序列化模型
│   │   │   ├── common.py                  # 统一错误响应、通用操作回执、Decimal 序列化类型
│   │   │   ├── dashboard.py               # 首页大盘聚合响应 Schema
│   │   │   ├── subscription.py            # 订阅 CRUD 与内置模板 Schema
│   │   │   ├── inbox.py                   # CSV/截图导入结果、待确认审批与合并 Schema
│   │   │   ├── probe.py                   # 探针 CRUD、详情曲线、历史日志 Schema
│   │   │   ├── notification.py            # 通知渠道配置（飞书/钉钉/SMTP）与告警日志 Schema
│   │   │   └── system.py                  # 系统设置、AI 配置、汇率、备份导入导出 Schema
│   │   ├── api/
│   │   │   ├── deps.py                    # 依赖注入（AsyncSession 获取等）
│   │   │   └── v1/
│   │   │       ├── router.py              # 聚合所有 /api/v1 子路由
│   │   │       ├── dashboard.py           # GET /dashboard/summary
│   │   │       ├── subscriptions.py       # 订阅 CRUD 与内置模板查询接口
│   │   │       ├── imports.py             # CSV 上传解析与截图 AI 识别接口
│   │   │       ├── inbox.py               # 待确认列表、单条确认/另存、忽略、批量确认接口
│   │   │       ├── probes.py              # 探针 CRUD、详情曲线、单条检测、全部检测接口
│   │   │       ├── notifications.py       # 通知渠道 CRUD 与测试消息发送接口
│   │   │       └── system.py              # 系统设置、背景上传、AI 连通测试、Demo 数据、JSON 备份恢复、健康检查
│   │   └── services/
│   │       ├── templates_data.py          # 内置 18 个高频国内外服务模板、别名词典与退订分步指南
│   │       ├── fx_service.py              # 6 币种汇率异步拉取、本地 DB 缓存、离线静态汇率兜底与折算服务
│   │       ├── subscription_service.py    # 订阅 CRUD、扣费日过期自动滚动续期、试用期转正服务
│   │       ├── csv_import/
│   │       │   ├── base.py                # 标准交易流水结构与编码自适应读取器(utf-8-sig / gb18030)
│   │       │   ├── wechat_parser.py       # 微信支付账单 CSV 表头定位与清洗
│   │       │   ├── alipay_parser.py       # 支付宝账单 CSV 表头定位与清洗
│   │       │   └── detector.py            # 周期扣费评分挖掘、单笔自动续费关键词提取与草稿防重写入
│   │       ├── vision_import.py           # 截图多模态模型调用、JSON 容错提取与草稿入库
│   │       ├── inbox_service.py           # 两级查重匹配、确认合并原记录 / 另存为新订阅事务处理
│   │       ├── probes/
│   │       │   ├── base.py                # ProviderAdapter 抽象基类、Capabilities 与标准化 ProbeResult
│   │       │   ├── registry.py            # 探针类型注册表工厂
│   │       │   ├── mode_a_adapters.py     # DeepSeek / OpenRouter / SiliconFlow / OneAPI 余额适配器
│   │       │   ├── mode_b_adapters.py     # OpenAI / Anthropic 组织级当月消耗账单适配器
│   │       │   ├── infra_adapters.py      # RDAP 域名到期(含 IANA Bootstrap) 与异步非阻塞 TLS 证书适配器
│   │       │   └── spike_detector.py      # 统一有效增量计算、充值/跨月剔除与暴涨双重止损判定器
│   │       ├── probe_service.py           # 探针执行编排、失败数值保护、历史写入与 90 天过期清理
│   │       ├── notifications/
│   │       │   ├── base.py                # NotificationAdapter 抽象基类与统一 AlertEvent 模型
│   │       │   ├── feishu.py              # 飞书自定义机器人卡片推送
│   │       │   ├── dingtalk.py            # 钉钉自定义机器人推送（支持可选 SEC 加签 HMAC-SHA256）
│   │       │   ├── smtp_email.py          # 异步/线程池 SMTP 邮件推送
│   │       │   └── alert_dispatcher.py    # 告警条件扫描、24h 冷却去重判定与多渠道分发日志记录
│   │       ├── backup_service.py          # 全量数据脱敏导出、同密钥恢复/异密钥安全降级导入、Demo 种子与重置
│   │       └── scheduler.py               # APScheduler 定时任务注册（API 1h、Infra 12h、每日续期/汇率/清理）
│   ├── tests/                             # pytest 自动化测试目录（SSRF、加解密、CSV 挖掘、暴涨公式、API 集成）
│   └── requirements.txt                   # Python 生产与测试依赖锁定清单
├── frontend/
│   ├── public/
│   │   └── assets/                        # 内置默认静态深海图 bg_midnight_ocean.jpg 与海浪视频 bg_night_sea.mp4
│   ├── src/
│   │   ├── main.ts                        # Vue 3 应用挂载入口
│   │   ├── App.vue                        # 顶层壳：常驻深海视频背景层 + 侧边栏 + 顶部栏 + 主视图 + 全局 Toast
│   │   ├── router/
│   │   │   └── index.ts                   # 前端路由定义（5 大核心视图）
│   │   ├── stores/
│   │   │   ├── appStore.ts                # 全局计数徽章（订阅数/预警探针数/待确认数）、外观背景配置、汇率基准
│   │   │   └── toastStore.ts              # 轻量全局通知队列管理
│   │   ├── lib/
│   │   │   ├── api.ts                     # 统一封装 fetch 客户端（JSON/Multipart、统一错误解析与标准错误码映射）
│   │   │   ├── format.ts                  # 金额格式化、币种符号、本机日期/星期格式化与剩余天数计算
│   │   │   ├── utils.ts                   # Tailwind 类名合并工具函数 cn()
│   │   │   └── imageCompress.ts           # 上传截图前端 Canvas 等比缩放压缩（长边 ≤ 2048px）
│   │   ├── types/
│   │   │   └── api.ts                     # 与后端 Pydantic Schema 严格对齐的 TypeScript 接口定义
│   │   ├── components/
│   │   │   ├── ui/                        # shadcn-vue 基础无头/极简原子组件（Dialog, Select, Switch 等）
│   │   │   ├── layout/
│   │   │   │   ├── OceanBackground.vue    # 全屏动态海浪视频/静态插画/自定义背景层（含离屏自动暂停与亮度滤镜）
│   │   │   │   ├── AppSidebar.vue         # 毛玻璃侧边导航栏 + 实时红黄徽章 + Local-First 状态牌
│   │   │   │   └── AppHeader.vue          # 吸顶毛玻璃顶栏：动态今日日期 + 快捷导入 CSV/截图 + 新增订阅
│   │   │   ├── common/
│   │   │   │   ├── SplitFlapText.vue      # 机械分割翻页数字组件（normal / warn / danger 三态）
│   │   │   │   ├── ElectricBorderCard.vue # 荧光电流旋转边框容器（warn 琥珀珊瑚红 / cyan 扫描青）
│   │   │   │   ├── SlideDrawer.vue        # 右侧滑出毛玻璃抽屉通用容器（ESC 关闭 + 遮罩点击关闭）
│   │   │   │   ├── EmptyStateCard.vue     # 空状态引导大卡片组件
│   │   │   │   └── AppToast.vue           # 右下角毛玻璃通知提示组件
│   │   │   ├── charts/
│   │   │   │   ├── DonutChart.vue         # 原生轻量 SVG 分类支出环形图（带 Hover 高亮提示）
│   │   │   │   ├── SparklineChart.vue     # 原生轻量 SVG 探针卡片微缩趋势折线
│   │   │   │   └── TrendLineChart.vue     # 原生轻量 SVG 探针抽屉 7 日大曲线（含阈值虚线与节点悬浮提示）
│   │   │   ├── modals/
│   │   │   │   ├── SubscriptionModal.vue  # 新增/编辑订阅弹窗（顶部内置模板快选 + 日期选择器 + 试用开关）
│   │   │   │   ├── ImportUploadModal.vue  # CSV / 截图上传弹窗（拖拽 + Ctrl+V 全局粘贴 + 进度态 + AI 未配引导）
│   │   │   │   └── ProbeModal.vue         # 新增/编辑资产探针弹窗（按 Mode A / Mode B / 域名 / SSL 动态表单）
│   │   │   └── drawers/
│   │   │       ├── CancelGuideDrawer.vue  # 订阅详情与关闭自动续费分步指引抽屉
│   │   │       └── ProbeDetailDrawer.vue  # 探针详情抽屉（核心指标、7 天曲线、充赠拆分、暴涨状态、历史日志）
│   │   └── pages/
│   │       ├── DashboardPage.vue          # 页面 1：总览大盘
│   │       ├── SubscriptionsPage.vue      # 页面 2：订阅账单管理
│   │       ├── ProbesPage.vue             # 页面 3：资产探针与 API 监控
│   │       ├── InboxPage.vue              # 页面 4：待确认导入审核台
│   │       └── SettingsPage.vue           # 页面 5：通知、AI 模型、外观自定义与数据备份设置
│   ├── index.html
│   ├── tailwind.config.ts
│   ├── tsconfig.json
│   ├── vite.config.ts                     # 开发代理 /api 与 /uploads -> http://127.0.0.1:8000
│   └── package.json
├── data/                                  # 运行时本地持久化卷（.gitignore 忽略内容，仅保留 .gitkeep）
│   ├── subradar.db                        # SQLite WAL 主数据库文件（运行期生成）
│   ├── .master_key                        # 自动生成的 32 字节主密钥文件（0600 权限，运行期生成）
│   ├── iana_rdap_dns.json                 # IANA RDAP Bootstrap 离线兜底与本地缓存
│   ├── uploads/                           # 用户上传的自定义图片/视频背景持久化目录
│   └── logs/                              # 脱敏轮转运行日志 app.log
├── scripts/
│   ├── dev.ps1                            # Windows 本地一键启动前后端开发脚本
│   └── dev.sh                             # macOS / Linux 本地一键启动开发脚本
├── start.bat                              # Windows 双击/命令行快捷启动入口脚本（对齐 MVP 开箱即用规范）
├── .env.example                           # 环境变量示例模板
├── Dockerfile                             # 多阶段单容器构建（Node 20 打包前端 + Python 3.11 托管全栈）
└── docker-compose.yml                     # 单端口一键启动与 ./data:/app/data 持久化挂载配置
```

---

## 二、前端技术规范与组件拆分方案

### 2.1 技术选型与工程约束 `[已锁定]`
* **核心栈**：`Vite 5+` + `Vue 3.4+`（统一使用 `<script setup lang="ts">` 组合式 API）+ `TypeScript 5+`（开启 `strict: true`）+ `Pinia`（轻量状态共享）+ `Tailwind CSS 3.4+` + `shadcn-vue` + `lucide-vue-next`。
* **零外部运行时依赖**：严禁在 `index.html` 引入任何外部 CDN 脚本或在线字体，确保纯局域网/断网环境 100% 正常渲染。
* **路由模式 `[已锁定]`**：采用 `vue-router`（HTML5 History 模式：`/`、`/subscriptions`、`/probes`、`/inbox`、`/settings`），支持浏览器前进/后退与子路径直接刷新；`<OceanBackground />` 置于 `<RouterView />` 外部根节点，切换页面零重绘、视频播放零中断；后端 `FastAPI` 对非 `/api/*`、非 `/uploads/*` 的未知 GET 路径统一配置 SPA Fallback 回退返回 `index.html`。

### 2.2 核心页面与业务组件职责边界 `[已锁定]`

| 组件名 | 输入（Props / Store） | 输出（Emits / Actions） | 核心交互职责与依赖接口 |
| :--- | :--- | :--- | :--- |
| `OceanBackground.vue` | `appStore.appearance` (`bgMode`, `customBgUrl`, `customBgType`, `brightness`, `powerSave`) | 无 | 渲染全屏深海背景；监听 `document.visibilitychange` 与 `prefers-reduced-motion` 自动暂停/恢复 `<video>`；应用 CSS `brightness()` 滤镜 |
| `AppHeader.vue` | 当前路由标题 | `openAddSub`, `openImport('csv' \| 'screenshot')` | 左侧显示页面标题与本机实时动态日期（如 `2026年12月2日 · 周三`，每分钟校准一次）；右侧提供极简操作按钮 |
| `SubscriptionsPage.vue` | 调 `GET /subscriptions` | 筛选/搜索/打开新增编辑或退订抽屉 | 提供关键字搜索、分类筛选、周期筛选及状态筛选（默认展示 `生效中(active)`，可切 `已暂停(paused) / 已退订(cancelled) / 全部`）；仅 `active` 计入首页支出统计、时间线与临期告警 |
| `SubscriptionModal.vue` | `open: boolean`, `initialData?: Subscription` | `saved`, `close` | 新增时顶部展示分类可滚动的内置模板胶囊（调 `GET /templates`），点击自动回填名称、分类、币种、周期、默认金额、`今天+周期` 日期及退订步骤；支持编辑已有订阅 |
| `CancelGuideDrawer.vue` | `subscription: Subscription` | `markCancelled`, `edit`, `close` | 展示折算成本、倒计时与分步关闭自动续费指引及官方退订外链；底部提供 **`[我已完成退订（标为已取消）]`** 快捷止损按钮（调 `PATCH /subscriptions/{id}` 置 `status='cancelled'`） |
| `ImportUploadModal.vue` | `open: boolean`, `mode: 'csv' \| 'screenshot'` | `imported(count)`, `close` | 监听弹窗打开期间的 `window` 级 `paste` 事件（支持 `Ctrl+V` 直接粘贴剪贴板截图）、拖拽与文件选择；若 `mode==='screenshot'` 且 `appStore.aiConfigured===false`，直接展示「前往设置配置视觉模型 Key」引导卡；上传前对图片执行长边 `≤2048px` 压缩；成功后自动跳转 `/inbox` |
| `ProbeModal.vue` | `open: boolean`, `initialData?: Probe` | `saved`, `close` | 根据 `probe_type` 动态渲染字段：① Mode A（`deepseek/openrouter/siliconflow/oneapi`）展示 API Key、低余额阈值、单小时暴涨上限（`oneapi` 额外展示站点 Base URL 与可选 `User ID`；`siliconflow` 可选覆盖国际站 `target`）；② Mode B（`openai/anthropic`）展示 Admin Key 提示、月度预算、预算预警阈值、单小时暴涨上限；③ `rdap/ssl` 展示目标域名（免 Key）与剩余天数预警阈值（默认预填全局 `default_infra_remind_days=14`）。若触发 `SSRF_BLOCKED` 错误，在目标输入框正下方标红展示原因 |
| `InboxPage.vue` | 调 `GET /inbox` | 确认/另存/忽略/批量确认 | 顶部提供来源筛选（`全部 / CSV 周期发现 / 截图 AI 识别`）与「一键确认完整项」；每张草稿卡片支持行内编辑 `服务名称`、`分类`、`金额`、`币种`、`周期`、`下次扣费日期(Date Picker)`；缺失日期或低置信度（`<80%`）字段带琥珀高亮框；当 `is_duplicate===true` 时显示原价 vs 新价对比条，并提供「更新原订阅（默认）」与「另存为独立新订阅」切换 |
| `SettingsPage.vue` | 调 `GET /settings` & `GET /notifications` | 配置保存/测试/上传/备份 | 划分为 4 个清晰分区卡片：① **通知渠道**（飞书 Webhook、钉钉 Webhook+可选加签 Secret、SMTP 邮件配置，均含保存、启停开关、删除与发送测试消息）；② **全局告警策略**（订阅提前提醒天数、新建域名/SSL 默认预警初值天数、默认冷却时长）；③ **AI 视觉模型配置**（Base URL、Model、API Key 掩码回显、保存与连通性测试）；④ **外观与数据安全**（动/静背景切换、上传本地图片/视频、亮度滑块、省电模式、恢复默认背景；加载 Demo、导出 JSON、导入 JSON 恢复、清空重置） |

---

## 三、后端分层架构与模块职责 `[已锁定]`

后端采用严格的四层单向依赖架构：**`API 路由层 -> Services 业务编排层 -> Adapters / Security 基础设施层 -> Models / Database 数据持久层`**。严禁在 `api/` 路由函数中直接编写 SQL 查询或直接发起外部 `httpx` 请求。

```mermaid
flowchart TD
    subgraph API["1. API 路由层 (app/api/v1)"]
        R1["dashboard / subscriptions"]
        R2["imports / inbox"]
        R3["probes / notifications / system"]
    end

    subgraph SVC["2. 业务服务层 (app/services)"]
        S1["SubscriptionService & FxService"]
        S2["CSVImport & VisionImport & InboxService"]
        S3["ProbeService & SpikeDetector"]
        S4["AlertDispatcher & BackupService"]
        SCH["APScheduler (scheduler.py)"]
    end

    subgraph INFRA["3. 插件与安全底座层 (adapters & app/core)"]
        PA["ProviderAdapter (Mode A / Mode B / RDAP / TLS)"]
        NA["NotificationAdapter (Feishu / DingTalk / SMTP)"]
        SEC["Security (AES-256-GCM) & SSRF Guard & MemoryLocks"]
    end

    subgraph DATA["4. 数据持久层 (app/models & data/)"]
        DB[("SQLite WAL (AsyncSession / aiosqlite)")]
        FS[("data/.master_key & data/uploads/")]
    end

    API --> SVC
    SCH --> SVC
    SVC --> INFRA
    SVC --> DATA
    INFRA --> SEC
    SEC --> FS
```

### 各核心模块输入、输出与职责契约

| 模块路径 | 输入（Input） | 输出（Output） | 核心职责与外部依赖 |
| :--- | :--- | :--- | :--- |
| `core/security.py` | 明文字符串 / Base64 密文 | `v1:<base64>` 密文 / 明文 / 脱敏掩码 | 启动时按 `ENV > data/.master_key` 加载或生成 32B 密钥；提供 `encrypt_str`、`decrypt_str`、`mask_secret` |
| `core/ssrf.py` | `url_or_host: str`, `allow_local: bool = False` | 校验通过的 `(hostname, port, resolved_ips)` 或抛 `SSRFBlockedError` | 异步调用 `loop.getaddrinfo` 解析全部 IPv4/IPv6，拦截回环、私有网段、链路本地（`169.254.169.254`）、多播、保留地址 |
| `services/fx_service.py` | `amount: Decimal`, `from_currency: str` | 折算后的 `CNY Decimal` 与汇率基准字典 | 优先读内存/DB 缓存汇率，每日后台更新 `open.er-api.com`（超时 5s），失败静默回退至上次成功值或内置 6 币种静态汇率常量 |
| `services/csv_import/*` | 上传的 CSV 原始字节流 `bytes` | `list[PendingItemCreate]` 草稿列表与解析统计 | 自适应 `utf-8-sig / gb18030` 解码，识别微信/支付宝表头，过滤非支出与已退款项，执行间隔稳定性打分与关键词单笔提取 |
| `services/vision_import.py` | 图片字节流 + MIME 类型 | `list[PendingItemCreate]` | 从 `app_settings` 解密读取 AI 配置，按 `SUBRADAR_ALLOW_LOCAL_AI_URL` 校验 Base URL，使用 `AsyncOpenAI(timeout=45.0)` 提取结构化订阅列表并容错剥离 Markdown 代码块 |
| `services/probes/*` | 解密后的凭证、目标域名/URL、超时设置 | 标准化 `ProbeResult`（含 `status`, `value`, `balance_type`, `currency`, `latency_ms`, `meta`, `error_code`） | 各平台独立实现 `ProviderAdapter.check()`；发请求前统一经 `ssrf.py` 校验，`follow_redirects=False`，`timeout=10.0s` |
| `services/probes/spike_detector.py` | 当前采样值、历史采样序列、探针配置 | `(delta_cost: Decimal, is_spike: bool, reason: str \| None)` | 统一处理 Mode A 充值剔除、Mode B 月初归零补偿、单小时绝对阈值判定及“满 72h + 超最小底噪 + 超 7 日均值 3 倍”动态暴涨判定 |
| `services/notifications/*` | `AlertEvent` + 解密后的渠道配置 JSON | 发送成功布尔值或异常详情 | 格式化飞书富文本卡片、钉钉 Markdown（含 `SEC` 加签计算）、SMTP 邮件；`AlertDispatcher` 统一查询 `alert_logs` 实现 24h 冷却去重 |

---

## 四、数据库最终表结构、字段、索引与关联规范 `[已锁定]`

采用 `SQLAlchemy 2.0` 异步 ORM（`sqlalchemy[asyncio]` + `aiosqlite`），通过 `Alembic` 管理结构迁移。  
**全局硬性约定**：
1. 每次建立 SQLite 连接时，通过 SQLAlchemy `connect` 事件钩子强制执行：
   * `PRAGMA journal_mode=WAL;`
   * `PRAGMA synchronous=NORMAL;`
   * `PRAGMA busy_timeout=5000;`
   * `PRAGMA foreign_keys=ON;`（SQLite 默认关闭外键级联，必须显式开启！）
2. 所有金额、预算、阈值、余额、增量字段统一使用 **`Numeric(12, 4)`**（Python 侧对应 `decimal.Decimal`），严禁使用 `Float`。
3. 所有时间戳字段统一存储带时区的 **UTC 时间**（ISO-8601），日历日期字段存储 `DATE (YYYY-MM-DD)`。

### 4.1 实体关系图（ER Diagram）

```mermaid
erDiagram
    subscriptions ||--o{ pending_items : "matched_subscription_id (ON DELETE SET NULL)"
    probes ||--o{ probe_history : "probe_id (ON DELETE CASCADE)"
    notification_channels ||--o{ alert_logs : "channel_id (ON DELETE SET NULL)"
```

### 4.2 七张核心表完整字段与索引定义

#### 表 1：`subscriptions`（正式订阅账单表）

| 字段名 | 类型 | 必填 | 默认值 | 说明与枚举约束 |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | 自增 | 主键 |
| `name` | `String(100)` | 是 | - | 服务名称（如 `Cursor Pro`） |
| `icon_code` | `String(16)` | 是 | `'SR'` | 卡片缩写字母或内置图标标识（如 `CU`、`TX`） |
| `category` | `String(32)` | 是 | `'其他'` | 预设分类：`AI 工具` / `云服务` / `影音娱乐` / `效率工具` / `开发服务` / `其他` |
| `amount` | `Numeric(12, 4)` | 是 | - | 单期扣费原币种金额（`> 0`） |
| `currency` | `String(8)` | 是 | `'CNY'` | 枚举：`CNY` / `USD` / `EUR` / `HKD` / `JPY` / `GBP` |
| `billing_cycle` | `String(16)` | 是 | `'monthly'` | 枚举：`weekly` / `monthly` / `quarterly` / `yearly` |
| `next_billing_date` | `Date` | 是 | - | 下次扣费日历日期（`YYYY-MM-DD`） |
| `is_trial` | `Boolean` | 是 | `False` | 是否处于免费试用期（到期转正后自动置为 `False`） |
| `status` | `String(16)` | 是 | `'active'` | 枚举：`active`（生效中）/ `paused`（已暂停）/ `cancelled`（已退订） |
| `cancel_guide` | `Text` | 否 | `''` | 关闭自动续费分步指引文本 |
| `cancel_url` | `String(512)` | 否 | `''` | 官方退订直达链接（仅允许 `http://` 或 `https://` 开头，防 `javascript:` XSS） |
| `notes` | `Text` | 否 | `''` | 账号备注（如绑定的微信号/邮箱，区分同平台多账号） |
| `template_key` | `String(64)` | 否 | `None` | 关联内置模板唯一标识（用于精准查重） |
| `created_at` | `DateTime(tz)` | 是 | `utc_now` | 创建时间 |
| `updated_at` | `DateTime(tz)` | 是 | `utc_now` | 更新时间 |

* **索引**：`ix_subscriptions_status_next_date (status, next_billing_date)`、`ix_subscriptions_category (category)`。

---

#### 表 2：`pending_items`（待确认导入草稿表）

| 字段名 | 类型 | 必填 | 默认值 | 说明与枚举约束 |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | 自增 | 主键 |
| `source_type` | `String(16)` | 是 | - | 枚举：`csv` / `screenshot` |
| `confidence` | `Integer` | 是 | `85` | 识别置信度百分比（`0 ~ 100`） |
| `service_name` | `String(100)` | 是 | - | 识别或归一化后的服务名称 |
| `category` | `String(32)` | 是 | `'其他'` | 自动匹配模板推断的分类，用户可改 |
| `amount` | `Numeric(12, 4)` | 是 | - | 识别出的单期金额 |
| `currency` | `String(8)` | 是 | `'CNY'` | 识别出的币种（`CNY / USD / EUR / HKD / JPY / GBP`） |
| `billing_cycle` | `String(16)` | 是 | `'monthly'` | 识别出的计费周期 |
| `next_billing_date` | `Date` | 否 | `None` | 推算或提取出的下次扣费日期（**允许为空**，为空时前端琥珀色高亮要求补填） |
| `is_trial` | `Boolean` | 是 | `False` | 是否识别为免费试用 |
| `raw_summary` | `Text` | 是 | `''` | 来源说明摘要（如 `微信账单 CSV：连续 4 个月每月 21 日扣款 ¥18.00`） |
| `is_duplicate` | `Boolean` | 是 | `False` | 是否命中现有正式订阅查重 |
| `matched_subscription_id` | `Integer` | 否 | `None` | 外键 `subscriptions.id`（`ON DELETE SET NULL`） |
| `original_amount` | `Numeric(12, 4)` | 否 | `None` | 命中查重时记录原订阅当前金额，用于前端展示涨价/降价对比 |
| `status` | `String(16)` | 是 | `'pending'` | 枚举：`pending` / `confirmed` / `ignored` |
| `created_at` | `DateTime(tz)` | 是 | `utc_now` | 创建时间 |
| `updated_at` | `DateTime(tz)` | 是 | `utc_now` | 更新时间 |

* **索引**：`ix_pending_items_status_created (status, created_at DESC)`。

---

#### 表 3：`probes`（资产探针主表）

| 字段名 | 类型 | 必填 | 默认值 | 说明与枚举约束 |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | 自增 | 主键 |
| `name` | `String(100)` | 是 | - | 探针显示名称（如 `DeepSeek 主账号`、`blog.example.com`） |
| `probe_type` | `String(24)` | 是 | - | 枚举：`deepseek` / `openrouter` / `siliconflow` / `oneapi` / `openai` / `anthropic` / `rdap` / `ssl` |
| `mode` | `String(16)` | 是 | - | 枚举：`balance`（Mode A）/ `usage`（Mode B）/ `infra`（域名与 SSL） |
| `target` | `String(512)` | 否 | `''` | `rdap/ssl` 存域名（`ssl` 支持 `host:port` 默认 `443`）；`oneapi` 存中转站 Base URL；其余官方厂商留空或存可选自定义端点 |
| `encrypted_secret` | `Text` | 否 | `None` | `AES-256-GCM` 密文（API Key / Admin Key，`rdap/ssl` 为 `None`） |
| `secret_mask` | `String(64)` | 否 | `''` | 脱敏掩码文本（如 `sk-****8f2a`，`rdap/ssl` 为空） |
| `currency` | `String(8)` | 是 | `'CNY'` | 枚举：`CNY` / `USD` / `DAYS`（`rdap/ssl` 固定为 `'DAYS'`） |
| `balance_type` | `String(16)` | 是 | - | 枚举：`official`（Mode A 官方余额）/ `usage_only`（Mode B 官方消耗）/ `expiry_days`（到期剩余天数） |
| `threshold_value` | `Numeric(12, 4)` | 是 | - | 预警阈值：Mode A 为最低余额线；Mode B 为月度消耗告警线；`rdap/ssl` 为最低剩余安全天数 |
| `monthly_budget` | `Numeric(12, 4)` | 否 | `None` | Mode B 专用：月度总预算金额（用于计算进度条与预算剩余估算） |
| `hourly_spike_limit` | `Numeric(12, 4)` | 否 | `None` | Mode A / B 专用：单小时绝对消耗止损上限（`None` 或 `0` 表示仅启用动态 3 倍均值规则或关闭绝对线） |
| `spike_enabled` | `Boolean` | 是 | `True` | Mode A / B 是否启用异常暴涨止损监控 |
| `is_enabled` | `Boolean` | 是 | `True` | 是否参与后台定时自动巡检 |
| `check_interval_min` | `Integer` | 是 | `60` | 巡检间隔分钟数（Mode A/B 默认 `60`，`rdap/ssl` 默认 `720` 即 12 小时） |
| `last_status` | `String(16)` | 是 | `'pending'` | 枚举：`pending` / `ok` / `warning` / `error` |
| `last_value` | `Numeric(12, 4)` | 否 | `None` | 最近一次**成功**探测的数值（探测失败时保留原值不覆盖） |
| `last_error` | `Text` | 否 | `None` | 最近一次失败时的简明人类可读错误原因（成功探测后清空为 `None`） |
| `consecutive_failures` | `Integer` | 是 | `0` | 连续探测失败次数（成功归零，`>= 2` 触发探针异常告警） |
| `meta_json` | `Text` | 否 | `'{}'` | JSON 字符串：如 DeepSeek `{"topped_up_balance": "3.20", "granted_balance": "1.00"}`，或 SSL/RDAP `{"expires_at": "2027-08-19T00:00:00Z", "issuer": "Let's Encrypt"}` |
| `last_checked_at` | `DateTime(tz)` | 否 | `None` | 最近一次执行探测的时间 |
| `created_at` | `DateTime(tz)` | 是 | `utc_now` | 创建时间 |
| `updated_at` | `DateTime(tz)` | 是 | `utc_now` | 更新时间 |

* **索引**：`ix_probes_mode_status (mode, last_status)`、`ix_probes_enabled_checked (is_enabled, last_checked_at)`。

---

#### 表 4：`probe_history`（探针巡检时序记录表）

| 字段名 | 类型 | 必填 | 默认值 | 说明与枚举约束 |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | 自增 | 主键 |
| `probe_id` | `Integer` | 是 | - | 外键 `probes.id`（`ON DELETE CASCADE`） |
| `status` | `String(16)` | 是 | - | 本次探测状态：`ok` / `warning` / `error` |
| `value` | `Numeric(12, 4)` | 否 | `None` | 本次探测数值（`error` 时为 `None`） |
| `delta_cost` | `Numeric(12, 4)` | 否 | `None` | 相较上一次成功记录计算出的正消耗增量（充值或跨月重置规范化后） |
| `is_recharged` | `Boolean` | 是 | `False` | Mode A 检测到余额上升（充值/赠金入账）标记 |
| `latency_ms` | `Integer` | 是 | `0` | 本次网络探测耗时毫秒数 |
| `error_message` | `Text` | 否 | `None` | 失败时的错误原因摘要 |
| `checked_at` | `DateTime(tz)` | 是 | `utc_now` | 采样时间 |

* **强制复合索引**：**`ix_probe_history_probe_id_checked_at (probe_id, checked_at DESC)`** `[已锁定]`。

---

#### 表 5：`notification_channels`（通知渠道表）

| 字段名 | 类型 | 必填 | 默认值 | 说明与枚举约束 |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | 自增 | 主键 |
| `channel_type` | `String(16)` | 是 | - | 枚举：`feishu` / `dingtalk` / `smtp` |
| `name` | `String(64)` | 是 | - | 渠道名称（如 `个人飞书提醒群`） |
| `encrypted_config` | `Text` | 是 | - | `AES-256-GCM` 加密的 JSON 配置串（见下方结构约定） |
| `config_mask` | `String(128)` | 是 | - | 脱敏展示摘要（如 `https://open.feishu.cn/.../****9c2e` 或 `smtp.qq.com (u***@qq.com)`） |
| `is_enabled` | `Boolean` | 是 | `True` | 是否启用推送 |
| `created_at` | `DateTime(tz)` | 是 | `utc_now` | 创建时间 |
| `updated_at` | `DateTime(tz)` | 是 | `utc_now` | 更新时间 |

* **`encrypted_config` 解密后 JSON 结构规范**：
  * `feishu`: `{"webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/..."}`
  * `dingtalk`: `{"webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=...", "secret": "SEC...（可选，留空表示仅关键词模式）"}`
  * `smtp`: `{"host": "smtp.qq.com", "port": 465, "username": "...", "password": "...", "from_addr": "...", "to_addr": "...", "use_tls": true}`

---

#### 表 6：`alert_logs`（告警推送与冷却去重日志表）

| 字段名 | 类型 | 必填 | 默认值 | 说明与枚举约束 |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `Integer` | PK | 自增 | 主键 |
| `event_key` | `String(128)` | 是 | - | 去重业务唯一键（如 `probe:1:low_balance`、`probe:1:spike`、`sub:3:due_3d`） |
| `event_type` | `String(32)` | 是 | - | 枚举：`sub_expiring` / `trial_expiring` / `low_balance` / `budget_exceeded` / `usage_spike` / `infra_expiring` / `probe_failed` |
| `level` | `String(16)` | 是 | `'warning'` | 枚举：`warning` / `critical` |
| `title` | `String(200)` | 是 | - | 告警标题 |
| `content` | `Text` | 是 | `''` | 告警正文快照 |
| `channel_id` | `Integer` | 否 | `None` | 外键 `notification_channels.id`（`ON DELETE SET NULL`） |
| `status` | `String(16)` | 是 | `'sent'` | 枚举：`sent` / `failed`（**仅 `status == 'sent'` 计入同一渠道 24h 冷却抑制**） |
| `error_message` | `Text` | 否 | `None` | 推送失败原因 |
| `sent_at` | `DateTime(tz)` | 是 | `utc_now` | 触发/发送时间 |

* **强制复合索引**：**`ix_alert_logs_event_key_sent_at (event_key, sent_at DESC)`** 与 `ix_alert_logs_channel_event_sent (channel_id, event_key, status, sent_at DESC)` `[已锁定]`。

---

#### 表 7：`app_settings`（系统键值配置表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `key` | `String(64)` | PK | - | 配置键名主键 |
| `value` | `Text` | 是 | `''` | 配置值（字符串或序列化 JSON；当 `is_encrypted=True` 时为 AES-GCM 密文） |
| `is_encrypted` | `Boolean` | 是 | `False` | 是否加密存储 |
| `updated_at` | `DateTime(tz)` | 是 | `utc_now` | 更新时间 |

* **内置标准 `app_settings.key` 字典**：
  * **AI 视觉提取配置**：`ai.base_url`（默认 `https://dashscope.aliyuncs.com/compatible-mode/v1`）、`ai.model`（默认 `qwen-vl-plus`）、`ai.api_key`（`is_encrypted=True`）、`ai.api_key_mask`（脱敏回显）。
  * **全局告警策略**：`alert.sub_remind_days`（JSON 数组，默认 `[7, 3]`，试用订阅自动额外交集 `[3, 1, 0]`；每日在 `Asia/Shanghai` `09:00` 扫描，且服务启动后延迟 `30s` 自动补扫一次以防关机漏报）、`alert.default_infra_remind_days`（默认 `'14'`，仅作为前端新建域名/SSL 探针时的默认预填初值，实际探测告警严格以每条探针自身的 `threshold_value` 为准）、`alert.cooldown_hours`（默认 `'24'`）、`alert.default_spike_multiplier`（默认 `'3.0'`）。
  * **外观与省电持久化**：`appearance.bg_mode`（`'video' | 'static' | 'custom_image' | 'custom_video'`，默认 `'video'`）、`appearance.custom_bg_url`（如 `'/uploads/bg_custom_xxx.mp4'`）、`appearance.brightness`（`'40' ~ '115'`，默认 `'85'`）、`appearance.power_save`（`'true' | 'false'`，默认 `'false'`）。
  * **汇率本地缓存**：`fx.rates_json`（相对于 `CNY` 的 6 币种折算率 JSON，如 `{"CNY":1,"USD":7.25,"EUR":7.65,"HKD":0.93,"JPY":0.048,"GBP":9.15}`）、`fx.updated_at`。

---

## 五、核心模块 RESTful API 接口契约（`/api/v1`） `[已锁定]`

### 5.1 首页大盘与健康检查
* **`GET /api/v1/health`**
  * **功能**：容器存活检查与调度器运行状态探活。
  * **响应 `200`**：`{"status": "ok", "scheduler_running": true, "timezone": "Asia/Shanghai", "version": "1.0.0"}`
* **`GET /api/v1/dashboard/summary`**
  * **功能**：一次请求返回首页全部大盘统计、侧边栏全局徽章数、未来 30 天时间线、异常探针与分类占比（查询前自动触发过期订阅续期校准）。
  * **响应 `200`**：
    ```json
    {
      "badges": {
        "active_subscriptions": 5,
        "warning_probes": 2,
        "pending_inbox": 3
      },
      "kpis": {
        "monthly_spend_cny": 354.67,
        "yearly_spend_cny": 4256.00,
        "pending_inbox_count": 3,
        "probes_healthy_count": 3,
        "probes_total_count": 5
      },
      "fx_rates": { "USD": 7.25, "EUR": 7.65, "HKD": 0.93, "JPY": 0.048, "GBP": 9.15, "updated_at": "2026-12-02T01:00:00Z" },
      "upcoming_30d": [
        {
          "id": 1, "name": "Cursor Pro", "icon_code": "CU", "category": "AI 工具",
          "amount": 20.00, "currency": "USD", "amount_cny": 145.00,
          "billing_cycle": "monthly", "next_billing_date": "2026-12-04",
          "days_left": 2, "is_trial": true
        }
      ],
      "abnormal_probes": [
        {
          "id": 1, "name": "DeepSeek API", "probe_type": "deepseek", "mode": "balance",
          "last_status": "warning", "last_value": 4.20, "threshold_value": 10.00,
          "currency": "CNY", "last_error": null
        }
      ],
      "category_breakdown": [
        { "category": "AI 工具", "monthly_cny": 217.50, "percentage": 61.3 }
      ]
    }
    ```

### 5.2 订阅管理与内置模板
* **`GET /api/v1/templates`**
  * **功能**：获取内置 18 个高频国内外服务模板（名称、图标码、分类、默认金额、币种、周期、退订指引、官方退订链接）。
* **`GET /api/v1/subscriptions`**
  * **Query 参数**：`category?: string`、`billing_cycle?: string`、`status?: string`（默认返全部或按筛选）、`q?: string`（按名称/备注模糊搜索）。
  * **响应 `200`**：返回订阅数组（每项附带服务端按配置时区算好的 `days_left: int` 与折合人民币 `monthly_cny: float`、`equivalent_cny: float`）。
* **`POST /api/v1/subscriptions`**
  * **请求体**：`{ "name": str, "icon_code"?: str, "category": str, "amount": number, "currency": str, "billing_cycle": str, "next_billing_date": "YYYY-MM-DD", "is_trial": bool, "cancel_guide"?: str, "cancel_url"?: str, "notes"?: str, "template_key"?: str }`
  * **响应 `201`**：新建后的完整 `SubscriptionRead` 对象。
* **`PATCH /api/v1/subscriptions/{id}`**
  * **请求体**：上述任意字段的部分更新（含 `status: "active" | "paused" | "cancelled"`）。
* **`DELETE /api/v1/subscriptions/{id}`**
  * **响应 `200`**：`{"deleted": true, "id": 1}`。

### 5.3 CSV 与截图导入、待确认收件箱
* **`POST /api/v1/imports/csv`**（`multipart/form-data`，字段 `file`，上限 `20MB`）
  * **响应 `200`**：`{"platform": "wechat" | "alipay", "scanned_rows": 412, "created_count": 2, "updated_count": 1, "items": [...]}`
* **`POST /api/v1/imports/screenshot`**（`multipart/form-data`，字段 `file`，支持 `png/jpeg/webp`，上限 `10MB`）
  * **前置校验**：若 `ai.api_key` 未配置，立即返回 `400 AI_NOT_CONFIGURED`。
  * **响应 `200`**：`{"created_count": 2, "updated_count": 0, "items": [...]}`
* **`GET /api/v1/inbox`**
  * **Query 参数**：`source_type?: "csv" | "screenshot"`（固定只查 `status == "pending"` 的记录，并在返回时动态刷新与当前 `subscriptions` 的查重对比结果）。
* **`POST /api/v1/inbox/{id}/confirm`**
  * **请求体**：
    ```json
    {
      "service_name": "腾讯视频 VIP",
      "category": "影音娱乐",
      "amount": 28.00,
      "currency": "CNY",
      "billing_cycle": "monthly",
      "next_billing_date": "2026-12-08",
      "is_trial": false,
      "save_as_new": false
    }
    ```
  * **校验与业务**：`next_billing_date` 必填（缺失返 `422 VALIDATION_ERROR`）。当 `is_duplicate == true` 且 `save_as_new == false` 时更新 `matched_subscription_id` 对应订阅的价格/币种/周期/扣费日并恢复 `active`；当 `save_as_new == true` 或无匹配项时插入新订阅（若匹配到内置模板自动继承其 `cancel_guide` 与 `cancel_url`）。草稿标为 `confirmed`。
* **`POST /api/v1/inbox/{id}/ignore`**：将该草稿 `status` 置为 `ignored`。
* **`POST /api/v1/inbox/confirm-all`**
  * **功能**：批量确认所有 `next_billing_date != null` 的待确认项（遵循默认防重更新策略），跳过缺失日期的项并返回 `{"confirmed_count": 2, "skipped_missing_date_count": 1}`。

### 5.4 资产探针与 API 监控
* **`GET /api/v1/probes`**
  * **Query 参数**：`mode?: "balance" | "usage" | "infra"`。
  * **响应 `200`**：返回探针列表，每项内联携带最近 `20` 次心跳状态数组 `recent_heartbeats: [{"status": "ok"|"warning"|"error", "checked_at": "...", "value": 4.2}]` 及最近 `8` 个采样点 `sparkline: [38, 34, ...]`（使用单次批量 `WHERE probe_id IN (...)` 窗口查询组装，严禁 N+1 查询；绝不包含 `encrypted_secret`）。
* **`GET /api/v1/probes/{id}/detail`**
  * **响应 `200`**：返回单探针完整元数据（含解析后的 `meta` 如充赠拆分、到期时间）、近 7 天时序曲线点 `trend_7d: [{"checked_at": "...", "value": 4.2, "delta_cost": 0.45}]`、动态计算的 `daily_avg_cost: number | null`、`estimated_days_left: number | null` 以及最近 30 条 `history_logs`。
* **`POST /api/v1/probes`**
  * **请求体**：
    ```json
    {
      "name": "DeepSeek 主力 Key",
      "probe_type": "deepseek",
      "target": "",
      "secret": "sk-xxxxxxxx",
      "currency": "CNY",
      "threshold_value": 10.0,
      "monthly_budget": null,
      "hourly_spike_limit": 20.0,
      "spike_enabled": true,
      "check_interval_min": 60,
      "ext_config": { "oneapi_user_id": "" }
    }
    ```
  * **行为**：先对 `target`（如有）执行 SSRF 校验（拦截直接返 `400 SSRF_BLOCKED`）→ `AES-256-GCM` 加密 `secret` 并生成 `secret_mask` → 将 `ext_config`（如 OneAPI 可选 `oneapi_user_id`）合并写入 `meta_json` 落库 → 立即异步/同步执行首次探测（超时 `10s`）写入首条 `probe_history` 并返回最新探针对象（若首次探测上游报错，探针仍成功创建但 `last_status = "error"` 并附带 `last_error`，方便用户查看或修正 Key）。
* **`PATCH /api/v1/probes/{id}`**
  * **行为**：支持修改名称、`target`（重走 SSRF 校验）、`secret`（**留空字符串或 `null` 表示保持原加密凭证不变**）、阈值、月度预算、暴涨配置、启停状态、巡检间隔与 `ext_config`（保留探测产出的动态元数据键并更新配置键）。
* **`DELETE /api/v1/probes/{id}`**：级联删除探针及其 `probe_history`。
* **`POST /api/v1/probes/{id}/check`**：立即执行单条探针探测（带进程内 `probe:{id}` 互斥锁，重复点击返 `409 DUPLICATE_RUNNING`），返回更新后的探针卡片数据。
* **`POST /api/v1/probes/check-all`**：并发执行所有 `is_enabled == true` 的探针（限制最大并发信号量 `Semaphore(5)`），返回 `{"checked_count": 5, "ok_count": 3, "warning_count": 1, "error_count": 1}`。

### 5.5 通知渠道与系统设置、备份恢复
* **`GET /api/v1/notifications`** / **`POST /api/v1/notifications`** / **`PATCH /api/v1/notifications/{id}`** / **`DELETE /api/v1/notifications/{id}`**
  * 编辑时敏感字段（`webhook_url`、`secret`、`password`）若传空或原掩码则保留数据库已有加密值不覆盖。
* **`POST /api/v1/notifications/{id}/test`**
  * **行为**：立即向该渠道发送一条标准格式测试卡片/邮件（标题固定带 `【SubRadar】连通性测试`），成功返 `200 {"sent": true, "latency_ms": 240}`，失败返 `400 NOTIFICATION_SEND_FAILED` 并带回飞书/钉钉/SMTP 原始脱敏错误说明。
* **`GET /api/v1/settings`** & **`PUT /api/v1/settings`**
  * 读写 AI 模型配置（`ai_api_key` 留空表示不修改，响应仅返 `ai_api_key_mask` 与 `ai_configured: bool`）、全局告警策略与外观参数（亮度、背景模式、省电开关）。
* **`POST /api/v1/settings/ai/test`**
  * **请求体**：可选传入临时表单 `{ "base_url"?: str, "model"?: str, "api_key"?: str }`（若 `api_key` 为空则使用库中已存密钥），发送最小化连通探测请求，返回 `{"ok": true, "latency_ms": 380, "model": "qwen-vl-plus"}`。
* **`POST /api/v1/settings/background`**（`multipart/form-data`，字段 `file`）& **`DELETE /api/v1/settings/background`**
  * **校验**：校验文件魔数（Magic Bytes），仅允许 `image/jpeg`、`image/png`、`image/webp`（上限 `10MB`）及 `video/mp4`、`video/webm`（上限 `30MB`）；使用随机安全文件名 `bg_<uuid8>.<ext>` 写入 `data/uploads/`，自动清理上一张旧自定义背景文件防磁盘泄露，更新 `app_settings` 并返回最新 `appearance` 对象。`DELETE` 恢复为默认暗夜动态海浪并删除自定义文件。
* **`POST /api/v1/demo/seed`**
  * **Query 参数**：`force?: bool = false`。若当前订阅表或探针表非空且 `force == false`，返回 `409 DATA_NOT_EMPTY` 提示前端二次确认；确认后以幂等追加方式注入演示订阅、待确认草稿与演示探针数据。
* **`DELETE /api/v1/demo/reset`**
  * **请求体**：`{"confirm_text": "RESET"}`（防误触），清空 `subscriptions`、`pending_items`、`probes`、`probe_history`、`alert_logs`（保留外观与 AI/通知基础配置，或支持可选参数全清）。
* **`GET /api/v1/backup/export`** & **`POST /api/v1/backup/import`**
  * 见第九节 9.5 备份与恢复规范。

---

## 六、统一请求与响应格式规范 `[已锁定]`

1. **字段命名规范**：所有 REST API 请求体、Query 参数与响应 JSON 键名统一采用 **`snake_case`**（如 `next_billing_date`、`monthly_budget`），与后端 Pydantic / 数据库列名完全一致，消除无意义的驼峰转换映射层。
2. **高精度数值序列化规范**：
   * 后端内部存储与所有乘除加减运算 100% 使用 `Decimal`（`Numeric(12, 4)`）。
   * Pydantic 请求字段接受 `int | float | str | Decimal` 并自动转为 `Decimal` 校验非负与范围。
   * Pydantic 响应序列化时，通过统一 `PlainSerializer` 将 `Decimal` 精确四舍五入至最多 4 位小数（`quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)`）后输出为标准 JSON `number`（前端展示金额统一 `formatCurrency(val)` 保留 2 位小数，极小 API 单次消耗最多展示 4 位小数）。
3. **时间与日期格式规范**：
   * 日历日期字段（如 `next_billing_date`）：统一使用 `YYYY-MM-DD` 字符串。
   * 时间戳字段（如 `last_checked_at`、`sent_at`）：统一使用带 `Z` 或时区偏移的 ISO-8601 字符串（如 `2026-12-02T08:30:00Z`），前端按用户浏览器时区格式化为相对时间（如 `12 分钟前`）或本地时间。
4. **成功响应包装约定**：保持 RESTful 简洁直接，直接返回业务数据对象或数组（HTTP `200` / `201`），不套冗余的 `{code: 0, data: {...}}` 外壳；失败响应统一走 HTTP `4xx / 5xx` 状态码与第七节标准错误结构体。

---

## 七、全局异常处理与标准错误码规范 `[已锁定]`

### 7.1 统一错误响应 JSON 结构
任何 `4xx` / `5xx` 响应（包括覆写 FastAPI 默认的 `RequestValidationError` 与 `HTTPException`）均强制返回以下统一结构：

```json
{
  "error": {
    "code": "SSRF_BLOCKED",
    "message": "出于安全限制，禁止探测本地回环或内网私有地址 (127.0.0.1)",
    "detail": { "field": "target" }
  }
}
```

### 7.2 标准业务错误码字典与前端交互映射

| HTTP 状态码 | `error.code` 枚举 | 触发场景 | 前端标准处理行为 |
| :--- | :--- | :--- | :--- |
| `400` | `SSRF_BLOCKED` | 探针/中转站/未豁免 AI URL 命中回环、私有 IP、云元数据地址或非法协议 | 表单 `target/base_url` 输入框标红并在正下方常驻显示 `message`，同时弹红色 Toast |
| `400` | `AI_NOT_CONFIGURED` | 未配置视觉模型 API Key 即调用截图识别或连通测试 | 弹出友好引导卡，提供「前往设置页配置视觉模型」跳转按钮 |
| `400` | `CSV_FORMAT_INVALID` | 上传非微信/支付宝账单表头、文件损坏或超大 | 上传弹窗内显示具体原因提示 |
| `400` | `NOTIFICATION_SEND_FAILED` | 飞书/钉钉签名错误、关键词不匹配或 SMTP 认证失败 | 设置页对应渠道卡片下方展示具体上游失败原因 |
| `400` | `BACKUP_INVALID` | 导入的备份 JSON 版本或结构校验不合法 | 弹出错误 Toast，事务回滚不破坏原数据 |
| `404` | `RESOURCE_NOT_FOUND` | 操作的订阅、草稿、探针或通知渠道 ID 不存在 | 弹出提示并自动刷新当前列表 |
| `409` | `DUPLICATE_RUNNING` | 同一探针/批量任务正在执行中，用户重复点击触发 | 弹出轻量提示「任务正在执行中，请稍候」 |
| `409` | `DATA_NOT_EMPTY` | 库内已有真实数据时未带 `force=true` 点击注入 Demo | 弹出二次确认框询问“追加演示数据”或“取消” |
| `413` | `FILE_TOO_LARGE` | 背景视频 `>30MB`、CSV `>20MB` 或图片 `>10MB` | 前端预先拦截 + 后端兜底拒绝并提示大小上限 |
| `422` | `VALIDATION_ERROR` | 字段缺失（如确认草稿未填 `next_billing_date`）、金额 `<=0`、非法枚举 | 对应表单项高亮边框并提示具体字段错误 |
| `502` | `AI_UPSTREAM_ERROR` | 视觉大模型超时（`>45s`）、Key 失效（401）、限流（429）或返回非结构化内容 | 展示脱敏后的上游报错摘要，保留上传弹窗允许重试 |
| `502` | `PROBE_UPSTREAM_ERROR` | 测试接口或探测上游不可达 | 标记探针错误原因，不中断服务 |
| `500` | `INTERNAL_ERROR` | 未捕获的系统内部异常 | 日志记录脱敏堆栈，向前端仅返回通用安全提示，绝不泄露路径与密钥 |

---

## 八、配置管理、环境变量与密钥安全方案 `[已锁定]`

### 8.1 环境变量清单（`.env.example`）

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `SUBRADAR_DATA_DIR` | `./data`（容器内 `/app/data`） | SQLite、`.master_key`、上传背景与日志的统一持久化根目录 |
| `SUBRADAR_DATABASE_URL` | 留空（自动拼接 `sqlite+aiosqlite:///{DATA_DIR}/subradar.db`） | 支持需要时无缝切换外部 PostgreSQL URL |
| `SUBRADAR_MASTER_KEY` | 留空（自动管理 `data/.master_key`） | 可选显式传入 32 字节 Base64 或 64 位 Hex 主密钥 |
| `SUBRADAR_TIMEZONE` | `Asia/Shanghai` | 日历日期、倒计时与每日定时巡检的基准时区 |
| `SUBRADAR_ALLOW_LOCAL_AI_URL` | `false` | 设为 `true` 时仅允许系统设置中的「AI 视觉模型 Base URL」访问本机/局域网 Ollama（资产探针始终强制拦截内网） |
| `SUBRADAR_LOG_LEVEL` | `INFO` | 日志级别（`DEBUG / INFO / WARNING / ERROR`） |
| `PORT` | `8000` | 单容器监听端口 |

### 8.2 主密钥持久化与 `AES-256-GCM` 加密规范
1. **主密钥加载顺序（防容器重建丢密钥）**：
   * 进程启动时检查 `SUBRADAR_MASTER_KEY`：若非空，解码校验长度必须为 `32 bytes`（支持 URL-safe Base64 或 64 字符 Hex，格式不合法立即拒绝启动并打印清晰指引）。
   * 若环境变量为空，检查 `{SUBRADAR_DATA_DIR}/.master_key`：若存在则读取；若不存在，使用 `secrets.token_bytes(32)` 生成密码学安全随机密钥，编码为 Base64 写入 `{SUBRADAR_DATA_DIR}/.master_key`，并在类 Unix 系统立即执行 `os.chmod(key_path, 0o600)`。
2. **密文编码格式**：
   * 每次调用 `encrypt_str(plaintext)` 时，使用 `os.urandom(12)` 生成全新 12 字节随机 `nonce`，通过 `AESGCM(master_key).encrypt(nonce, plaintext.encode('utf-8'), None)` 得到 `ciphertext_with_tag`，最终存储格式为带版本前缀的字符串：**`v1:` + `urlsafe_b64encode(nonce + ciphertext_with_tag)`**（预留 `v1:` 前缀便于未来平滑轮换密钥）。
3. **统一脱敏掩码规则（`mask_secret(s)`）**：
   * 空值返回 `""`；长度 `<= 8` 返回 `"********"`；长度 `9 ~ 14` 返回 `s[:2] + "****" + s[-2:]`；长度 `>= 15` 返回 `s[:6] + "****" + s[-4:]`（URL 类型保留协议域名与末 4 位，如 `https://open.feishu.cn/.../****9c2e`）。

---

## 九、核心业务流程与数据流转规范 `[已锁定]`

### 9.1 订阅扣费日自动滚动续期与免费试用转正流
* **触发时机**：① `APScheduler` 每日 `00:05` 与 `09:00`（`Asia/Shanghai`）定时扫描；② 调用 `GET /dashboard/summary` 或 `GET /subscriptions` 时轻量检查是否存在 `status == 'active' and next_billing_date < today_local` 的过期记录。
* **滚动算法**：
  * 对每条满足 `status == 'active'` 且 `next_billing_date < today_local` 的记录，循环按 `billing_cycle` 递增日期直至 `next_billing_date >= today_local`：
    * `weekly`：`+ timedelta(days=7)`
    * `monthly`：月份 `+1`，日期取 `min(原日, 目标月最大天数)`（例如 `1月31日` 推至 `2月28/29日`）
    * `quarterly`：月份 `+3`，同上月末截断
    * `yearly`：年份 `+1`（`2月29日` 平年推至 `2月28日`）
  * **免费试用转正自动清理**：若该记录原本 `is_trial == True`，一旦跨过原试用截止扣费日触发上述自动滚动，**同步将 `is_trial` 置为 `False`**（表示已转为正式周期计费）并提交事务。

### 9.2 CSV / 截图导入 → 两级查重 → 待确认审批入库流
1. **导入写入草稿阶段**：
   * 解析器或视觉模型产出候选列表后，对每条候选计算 `normalized_name`（去除空白符、转小写，并查询 `templates_data.py` 中的 `aliases` 别名映射表获取标准 `template_key` 与标准分类）。
   * **草稿箱幂等防重**：检查 `pending_items` 中是否已有 `status == 'pending'` 且同 `source_type`、同归一化名称的记录——若有则更新其金额、日期与摘要，不重复插入新草稿。
   * **正式表两级查重**：在 `subscriptions`（优先匹配 `status != 'cancelled'`）中按「① `template_key` 相等（非空时）；② 归一化名称相等」查找匹配项。若命中，设置 `is_duplicate = True`、`matched_subscription_id = sub.id`、`original_amount = sub.amount`。
2. **人工确认入库阶段（`POST /inbox/{id}/confirm`）**：
   * 若 `matched_subscription_id` 存在且请求参数 `save_as_new == False`：在单事务中更新原订阅的 `amount`、`currency`、`billing_cycle`、`next_billing_date`、`is_trial`，将 `status` 置为 `'active'`，**保留原订阅已有的 `category`、`cancel_guide`、`cancel_url`、`notes`**。
   * 若无匹配项或用户勾选 `save_as_new == True`：创建新 `Subscription`（若命中内置模板则自动填充模板的 `icon_code`、`cancel_guide` 与 `cancel_url`，否则取服务名前 2 个字符大写作为 `icon_code`）。
   * 将该 `PendingItem.status` 置为 `'confirmed'`，前端刷新全局徽章与大盘翻页数字。

### 9.3 探针巡检 → 暴涨/阈值判定 → 24h 冷却告警流

```mermaid
sequenceDiagram
    participant SCH as APScheduler / 手动触发
    participant PS as ProbeService
    participant AD as ProviderAdapter + SSRF
    participant SD as SpikeDetector
    participant DB as SQLite (WAL)
    participant NTF as AlertDispatcher

    SCH->>PS: check_probe(probe_id) (获取内存锁)
    PS->>AD: 解密凭证 + SSRF 校验 + 发起探测(10s)
    alt 探测网络失败 / 401 / 超时
        AD-->>PS: ProbeError(reason)
        PS->>DB: 保持 last_value 不变! last_status='error', consecutive_failures += 1, 写 probe_history(error)
        opt consecutive_failures >= 2
            PS->>NTF: 触发 probe_failed 事件 (24h 冷却校验)
        end
    else 探测成功
        AD-->>PS: ProbeResult(value, meta, latency_ms)
        PS->>SD: 计算有效增量 delta_cost & 校验双重暴涨规则
        SD-->>PS: (delta_cost, is_recharged, is_spike, spike_reason)
        PS->>PS: 比对 threshold_value 判定 last_status ('ok' | 'warning' | 'error'[如已过期<=0天])
        PS->>DB: 更新 probes(last_value, last_status, consecutive_failures=0, meta_json) + 写 probe_history
        opt 触发 low_balance / budget_exceeded / infra_expiring / usage_spike
            PS->>NTF: 派发对应 AlertEvent
            NTF->>DB: 按每个已启用渠道查 24h 内是否有 status='sent' 的同 event_key 记录
            NTF->>NTF: 向未冷却渠道推送飞书/钉钉/SMTP 并写入 alert_logs
        end
    end
```

### 9.4 告警 `event_key` 命名与 24h 冷却精确规则
* **订阅临期提醒**：默认在 `days_left in [7, 3]`（普通活跃订阅）或 `days_left in [3, 1, 0]`（免费试用订阅）时触发。`event_key` 格式为 `sub:{sub_id}:due_{days_left}d:{next_billing_date}`（这样第 7 天提醒一次后，到了第 3 天因为 key 不同仍能正常提醒第二次，而同一天内绝不重复发送！）。
* **探针低余额 / 预算超限 / 域名 SSL 临期**：`event_key` 格式为 `probe:{probe_id}:{event_type}`（如 `probe:1:low_balance`），同一渠道一旦发送成功（`status='sent'`），在 `alert.cooldown_hours`（默认 24 小时）内静默跳过；若某渠道上次发送失败（`status='failed'`），下次巡检不受冷却限制自动补发。
* **异常暴涨告警**：`event_key` 格式为 `probe:{probe_id}:usage_spike`，级别固定为 `critical`，冷却窗口缩短为 `6 小时`（既防每小时连发轰炸，又保证当天若持续盗刷能再次警示）。

### 9.5 全量 JSON 备份导出与导入恢复流
* **导出（`GET /api/v1/backup/export`）**：返回带 `Content-Disposition: attachment; filename="subradar_backup_YYYYMMDD.json"` 的 JSON 文件，包含 `schema_version: "1.0"`、`exported_at`、`subscriptions`、`pending_items`、`probes`（含 `secret_mask` 与带 `v1:` 的 `encrypted_secret`，**严禁包含明文密钥**）、`notification_channels`（同上，仅掩码与密文）、`app_settings`（排除机器临时状态）。
* **导入恢复（`POST /api/v1/backup/import`）**：
  * 校验 JSON Schema 版本与字段合法性后，在单个数据库事务内覆盖或合并恢复业务表。
  * **异机密钥兼容降级**：恢复每条含密文的探针、通知渠道和 AI Key 时，用当前实例的主密钥尝试执行一次 `decrypt_str` 验证：
    * 若解密成功（同机恢复或已同步迁移 `.master_key`）：完整保留密文，立即可用；
    * 若捕获 `InvalidTag`（换了新机器且未拷贝原 `.master_key`）：**绝不报错中断导入**，自动将该条记录的 `encrypted_secret` 置空、`is_enabled` 置为 `False`、`last_status` 置为 `'error'`、`last_error` 设为 `'备份来自不同主密钥环境，请重新填写 API Key'`，并在导入结果中汇总提示用户需补填几个凭证。

---

## 十、前端 Design Tokens 与公共组件规范 `[已锁定]`

严格复刻并规范化 `prototype.html` 与 `mvp_spec.md` 的深海暗夜毛玻璃视觉体系（单一暗色主题）：

### 10.1 核心视觉 Design Tokens（CSS Variables / Tailwind 扩展）

| Token 类别 | 名称 / 类名 | 精确参数值 | 适用范围 |
| :--- | :--- | :--- | :--- |
| **画布底色** | `--bg-abyss` | `#04070f`（文字主色 `#f1f5f9`，次级说明文字 `#94a3b8`） | `<body>` 根背景与视频未加载兜底色 |
| **毛玻璃主面板** | `.glass-panel` | `background: rgba(9, 16, 30, 0.56); backdrop-filter: blur(22px) saturate(135%); border: 1px solid rgba(148, 215, 255, 0.13); box-shadow: 0 18px 42px -18px rgba(0,0,0,0.68), inset 0 1px 0 rgba(255,255,255,0.08);` | 所有 KPI 卡、列表卡、时间线面板、设置分区卡 |
| **毛玻璃侧栏/顶栏** | `.glass-sidebar` / `.glass-header` | 侧栏 `rgba(6, 12, 24, 0.62), blur(26px)`；顶栏 `rgba(6, 12, 24, 0.48), blur(22px)`；分割线 `rgba(148, 215, 255, 0.10)` | 左侧固定 `256px (w-64)` 导航栏与顶部 `64px (h-16)` 吸顶栏 |
| **极简主按钮** | `.btn-primary` | `background: #ffffff; color: #090d16; border: 1px solid #ffffff; border-radius: 8px; font-weight: 600;`（Hover: `#e2e8f0`；去除一切渐变与发光阴影） | 全局所有主提交/新增/确认按钮（Vercel / Linear 风格） |
| **极简次级按钮** | `.btn-secondary` | `background: rgba(255, 255, 255, 0.09); border: 1px solid rgba(255, 255, 255, 0.18); color: #f8fafc; border-radius: 8px;`（Hover: `rgba(255,255,255,0.16)`） | 导入 CSV、截图识别、立即检测、发送测试消息等次级操作 |
| **语义状态色** | 健康 / 预警 / 危险 / 探测青 | 健康 `Emerald (#34d399)`；预警 `Amber (#fbbf24)`；危险/过期/错误 `Rose (#fb7185)`；扫描高亮 `Cyan (#22d3ee)` | 状态圆点、徽章、折线图线条与电流边框 |

### 10.2 核心动效与图表公共组件规范
1. **`<SplitFlapText :value="str" :variant="'normal'|'warn'|'danger'" :size="'sm'|'md'|'lg'|'xl'" />`**
   * 将输入字符串逐字符拆分为机械翻页牌（小数点 `.`、逗号 `,`、空格与斜杠采用无底色紧凑槽位 `.flap-dot`）；当 `:value` 发生变更时，仅对数值发生变化的字符位重新触发 `splitFlapIn` 3D X 轴翻转动画（`480ms cubic-bezier(0.22, 1, 0.36, 1)`，错峰延迟 `45ms`），避免无关重渲染闪烁。
2. **`<ElectricBorderCard :variant="'none'|'warn'|'danger'|'cyan'">`**
   * 当 `variant === 'none'` 时退化为普通 `.glass-panel`；激活时外层 `padding: 1.5px; border-radius: 1rem; overflow: hidden`，伪元素使用 `conic-gradient` 3 秒匀速旋转（`warn` 用琥珀橙粉、`danger` 用珊瑚深红、`cyan` 仅用于 `probing===true` 扫描中态）。**严禁在普通健康卡片上滥用电流边框**。
3. **三个原生轻量 SVG 图表组件**
   * `DonutChart.vue`：接收 `items: {category: string, value: number, percentage: number}[]`，使用 `<circle stroke-dasharray>` 绘制环形图，鼠标悬停某段时高亮放大 `stroke-width` 并在圆心展示该分类金额。
   * `SparklineChart.vue`：`104×32` 视口微缩面积折线图，数据点不足 2 个时显示平缓虚线占位。
   * `TrendLineChart.vue`：`340×140` 响应式 SVG 趋势图，支持绘制橙色 `stroke-dasharray="4 3"` 预警阈值水平虚线，鼠标移入圆点展示精确采样时间、数值与 `delta` 浮层。

---

## 十一、日志、监控、测试与单容器部署规范 `[已锁定]`

### 11.1 日志与敏感信息擦除规范
* 使用 Python 标准 `logging` 配置控制台输出 + `RotatingFileHandler("{DATA_DIR}/logs/app.log", maxBytes=5*1024*1024, backupCount=3, encoding="utf-8")`。
* **强制挂载 `SensitiveDataFilter`**：在每条日志格式化落盘前，通过预编译正则将匹配 `sk-[A-Za-z0-9_-]{8,}`、`SEC[A-Za-z0-9]{10,}`、`hook/[A-Za-z0-9-]{10,}`、`"password"\s*:\s*"[^"]+"` 的片段自动替换为 `[REDACTED]`。

### 11.2 自动化测试必测清单（`backend/tests/`）
每个里程碑合入前必须通过 `pytest` 核心用例验证：
1. `test_security.py`：`AES-256-GCM` 随机 Nonce 加密不同性、篡改密文触发 `InvalidTag`、`data/.master_key` 自动生成与复用、各长度字符串掩码脱敏正确性。
2. `test_ssrf.py`：拦截 `127.0.0.1`、`localhost`、`[::1]`、`10.0.0.1`、`172.16.0.5`、`192.168.1.1`、`169.254.169.254`、`file:///etc/passwd`；验证 `allow_local=True` 仅在显式传参时放行本地端口。
3. `test_csv_import.py`：构造真实表头格式的 `UTF-8-SIG` 微信账单与 `GB18030` 支付宝账单样本，验证表头跳过、退款剔除、月度固定扣费识别、涨价识别、单笔「自动续费」关键词命中及二次重复上传幂等性。
4. `test_spike_detector.py`：验证 Mode A 充值负增量被标记为 `is_recharged` 且不拉低均值、Mode B 跨月归零正常取当月新值、新建 `<72h` 或低于底噪（`¥10 / $2`）不误报 3 倍暴涨、超过单小时绝对上限立即告警。
5. `test_subscription_rollover.py`：验证 `1月31日` 月付滚动至 `2月28日`、`is_trial=True` 跨过到期日自动滚动并将 `is_trial` 清为 `False`。

### 11.3 单容器构建与运行规范（`Dockerfile` & `docker-compose.yml`）
* **多阶段 `Dockerfile`**：
  * Stage 1 (`node:20-alpine`)：拷贝 `frontend/`，执行 `npm ci && npm run build` 产出纯静态文件 `/frontend/dist`。
  * Stage 2 (`python:3.11-slim`)：安装 `tzdata` 与 `ca-certificates`（确保 TLS 证书链验证与 `Asia/Shanghai` 时区完整），安装 `backend/requirements.txt`，拷贝 `backend/` 与 Stage 1 的 `/frontend/dist` 至 `/app/static`。
  * 启动入口脚本：先执行 `alembic upgrade head` 自动完成数据库建表/平滑升级，再执行 **`uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`**（**严禁设置 `workers > 1`**，防止进程内 `APScheduler` 多实例并发重复调度！）。
* **`docker-compose.yml` 标准模板**：
  ```yaml
  services:
    subradar:
      build: .
      container_name: subradar
      restart: unless-stopped
      ports:
        - "8000:8000"
      environment:
        - TZ=Asia/Shanghai
        - SUBRADAR_TIMEZONE=Asia/Shanghai
        - SUBRADAR_DATA_DIR=/app/data
        - SUBRADAR_ALLOW_LOCAL_AI_URL=false
      volumes:
        - ./data:/app/data
  ```

---

## 十二、关键技术实现方案与边界处理细则

### 12.1 八类资产探针（`ProviderAdapter`）协议对接细则

| `probe_type` | 模式与单位 | 请求端点与方法 | 鉴权方式 | 关键解析路径与边界处理 |
| :--- | :--- | :--- | :--- | :--- |
| `deepseek` | Mode A (`CNY`) | `GET https://api.deepseek.com/user/balance` | `Authorization: Bearer {key}` | 读取 `balance_infos` 中 `CNY`（无则取首项）的 `total_balance`，并将 `topped_up_balance` 与 `granted_balance` 写入 `meta_json` |
| `openrouter` | Mode A (`USD`) | `GET https://openrouter.ai/api/v1/credits` | `Authorization: Bearer {key}` | 计算精确剩余余额 `data.total_credits - data.total_usage`，`meta_json` 记录总充值与已用额 |
| `siliconflow` | Mode A (`CNY/USD`) | `GET {target\|https://api.siliconflow.cn}/v1/user/info` | `Authorization: Bearer {key}` | 默认走国内站 `api.siliconflow.cn`（支持 `target` 覆盖国际站 `https://api.siliconflow.com`，经 SSRF 校验）；读取 `data.totalBalance`，`meta_json` 记录 `chargeBalance` 与 `giftBalance` |
| `oneapi` | Mode A (`USD/CNY`) | ① 未填 `oneapi_user_id`：`{target}/v1/dashboard/billing/subscription` + `usage`<br>② 已填 `oneapi_user_id`：`GET {target}/api/user/self` | `Authorization: Bearer {key}`（模式②附带 `New-Api-User: {uid}`） | 先对 `{target}` 执行严格 SSRF 校验；模式①算 `hard_limit_usd - (total_usage / 100.0)`；模式②按站点配额比例读取 `data.quota / quota_per_unit`（默认 `500000`）算出账户总钱包真实余额 |
| `openai` | Mode B (`USD`) | `GET https://api.openai.com/v1/organization/costs?start_time={month_start_utc}&limit=31` | `Authorization: Bearer {admin_key}` | 累加当月所有 bucket `results[].amount.value` 作为当月已消耗 `value`；若返回 `403` 明确提示“需使用 `sk-admin-` 组织级 Admin Key” |
| `anthropic` | Mode B (`USD`) | `GET https://api.anthropic.com/v1/organizations/cost_report?starting_at={month_start_iso}` | `x-api-key: {admin_key}` + `anthropic-version: 2023-06-01` | 累加当月成本项（注意美分转美元单位换算），`401/403` 提示需 `sk-ant-admin` 组织级 Admin Key |
| `rdap` | Infra (`DAYS`) | 基于 IANA `dns.json` 路由至对应 TLD RDAP Server `GET {rdap_base}/domain/{root_domain}` | 免 Key（附标准 `Accept: application/rdap+json`） | 先剥离 URL 协议/路径并提取注册根域名（如 `blog.subradar.dev -> subradar.dev`），校验 RDAP 服务器 URL 安全后请求；遍历 `events[]` 查找 `eventAction == "expiration"` 解析 `eventDate` 换算距今天数 |
| `ssl` | Infra (`DAYS`) | 原生异步 TCP + TLS 握手 `{host}:{port\|443}`（带 SNI `server_hostname=host`） | 免 Key | 先对 `host` 执行严格 SSRF 校验；使用 `asyncio.wait_for(asyncio.open_connection(...), timeout=10.0)`；通过受控 `SSLContext(CERT_NONE)` 获取二进制证书（`getpeercert(binary_form=True)`）并用项目已有的 `cryptography.x509.load_der_x509_certificate` 解析精确 `not_valid_after_utc` 和 `issuer`（**即使证书已过期或自签名也能精确拿到过期天数如 `-3 天` 并标为 `error`，绝不会因握手抛异常而丢失证书日期！**） |

### 12.2 微信 / 支付宝 CSV 解析与周期挖掘细则
1. **文件解码**：先尝试 `raw_bytes.decode("utf-8-sig")`，若抛 `UnicodeDecodeError` 则回退 `raw_bytes.decode("gb18030")`，仍失败抛 `CSV_FORMAT_INVALID`。
2. **动态表头扫描**：逐行扫描前 35 行，当某行同时包含 `{"交易时间", "金额"}`（微信含 `"交易对方"` 与 `"收/支"`；支付宝含 `"交易对方"` 与 `"收/支"`、`"交易状态"`）时锁定为 CSV Header 行，忽略此行之前的账户说明与尾部的统计汇总行。
3. **清洗与评分**：
   * 仅保留 `收/支 == "支出"` 且状态不含 `退款 / 关闭` 的记录；剥离金额中的 `¥`、`,` 与空格转为 `Decimal`。
   * **规则 1（单笔强特征直提）**：商品名或交易备注命中关键词 `("自动续费", "免密支付", "自动扣费", "周期扣款", "连续包月", "连续包年")` 的商户，取最新一笔金额推算下次扣费日，置信度赋 `78%`（若同商户同时满足多次规律间隔则升级至 `95%+`）。
   * **规则 2（多笔间隔挖掘）**：同一归一化商户出现 `>= 2` 次扣款，按日期升序计算相邻间隔天数序列 $D_1, D_2, \dots$：
     * 月度判定：所有间隔落在 `[27, 33]` 天内；
     * 季度判定：所有间隔落在 `[87, 94]` 天内；
     * 年度判定：所有间隔落在 `[360, 370]` 天内；
     * 周度判定：出现 `>= 3` 次且所有间隔落在 `[6, 8]` 天内且金额完全相等（严防日常餐饮外卖误判）。
   * 以最近一次扣款日期 + 识别周期推算 `next_billing_date`（若推算日已早于今日则按 9.1 节滚动至最近未来日）。

### 12.3 截图视觉模型结构化提取 Prompt 与容错规范
* 系统 Prompt 强制约束模型仅输出纯 JSON 对象 `{"items": [{"service_name": str, "amount": number, "currency": "CNY"|"USD"|..., "billing_cycle": "monthly"|"yearly"|..., "next_billing_date": "YYYY-MM-DD"|null, "is_trial": bool, "confidence": int, "note": str}]}`，严禁编造图片中未出现的日期（看不见具体扣款日必须输出 `null`）。
* 服务端解析响应文本时，先用正则剥离可能包裹的 ```` ```json ... ``` ```` 代码围栏，再用 `Pydantic` 逐条校验（单条脏数据记录警告并跳过，不因某一条格式瑕疵导致整张长图提取全部失败）。

### 12.4 内置 18 个高频服务退订模板清单（`templates_data.py`）
M1 阶段开箱即内置以下 18 个模板（含标准分类、默认币种/周期、别名词典及中文分步关闭续费指引）：
* **国内高频（10 个）**：腾讯视频 VIP、爱奇艺黄金 VIP、哔哩哔哩大会员、网易云音乐黑胶 VIP、QQ 音乐豪华绿钻、百度网盘超级会员、夸克网盘 SVIP、WPS 超级会员、阿里云（轻量/ECS）、京东 PLUS 会员。
* **海外与开发者高频（8 个）**：ChatGPT Plus、Cursor Pro、Claude Pro、GitHub Copilot、Apple iCloud+、Notion Plus、Spotify Premium、YouTube Premium。

### 12.5 钉钉机器人加签（`SEC...`）签名计算细则
当 `dingtalk` 渠道配置中包含非空 `secret`（如 `SECxxx`）时，发送请求前按钉钉官方规范计算毫秒时间戳 `timestamp = str(round(time.time() * 1000))`，待签字符串为 `f"{timestamp}\n{secret}"`，使用 `hmac.new(secret.encode('utf-8'), string_to_sign.encode('utf-8'), digestmod=hashlib.sha256).digest()` 后做 `urllib.parse.quote_plus(base64.b64encode(hmac_code))`，拼接 `&timestamp={timestamp}&sign={sign}` 至 Webhook URL，消息正文统一携带 `【SubRadar】` 前缀以同时兼容纯关键词模式。

---

## 十三、研发流程、原子提交与质量门禁规范（Engineering Workflow & DoD） `[已锁定]`

借鉴一线科技大厂（Google Small CLs、字节/阿里前后端契约先行与 Trunk-Based Development）核心研发纪律，针对本单仓全栈（Monorepo）MVP 制定以下防退化强制准则（14 步精密切片与章节锚点清单详见 `docs/task.md`）：

### 13.1 精密切片颗粒度与章节精准锚定（Small CLs & Section Pinning）
* **单步体量硬上限（防 AI 输出压缩模糊）**：保留 `M1 ～ M4` 四大业务纵向里程碑，内部按天然模块边界切分为 **14 个高内聚原子子步（`M1.1 ～ M4.4`）**。每个子步核心改动严格控制在 **3 ～ 5 个业务文件（约 300 ～ 600 行代码）**，严禁单步混写跨层巨量文件导致后半程细节丢失或测试简化。
* **章节精准锚定（Section Pinning）**：执行任一子步前，必须按 `docs/task.md` 标注的精确章节号（如 `engineering_spec.md §5.2 / §9.1`）与原型行号区间（如 `prototype.html L620-L770`）定向精读契约与样式参数，严禁凭泛读印象盲写。
* **分层推进顺序**：同一里程碑内严格遵循 **「协议/算法底座 -> 服务与 REST API（`pytest` 锁定契约）-> 公共动效/SVG 组件 -> 业务页面与交互闭环」** 的单向推进顺序。

### 13.2 主干开发与 Conventional Commits 提交规范
* **主干绿灯与提交节奏（Green Mainline）**：统一在 `main` 主干推进。每完成 1 个原子子步（`Mx.y`）并通过 13.3 门禁后，立即执行**本地 `git commit` 存档**（确保回滚颗粒度精确到单模块）；每完成 1 个大里程碑（`M1 / M2 / M3 / M4`）可统一执行 `git push` 同步远端。
* **约定式提交格式（Conventional Commits）**：
  * 格式：`<type>(<scope>): <imperative summary>`
  * 标准 `type`：`feat`（新功能）、`fix`（缺陷修复）、`refactor`（重构）、`test`（测试补强）、`docs`（文档）、`chore`（构建/容器/杂项）。
  * 标准 `scope`：`m0`、`m1.1`、`m1.2`、`m1.3`、`m2.1`、`m2.2`、`m2.3`、`m3.1`、`m3.2`、`m3.3`、`m3.4`、`m4.1`、`m4.2`、`m4.3`、`m4.4`、`m5.1`、`m5.2`、`m5.3`。
* **安全防泄密红线**：每次 `git add` 前必须核验 `git status`，严禁将 `.env`、`data/*`（`!data/.gitkeep` 除外，严防泄露 `.master_key` 与 `subradar.db`）、`node_modules/`、`frontend/dist/`、`.venv/` 纳入版本库。

### 13.3 子步准出标准（Definition of Done, DoD）
* **通用代码可审阅性规范（Code Reviewability）**：
  * **模块与组件头注释**：所有核心 Python 模块、ORM 模型与前端核心库/复合组件顶部需附带一句话中文职责说明，交代其在分层架构中的定位。
  * **重要函数与边界注释**：关键业务函数、算法逻辑（如月末安全滚动、CSV 周期评分、暴涨双重止损、冷却去重）及安全/测试隔离设计（如惰性连接池、SSRF 豁免边界、密文前缀与外键级联）必须编写简明中文注释说明“为什么这样做”及核心边界条件；严禁堆砌逐行复述语法的无意义废话注释。
* **后端子步准出门禁**：
  1. 静态检查：`ruff check backend` 零告警；
  2. 自动化测试：`pytest backend/tests` 全绿（新增外部 HTTP/SMTP/AI 调用的测试必须使用 Mock/Fixture 隔离，严禁单测依赖真实外网或污染仓库 `data/` 目录）；
  3. 数据库迁移（如有模型变更）：`alembic upgrade head` 零报错。
* **前端子步准出门禁**：
  1. 严格类型检查：`npm run typecheck`（`vue-tsc --noEmit`，`strict: true`）零报错；
  2. 生产打包校验：`npm run build` 零报错，且 `index.html` 与组件中零外部 CDN 运行时依赖；
  3. 视觉与交互还原：严格核对 `docs/prototype.html` 对应行段的毛玻璃参数、翻页数字错峰动画、电流边框克制使用规则、空状态与错误码行内提示。

---

## 附录：第二轮细化边界决议归档（`D-01 ～ D-05` `[已锁定]`）

以下 5 项跨文档落地细节已于 2026-12-02 经用户确认**「全部采纳」**并同步合入本规范正文，至此本文档无任何未决待确认项：

1. **`D-01` OneAPI 双模式兼容与硅基流动/Anthropic 对接边界 `[已锁定]`**：OneAPI 探针提供可选 `oneapi_user_id`（存 `meta_json`），留空走 `sk-` 兼容计费端点（`/v1/dashboard/billing/*`），填写则带 `New-Api-User` 请求头调 `/api/user/self` 查询账户总钱包真实余额；硅基流动默认走国内站 `api.siliconflow.cn` 并允许 `target` 覆盖为国际站；Anthropic 走组织级 `cost_report` 接口。
2. **`D-02` 前端路由与单端口 SPA Fallback `[已锁定]`**：采用 `vue-router` HTML5 History 模式（`/`、`/subscriptions`、`/probes`、`/inbox`、`/settings`），`<OceanBackground />` 置于路由外层保证切页视频不断流，FastAPI 对未知前端路径回退返回 `index.html`。
3. **`D-03` 订阅三态筛选与「已完成退订」止损闭环 `[已锁定]`**：仅 `active` 计入首页支出统计、30 天时间线与临期提醒；订阅管理页提供状态筛选（默认展示生效中），退订指南抽屉底部提供 **`[我已完成退订（标为已取消）]`** 快捷归档按钮。
4. **`D-04` 全局预警初值与每日扫描调度时刻 `[已锁定]`**：全局域名/SSL 默认预警天数（14 天）仅作为新建探针表单初值，实际告警以单探针 `threshold_value` 为准；订阅临期扫描固定在 `Asia/Shanghai` 每日 `09:00` 执行，并在服务启动 30 秒后自动补扫一次防关机漏报。
5. **`D-05` 单一真相源（SSOT）文档收敛 `[已锁定]`**：前期过渡草稿与过程扫描记录已全部清理归并，`docs/` 目录仅保留 **`docs/mvp_spec.md` + `docs/engineering_spec.md` + `docs/task.md` + `docs/prototype.html` + `docs/assets/`** 作为正式开发的唯一工程权威依据。

---

## 十四、跨三端原生桌面客户端与自动化发行规范（`M5` Tauri v2 + Python Sidecar） `[已锁定]`

为使普通用户无需安装 Python / Node.js / Docker、无需打开浏览器，直接从 GitHub Releases 下载安装包即可像原生桌面软件一样运行（同时 100% 兼容现有 Web / Docker 单容器部署），制定以下工业级三端桌面封装规范：

### 14.1 桌面双进程与动态端口架构（Tauri v2 + PyInstaller Sidecar）
1. **双形态无损共存**：
   * **Docker / Web 模式**：前端 `api.ts` 使用相对路径 `/api/v1/*`，由同源 FastAPI（`:8000`）单端口统一托管。
   * **Desktop 原生桌面模式（Windows / macOS / Linux）**：由 Rust 编写的 **`Tauri v2`** 原生主进程打包内置 `frontend/dist` 静态资源（走 `tauri://localhost` 极速本地协议），同时在后台以隐藏子进程（`externalBin` Sidecar，零黑框命令行）拉起由 `PyInstaller` 冻结编译的 **`subradar-engine`** 独立可执行文件。
2. **动态空闲端口分配与启动握手**：
   * Tauri 主进程启动时通过 `TcpListener::bind("127.0.0.1:0")` 向操作系统申请一个 guaranteed 空闲回环端口 `{PORT}`（彻底杜绝用户电脑 `8000` 端口冲突导致软件打不开）。
   * Tauri 将 `--port {PORT}` 与操作系统标准用户数据目录 `--data-dir {OS_APP_DATA_DIR}/data` 传递给 `subradar-engine` 边车进程，并通过 Tauri 初始化脚本注入 `window.__SUBRADAR_API_BASE__ = "http://127.0.0.1:{PORT}"`。
   * 前端 `api.ts` 与上传图片 URL 解析器自动识别 `window.__SUBRADAR_API_BASE__`（未注入时默认为空串 `""`，零侵入保持 Web/Docker 100% 兼容）；后端 CORS 放行 `tauri://localhost` 与 `http://tauri.localhost` 源。
   * Tauri 在后台轮询 `http://127.0.0.1:{PORT}/api/v1/health` 就绪后再平滑呈现主窗口（或结束启动骨架态），确保用户首屏绝不看到连接报错。

### 14.2 操作系统标准数据隔离与系统托盘常驻（System Tray & Lifecycle）
1. **程序与用户数据物理分离（升级覆盖安装零丢数据）**：
   * 严禁将数据写入安装目录（如 `C:\Program Files` 或 `/Applications`）。Tauri 自动解析三端系统标准应用数据目录传给后端 `SUBRADAR_DATA_DIR`：
     * **Windows**：`%APPDATA%\com.subradar.app\data`
     * **macOS**：`~/Library/Application Support/com.subradar.app/data`
     * **Linux**：`~/.local/share/com.subradar.app/data`
2. **单实例锁与右下角/顶部菜单栏系统托盘常驻**：
   * 集成 `tauri-plugin-single-instance`：用户重复双击桌面图标时，自动唤醒并置顶已运行的窗口，严禁拉起多个实例争抢 SQLite 锁。
   * **关闭按钮最小化至托盘**：拦截主窗口 `CloseRequested` 事件——点击右上角 `×` 时隐藏窗口（`window.hide()`）退入系统托盘，后台 `subradar-engine` 与 `APScheduler` 定时探针巡检照常静默运行；托盘右键菜单提供 **`打开 SubRadar 主界面`** 与 **`彻底退出`**。
   * **干净回收无僵尸进程**：当用户点击托盘「彻底退出」或系统关机退出应用时，Tauri 在 `RunEvent::Exit` 钩子中显式终止 `ChildCommand` 边车进程，绝不在宿主机残留孤儿 `subradar-engine` 进程。

### 14.3 PyInstaller 冻结引擎与三端 CI/CD 矩阵发版规范
1. **`subradar-engine` 独立冻结规范（`backend/sidecar_main.py` & `scripts/build_sidecar.py`）**：
   * 冻结二进制内无需依赖外部 `alembic` CLI 命令：启动时在异步引擎上安全执行幂等 Schema 初始化/Alembic 编程式升级，随后直接调用 `uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, workers=1, log_config=None))` 启动单 Worker 服务。
   * 产出的二进制按 Tauri v2 `externalBin` 规范自动附带 Rust Target Triple 后缀（如 `subradar-engine-x86_64-pc-windows-msvc.exe`、`subradar-engine-aarch64-apple-darwin`、`subradar-engine-x86_64-unknown-linux-gnu`）。
2. **GitHub Actions 三端矩阵自动发版（`.github/workflows/release-desktop.yml`）**：
   * 当推送 `v*` 标签（如 `v1.0.0`）或手动 `workflow_dispatch` 触发时，并行在 GitHub 官方托管机编译三大平台原生安装包并自动上传至 **GitHub Releases**：
     * **Windows (`windows-latest`)**：产出 `SubRadar_x64-setup.exe`（NSIS 安装向导）与 `.msi`；
     * **macOS (`macos-latest` & Intel)**：产出 `SubRadar_aarch64.dmg`（Apple Silicon）与 `SubRadar_x64.dmg`；
     * **Linux (`ubuntu-22.04`)**：产出 `.deb` 与免安装通用的 `.AppImage`。

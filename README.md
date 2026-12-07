# SubRadar V1.0

**Local-First 个人数字订阅止损 × AI API 余额/账单监控 × 域名/TLS 资产探针三合一雷达**

SubRadar 是一款面向开发者与数字工具重度用户的本地优先（Local-First）全栈资产管家。无需部署 MySQL、PostgreSQL 或 Redis，单文件 `SQLite (WAL)` 即可毫秒级承载「周期订阅管理與中文退订指南」、「微信/支付宝账单 CSV 挖掘与截图 AI 识别」、「8 类 AI API 余额/账单与域名 SSL 探针」、「双重异常暴涨止损」以及「飞书/钉钉加签/邮件冷却去重推送」。

---

## 核心特性

1. **订阅止损闭环与多币种离线折算**
   - 内置 **18 个国内外高频服务退订模板**（Cursor、ChatGPT、Claude、Copilot、iCloud+、腾讯视频、B 站、阿里云等），滑出右侧抽屉即可查看分步关闭自动续费指引，支持一键归档「已完成退订」。
   - 支持 `CNY / USD / EUR / HKD / JPY / GBP` 6 币种 `Decimal` 定点数精确折算（自动缓存公开汇率 + 断网静态兜底）。
   - 到期自动按周/月/季/年安全滚动续期（含月末 `1月31日 -> 2月28/29日` 截断），免费试用期跨日自动转正并提前重点预警。

2. **低摩擦账单导入与人工审核收件箱**
   - **微信 / 支付宝 CSV 挖掘**：自适应 `UTF-8-SIG / GB18030` 编码，跳过说明头行与退款记录；支持多次等间隔规律挖掘及单笔「自动续费 / 免密支付」关键词直提。
   - **截图视觉 AI 提取**：支持拖拽选图或 `Ctrl + V` 直接粘贴剪贴板截图，前端 Canvas 自动等比压缩长边 `<= 2048px`，对接任意 OpenAI 兼容多模态模型（Qwen-VL / GPT-4o / 本地 Ollama）。
   - **两级查重合并**：自动识别同名或同模板涨价订阅，支持「更新原订阅价格」或「另存为独立新订阅（多账号）」。

3. **八类资产探针（Mode A / Mode B / Infra）与双重暴涨止损**
   - **Mode A（官方实时余额直查）**：`DeepSeek`（拆分充值与赠金）、`OpenRouter`、`硅基流动 SiliconFlow`（支持国内/国际站）、`OneAPI / NewAPI`（兼容令牌计费与 `New-Api-User` 账户总钱包双模式）。
   - **Mode B（组织当月消耗账单）**：`OpenAI`（`sk-admin-`）、`Anthropic`（`sk-ant-admin`），配套月度预算进度条与剩余估算。
   - **基础设施免密钥探针**：`RDAP` 注册根域名到期天数（含 IANA Bootstrap 本地缓存与离线兜底）、异步非阻塞 `TLS/SSL` 证书到期探测（即使证书已过期或自签名也能精确算出负天数如 `-3 天`）。
   - **双重异常暴涨止损引擎**：自动剔除 Mode A 充值负增量与 Mode B 跨月账单归零干扰；满足「单小时增量 > 绝对上限」或「采样满 72h + 超最小底噪（`¥10 / $2`）+ 超近 7 日均值 3 倍」立即触发 `critical` 止损告警；网络单次故障自动保留上次有效数值防误报。

4. **多渠道通知与深海暗夜毛玻璃体验**
   - 原生支持**飞书富文本交互卡片**、**钉钉自定义机器人（支持 `SEC...` HMAC-SHA256 加签）**与**异步非阻塞 SMTP 邮件**，具备按渠道独立的 `24h / 6h` 冷却抑制与发送失败自动补发机制。
   - 深海暗夜毛玻璃 UI：常驻路由外层的动态海浪视频/静态深海背景（切页零中断，支持 `40%~115%` 亮度滤镜、省电自动暂停与 Magic Bytes 校验自定义图片/视频上传）、机械分割翻页数字（Split-Flap）与克制的荧光电流边框。

---

## 系统架构

```mermaid
flowchart LR
    subgraph Browser["Vue 3 + TypeScript + Tailwind SPA"]
        UI["5 Core Pages\nDashboard / Subscriptions / Probes / Inbox / Settings"]
        BG["Persistent OceanBackground\n(Video / Static / Custom Upload)"]
    end

    subgraph Container["Single-Container FastAPI (:8000, --workers 1)"]
        API["REST API (/api/v1/*)\n+ Static & SPA History Fallback"]
        SCH["APScheduler\n60m API / 720m Infra / 00:05 & 09:00 Cron / +30s Catch-up"]
        SEC["Security Core\nAES-256-GCM (.master_key) + Async SSRF Guard + Log Redactor"]
        ADP["Adapters\n8 Probe Adapters + CSV/Vision Parsers + Feishu/DingTalk/SMTP"]
    end

    subgraph Volume["Local Persistent Volume (./data)"]
        DB[("SQLite WAL\nsubradar.db")]
        KEY[".master_key\n(32B AES Key)"]
        UP["uploads/ & logs/"]
    end

    UI <-->|"JSON / Multipart"| API
    SCH --> ADP
    API --> ADP
    ADP --> SEC
    API --> DB
    SEC --> KEY
    API --> UP
```

---

## 快速上手（支持原生桌面客户端 & Docker 双形态）

### 方式零：直接下载桌面客户端安装包（零环境依赖，最推荐普通用户）

无需安装 Python、Node.js 或 Docker，直接前往仓库右侧 **[Releases](../../releases)** 页面下载对应系统的原生桌面安装包：

| 操作系统 | 推荐安装包格式 | 安装与常驻说明 | 本地数据存储目录（升级重装不丢数据） |
| :--- | :--- | :--- | :--- |
| **Windows 10 / 11 (x64)** | `SubRadar_*_x64-setup.exe` | 双击按向导安装；点击窗口 `×` 自动缩小至**右下角系统托盘**继续后台巡检，右键托盘可彻底退出 | `%APPDATA%\com.subradar.app\data` |
| **macOS (Apple Silicon M1~M4)** | `SubRadar_*_aarch64.dmg` | 拖入 `Applications` 即可；顶部菜单栏常驻雷达图标 | `~/Library/Application Support/com.subradar.app/data` |
| **macOS (Intel)** | `SubRadar_*_x64.dmg` | 同上 | `~/Library/Application Support/com.subradar.app/data` |
| **Linux (Ubuntu / Debian / 通用)** | `.deb` 或 `.AppImage` | `sudo dpkg -i *.deb` 或 `chmod +x *.AppImage && ./SubRadar*.AppImage` | `~/.local/share/com.subradar.app/data` |

> **macOS 首次打开提示**：由于开源版本未附带付费 Apple Developer 商业公证签名，macOS 首次启动若弹出“无法验证开发者”，请在访达 `/Applications` 中 **按住 `Control` 右键点击 `SubRadar.app` -> 选择「打开」**，或在终端执行一次：
> ```bash
> xattr -cr /Applications/SubRadar.app
> ```

---

### 方式一：Docker Compose 一键部署（适合 NAS / 家庭服务器 7×24 小时挂机）

只需安装 Docker，一条命令完成前后端多阶段编译、数据库自动迁移与单端口托管：

```bash
docker compose up -d --build
```

启动后浏览器访问：**http://localhost:8000**  
所有 SQLite 数据、加密主密钥 `.master_key`、自定义上传背景与脱敏日志均持久化保存在宿主机 `./data` 目录。

---

### 方式二：Windows 一键启动（本地开箱即用）

1. 确保本机已安装 **Python 3.11+** 与 **Node.js 20+**。
2. 首次初始化虚拟环境并安装依赖：
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip install -r backend/requirements.txt
   cd frontend && npm install && cd ..
   ```
3. 双击根目录 **`start.bat`**（或在终端运行 `.\start.bat`）：
   - 脚本将自动检查构建前端静态包、执行 `alembic upgrade head` 迁移，并以单端口 `http://127.0.0.1:8000` 启动并打开浏览器。

---

### 方式三：前后端分离热重载（开发模式）

- **Windows PowerShell**：
  ```powershell
  .\scripts\dev.ps1
  ```
- **macOS / Linux**：
  ```bash
  chmod +x scripts/dev.sh && ./scripts/dev.sh
  ```
  开发模式下后端运行在 `http://127.0.0.1:8000`，前端 Vite HMR 运行在 `http://127.0.0.1:5173`（自动代理 `/api` 与 `/uploads`）。

---

## 环境变量说明（`.env`）

复制根目录 `.env.example` 为 `.env` 即可按需调整（全部具备开箱即用默认值）：

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `SUBRADAR_DATA_DIR` | `./data`（容器内 `/app/data`） | SQLite 数据库、`.master_key`、自定义背景与日志持久化根目录 |
| `SUBRADAR_DATABASE_URL` | 留空 | 留空自动拼接 `sqlite+aiosqlite:///{DATA_DIR}/subradar.db` |
| `SUBRADAR_MASTER_KEY` | 留空 | 可选显式指定 32 字节 Base64 或 64 位 Hex 主密钥；留空自动生成并持久化至 `data/.master_key` |
| `SUBRADAR_TIMEZONE` | `Asia/Shanghai` | 账单日历滚动、剩余天数计算与每日定时巡检的基准时区 |
| `SUBRADAR_ALLOW_LOCAL_AI_URL` | `false` | 设为 `true` 时**仅**豁免「AI 视觉模型 Base URL」访问本机/局域网 Ollama（资产探针与通知 Webhook 永久强制拦截内网地址） |
| `SUBRADAR_LOG_LEVEL` | `INFO` | 日志级别（`DEBUG / INFO / WARNING / ERROR`） |
| `PORT` | `8000` | 单容器或 `start.bat` 监听端口 |

> **单 Worker 部署铁律**：由于后台定时巡检采用进程内 `APScheduler`，启动 `uvicorn` 时必须保持 `--workers 1`（`Dockerfile` 与 `start.bat` 已锁定），切勿调大 Worker 数量以免触发多实例并发重复推送。

---

## 安全与隐私设计

- **100% Local-First 存储**：无任何第三方云端账号同步与遥测上报，账单流水与密钥完全留在本地磁盘。
- **`AES-256-GCM` 认证加密**：所有探针 API Key、通知 Webhook/加签密钥/邮箱密码及视觉模型 Key 均采用每次随机 12B Nonce 的 `AES-256-GCM`（`v1:` 版本前缀）加密入库；API 响应仅回显掩码（如 `sk-pro****8f2a`），绝不返回明文或密文。
- **全链路异步 SSRF 防护**：所有外部请求发出前统一异步解析全部 `A / AAAA` 记录，强制阻断 `127.0.0.0/8`、`::1`、RFC1918 私有网段、CGNAT、`169.254.169.254` 云元数据地址及非 `http/https` 伪协议，并关闭 HTTP 自动重定向（`follow_redirects=False`）防 302 绕过。
- **脱敏备份与异机主密钥安全降级**：`GET /api/v1/backup/export` 导出的 JSON 零明文密钥；迁移至新机器未同步原 `.master_key` 时，`POST /api/v1/backup/import` 会自动捕获 `InvalidTag` 将失效凭证安全停用并提示补填，绝不中断订阅与免密钥探针数据的恢复。
- **文件头魔数（Magic Bytes）校验与路径隔离**：上传截图与自定义背景均校验二进制文件头魔数（拒绝脚本伪造图片后缀），静态托管使用 `Path.is_relative_to` 严格阻断目录穿越。
- **日志敏感词实时擦除**：全局挂载 `SensitiveDataFilter`，落盘前自动将异常栈与消息中的 `sk-*`、`SEC*`、Webhook Token 与密码替换为 `[REDACTED]`。

---

## 自动化测试与代码质量

```powershell
# 1. 后端 Ruff 静态代码规范检查
.\.venv\Scripts\ruff check backend

# 2. 后端全量异步测试套件（76+ 用例，tmp_path 完全隔离不触碰真实 data/）
.\.venv\Scripts\pytest backend/tests

# 3. 前端严格 TypeScript 类型检查与生产打包
npm --prefix frontend run build
```

---

## 维护者发版指南（自动编译三端桌面安装包）

仓库已内置 GitHub Actions 跨平台自动构建流水线（[`.github/workflows/release-desktop.yml`](.github/workflows/release-desktop.yml)）。维护者无需在本地配置多系统交叉编译环境，只需推送 `v*` 版本标签：

```bash
git tag -a v1.0.0 -m "Release SubRadar v1.0.0"
git push origin main --tags
```

GitHub 官方托管机将自动并行启动 **Windows / macOS (Apple Silicon & Intel) / Ubuntu Linux** 构建矩阵，依次冻结 Python 边车引擎（`subradar-engine`）并编译打包 `.exe`、`.msi`、`.dmg`、`.deb`、`.AppImage` 自动上传至 **GitHub Releases**（也可在 GitHub 页面 `Actions -> Release Desktop Apps -> Run workflow` 手动一键触发）。

---

## 工程文档索引

- 产品与里程碑总纲：[docs/mvp_spec.md](docs/mvp_spec.md)
- 权威工程实施规范：[docs/engineering_spec.md](docs/engineering_spec.md)
- 原子切片任务清单：[docs/task.md](docs/task.md)

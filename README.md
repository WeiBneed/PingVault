<div align="center">

<img src="src-tauri/icons/128x128@2x.png" width="108" height="108" alt="PingVault Logo" />

# PingVault

**Local-First 跨平台桌面客户端：个人数字订阅止损 × AI 余额/编程配额燃料表 × 域名/TLS 资产监控金库**

**简体中文** · [English](README_EN.md)

[![Latest Release](https://img.shields.io/github/v/release/WeiBneed/PingVault?style=for-the-badge&logo=github&label=下载桌面客户端&color=22d3ee)](https://github.com/WeiBneed/PingVault/releases/latest)
[![Build Status](https://img.shields.io/github/actions/workflow/status/WeiBneed/PingVault/ci.yml?branch=main&style=for-the-badge&logo=githubactions&label=CI)](https://github.com/WeiBneed/PingVault/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-34d399?style=for-the-badge)](LICENSE)

[**📥 前往 Releases 下载安装包（Windows / macOS / Linux）**](https://github.com/WeiBneed/PingVault/releases/latest)

</div>

---

## 🧭 PingVault 是做什么的？

> [!TIP]
> **PingVault 是一款 100% 本地优先（Local-First）的跨平台原生桌面应用**（基于 Tauri v2 + Vue 3 + FastAPI）。
> 它把你分散在各处的 **个人订阅账单**、**21+ 家 AI API 余额与编程助手配额**、**公有云财务** 以及 **域名 / SSL 证书到期时间** 统一收进一个桌面金库里，双击安装、托盘静默常驻，**零云端托管、零遥测，所有密钥 AES-256-GCM 加密保存在你自己的电脑本地**。

## 🎯 它解决了什么问题？

| 😫 常见痛点 | ✅ PingVault 的解决方案 |
| :--- | :--- |
| **订阅刺客防不胜防**：试用期忘了取消、多币种账单散落各处、退订入口藏得太深 | **订阅止损大盘**：6 大币种离线折算 + 到期/试用转正提前预警 + 内置 **18 家高频服务分步退订指南** |
| **AI 余额与额度太分散**：DeepSeek、OpenRouter、Claude Code、Cursor、Copilot 每次都要挨个登录查 | **21+ 自动化探针**：一屏实时监控 AI 余额、编程助手燃料表、公有云账单，支持**异常暴涨消耗自动告警** |
| **域名 / SSL 突然过期停服**：个人博客、API 域名或证书到期忘了续费导致服务挂掉 | **免密基础设施巡检**：内置 RDAP 域名到期与 TLS/SSL 证书剩余天数探测，到期前桌面弹窗 / 邮件 / 飞书 / 钉钉通知 |
| **不敢把 API Key 交给云端记账网站**：担心第三方 SaaS 跑路或泄露密钥 | **100% Local-First**：无需注册账号、不依赖外部数据库，所有数据与主密钥只留在你的本地磁盘 |

<div align="center">
  <img src="assets/preview-dashboard.png" width="92%" alt="PingVault 冰川晴空液态玻璃总览大盘" />
  <br />
  <sub>▲ 冰川晴空液态玻璃总览大盘：多币种月度/年度支出翻页看板、近期扣费倒计时与消费构成</sub>
  <br /><br />
  <img src="assets/preview-probes.png" width="92%" alt="PingVault 21+ AI 与公有云资产探针监控台" />
  <br />
  <sub>▲ 21+ AI 余额 / 编程助手配额燃料表 / 公有云财务 / 域名与 SSL 证书探针监控台</sub>
</div>

---

## 📥 下载与安装（零依赖开箱即用）

请点击进入 **[GitHub Releases 最新发行版页面](https://github.com/WeiBneed/PingVault/releases/latest)**，在底部的 **Assets** 栏下载对应系统的安装包：

| 操作系统 | 下载安装包格式 | 安装与系统托盘说明 | 本地数据隔离目录（升级重装不丢数据） |
| :--- | :--- | :--- | :--- |
| **Windows 10 / 11 (x64)** | `PingVault_*_x64-setup.exe` | 双击按向导安装；点击右上角 `×` 自动隐藏至**右下角系统托盘**继续后台巡检，右键托盘可彻底退出 | `%APPDATA%\com.pingvault.app\data` |
| **macOS (Apple Silicon M1~M4)** | `PingVault_*_aarch64.dmg` | 打开 `.dmg` 拖入 `Applications` 即可；顶部菜单栏常驻图标 | `~/Library/Application Support/com.pingvault.app/data` |
| **macOS (Intel)** | `PingVault_*_x64.dmg` | 同上 | `~/Library/Application Support/com.pingvault.app/data` |
| **Linux (Ubuntu / Debian / 通用)** | `.deb` 或 `.AppImage` | `sudo dpkg -i *.deb` 或 `chmod +x *.AppImage && ./PingVault*.AppImage` | `~/.local/share/com.pingvault.app/data` |

> **💡 macOS 首次打开提示**：由于开源社区构建未附带付费 Apple Developer 公证签名，macOS 首次启动若提示“无法验证开发者”，请在访达 `/Applications` 中 **按住 `Control` 右键点击 `PingVault` -> 选择「打开」**，或在终端运行一次：
> ```bash
> xattr -cr /Applications/PingVault.app
> ```

---

## ✨ 核心功能亮点

1. **订阅止损闭环与多币种离线折算**
   - 内置 **18 个国内外高频服务退订模板**（Cursor、ChatGPT、Claude、Copilot、iCloud+、腾讯视频、B 站、阿里云等），点击卡片滑出抽屉查看分步关闭自动续费指南，支持一键标为「已取消」。
   - 支持 `CNY / USD / EUR / HKD / JPY / GBP` 6 币种 `Decimal` 定点数精确折算（自动更新汇率缓存 + 纯离线静态汇率兜底）。
   - 扣费日过期自动按周/月/季/年安全滚动续期（含月末截断），免费试用期跨日自动转正并在到期前重点预警。

2. **低摩擦账单导入与人工审核收件箱**
   - **微信 / 支付宝 CSV 周期挖掘**：自适应 `UTF-8-SIG / GB18030` 编码，清洗表头与退款记录；智能识别多次等间隔周期扣款及单笔「自动续费 / 免密支付」关键词。
   - **截图 AI 识别**：支持拖拽选图或窗口内直接 **`Ctrl + V` 粘贴剪贴板截图**，Canvas 自动压缩长边 `<= 2048px`，兼容通义千问 Qwen-VL / GPT-4o / 本地 Ollama。
   - **两级查重对比**：自动匹配已有同名订阅并高亮涨价/降价幅度，支持「更新原订阅」或「另存为独立新订阅」。

3. **21+ 资产探针引擎 V2（声明式目录 + 5 大协议驱动）与双重暴涨止损**
   - **AI 模型与聚合网关实时余额（Mode A）**：`DeepSeek`（拆分充/赠）、`硅基流动 SiliconFlow`、`OpenRouter`、`Moonshot (Kimi)`、`智谱 BigModel / Z.ai`、`One-API / New-API`（单令牌 & 总钱包双模式）、`LiteLLM Proxy`。
   - **公有云财务余额与组织账单**：纯标准库零臃肿 SDK 签名直连 `阿里云（含百炼）`、`腾讯云（含混元）`、`火山引擎（含豆包 Ark）`、`Vultr`、`DigitalOcean` 以及 `OpenAI` / `Anthropic` 组织月度账单。
   - **AI 编程助手配额燃料表（Quota %）**：支持 `Claude Code (5h/7d 窗口)`、`GitHub Copilot 高级请求`、`Cursor Pro 快速请求`、`OpenAI Codex CLI` 剩余百分比与窗口重置时间追踪（支持手动填 Token 或桌面端按需授权只读本机 CLI 凭证）。
   - **免凭证基础设施 & 万能自定义 JSON 探针**：`RDAP` 域名到期、`TLS/SSL` 证书到期（支持过期负天数），以及无需改代码即可接入任意小众平台的 **「万能自定义 HTTP JSON 探针」**。
   - **双重异常暴涨止损**：自动剔除充值负增量与月初账单归零干扰；触发「单小时增量 > 绝对上限」或「满 72h + 超底噪（`¥10 / $2`）+ 超近 7 日均值 3 倍」立即推送紧急止损告警；单次网络抖动自动保留上次有效数值。

4. **原生系统级弹窗 + 多渠道通知与清爽液态玻璃（Liquid Glass）主题**
   - 内置**零配置本机原生系统弹窗**（Windows 通知中心 / macOS Notification Center / Linux D-Bus，隐藏在系统托盘后台巡检时也能第一时间弹出提醒），同时支持**飞书富文本卡片**、**钉钉自定义机器人（可选 `SEC` HMAC-SHA256 加签）**与**异步 SMTP 邮件**，具备按渠道独立的 `24h / 6h` 冷却去重与失败自动补发。
   - 内置 **4 套可一键切换的液态玻璃与深海视觉主题**（`冰川晴空` / `薄荷冰晶` / `暮云紫晶` / `深海暗夜`，支持顶部导航栏免跳转速切、亮度调节、省电模式与自定义壁纸）、机械分割翻页数字（Split-Flap）与荧光扫描电流边框。

---

## 🏗️ 桌面客户端架构

```mermaid
flowchart LR
    subgraph DesktopApp["PingVault 原生桌面应用 (Tauri v2)"]
        Win["原生无边框/毛玻璃窗口\n(Vue 3 + TypeScript + Tailwind)"]
        Tray["系统托盘常驻\n(关闭窗口后台持续巡检)"]
        Engine["pingvault-engine 隐藏边车进程\n(FastAPI + APScheduler + 8 类探针)"]
    end

    subgraph UserDisk["系统用户数据目录 (AppData / Application Support)"]
        DB[("SQLite WAL\npingvault.db")]
        KEY[".master_key\n(32B AES-256-GCM)"]
        UP["uploads/ & logs/"]
    end

    Tray --> Win
    Win <-->|"127.0.0.1:{动态空闲端口}"| Engine
    Engine --> DB
    Engine --> KEY
    Engine --> UP
```

---

## 🔒 安全与隐私保障

- **100% Local-First**：零云端同步、零遥测追踪，卸载或升级安装包时用户数据目录独立保留。
- **`AES-256-GCM` 本地硬件级随机密钥加密**：所有 API Key、Webhook 与邮箱授权码均使用独立 12B Nonce 加密落盘，界面与接口仅回显脱敏掩码。
- **全链路异步 SSRF 防护**：外部探针与通知请求强制拦截 `127.0.0.1`、局域网私有段及云元数据地址，禁用重定向绕过。
- **脱敏备份与异机恢复降级**：导出的备份 JSON 零明文凭证；跨电脑恢复即使未拷贝 `.master_key` 也会自动安全降级停用失效凭证而不中断账单恢复。
- **二进制文件头魔数（Magic Bytes）校验 & 日志脱敏**：严防伪造后缀文件，运行日志自动将密钥擦除为 `[REDACTED]`。

---

## 🛠️ 源码开发与构建（面向贡献者）

如果您希望从源码在本地调试或自行编译桌面安装包，需准备 **Python 3.11+**、**Node.js 20+** 与 **Rust stable**：

```powershell
# 1. 安装后端依赖与 PyInstaller，并编译当前平台的隐藏边车引擎
python -m venv .venv
.\.venv\Scripts\pip install -r backend/requirements.txt pyinstaller
.\.venv\Scripts\python scripts/build_sidecar.py

# 2. 安装前端依赖并启动 Tauri 桌面开发窗口
cd frontend && npm install && cd ..
npx @tauri-apps/cli@latest dev

# 3. 打包生成当前系统的原生桌面安装程序（输出至 src-tauri/target/release/bundle/）
npx @tauri-apps/cli@latest build
```

### 维护者如何发布新版本安装包？

仓库已配置 GitHub Actions 四路跨平台自动打包流水线（[`.github/workflows/release-desktop.yml`](.github/workflows/release-desktop.yml)）。推送 `v*` 标签后，GitHub 云端将自动编译出 Windows `.exe/.msi`、macOS `.dmg`（M 芯片 + Intel）和 Linux `.deb/.AppImage` 并发布到 Releases 页面：

```bash
git tag -a v1.0.0 -m "Release PingVault v1.0.0"
git push origin main --tags
```

---

## 📄 开源协议

本项目基于 [MIT License](LICENSE) 开源。

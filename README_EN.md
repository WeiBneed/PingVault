<div align="center">

<img src="src-tauri/icons/128x128@2x.png" width="108" height="108" alt="PingVault Logo" />

# PingVault

**Local-First Cross-Platform Desktop App for Subscription Stop-Loss × AI API Balance & Coding Quota Fuel Gauge × Domain/SSL Radar**

[简体中文](README.md) · **English**

[![Latest Release](https://img.shields.io/github/v/release/WeiBneed/PingVault?style=for-the-badge&logo=github&label=Download%20Desktop%20App&color=22d3ee)](https://github.com/WeiBneed/PingVault/releases/latest)
[![Build Status](https://img.shields.io/github/actions/workflow/status/WeiBneed/PingVault/ci.yml?branch=main&style=for-the-badge&logo=githubactions&label=CI)](https://github.com/WeiBneed/PingVault/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-34d399?style=for-the-badge)](LICENSE)

[**📥 Download Desktop Installers (Windows / macOS / Linux)**](https://github.com/WeiBneed/PingVault/releases/latest)

</div>

---

<div align="center">
  <img src="assets/preview-dashboard.png" width="92%" alt="PingVault Liquid Glass Dashboard" />
  <br />
  <sub>▲ Glacial Sky Liquid Glass Dashboard: Split-flap multi-currency spend, upcoming renewals & breakdown</sub>
  <br /><br />
  <img src="assets/preview-probes.png" width="92%" alt="PingVault 21+ AI & Cloud Probes" />
  <br />
  <sub>▲ 21+ AI API Balances, Coding Quota Fuel Gauges, Cloud Billing & Domain/SSL Expiry Probes</sub>
</div>

**PingVault** is a **100% Local-First** native desktop application built with **Tauri v2 + Vue 3 + FastAPI (PyInstaller sidecar) + SQLite WAL**. Double-click to install and keep it running quietly in your system tray — zero cloud accounts, zero telemetry, and every API key is encrypted locally with hardware-grade **AES-256-GCM**.

---

## ✨ Why PingVault?

- **Stop Silent Subscription Bleeds**: Track recurring subscriptions across `CNY / USD / EUR / HKD / JPY / GBP` with automatic rollover, free-trial expiration warnings, 18 built-in step-by-step cancellation guides, and AI screenshot / CSV bill import.
- **21+ Built-in AI, Cloud & Coding Quota Probes**:
  - **AI API Balances (Mode A)**: DeepSeek (top-up vs. grant split), OpenRouter, SiliconFlow, Moonshot (Kimi), Zhipu BigModel, One-API / New-API (token & wallet modes), LiteLLM Proxy.
  - **AI Coding Assistant Fuel Gauges (Quota %)**: Claude Code (5h/7d windows), GitHub Copilot Premium Requests, Cursor Pro Fast Requests, OpenAI Codex CLI — supports manual token or opt-in read-only local CLI session reuse.
  - **Cloud Billing & Org Usage**: Zero-bloat stdlib-signed Aliyun (incl. DashScope), Tencent Cloud, Volcengine (Ark), DigitalOcean, Vultr, plus OpenAI (`sk-admin-`) & Anthropic (`sk-ant-admin`) monthly org cost trackers.
  - **Domain & SSL + Custom JSON Probe**: Credential-free IANA RDAP domain expiry, async TLS/SSL certificate expiry (exact negative days if expired), and a universal **Custom HTTP JSON Probe** for any niche platform.
- **Dual Usage-Spike Stop-Loss**: Automatically filters out top-ups and monthly resets; alerts immediately if hourly spend exceeds your hard cap or 3× your 7-day baseline (with 72h cold-start and noise-floor protection).
- **Native OS Notifications + Multi-Channel Alerts**: Zero-config Windows Toast / macOS Notification Center / Linux D-Bus popups even when minimized to tray, plus Feishu, DingTalk (HMAC-SHA256), and SMTP Email with independent 24h / 6h cooldowns.
- **Airy Liquid Glass & Abyss Themes**: Switch instantly between 4 built-in themes (*Glacial Sky*, *Mint Breeze*, *Twilight Crystal*, *Abyss Ocean*) with split-flap counters and GPU-accelerated caustics.

---

## 📥 Download & Install

Grab the installer for your OS from **[GitHub Releases](https://github.com/WeiBneed/PingVault/releases/latest)**:

| OS | Installer | Notes | Local Data Directory |
| :--- | :--- | :--- | :--- |
| **Windows 10 / 11 (x64)** | `PingVault_*_x64-setup.exe` | Closing the window minimizes to the system tray for 24/7 monitoring | `%APPDATA%\com.pingvault.app\data` |
| **macOS (Apple Silicon / Intel)** | `PingVault_*_aarch64.dmg` / `x64.dmg` | Drag to `Applications`; runs in the menu bar | `~/Library/Application Support/com.pingvault.app/data` |
| **Linux (Ubuntu / Debian)** | `.deb` / `.AppImage` | `sudo dpkg -i *.deb` or `chmod +x *.AppImage` | `~/.local/share/com.pingvault.app/data` |

> **macOS first-launch tip**: Because community builds are unsigned, right-click `PingVault.app` → **Open**, or run `xattr -cr /Applications/PingVault.app`.

---

## 🔒 Security & Privacy

- **100% Local-First**: All SQLite records and `.master_key` stay strictly on your machine.
- **AES-256-GCM Encryption**: Every API key, AccessKey, webhook, and SMTP credential is encrypted at rest with a unique 12-byte nonce.
- **Full-Stack Async SSRF Guard**: Blocks loopback, RFC1918 private subnets, and cloud metadata IPs while seamlessly supporting local desktop proxy TUN Fake-IP (`198.18.0.0/15`).

---

## 🛠️ Build from Source

Requires **Python 3.11+**, **Node.js 20+**, and **Rust stable**:

```bash
python -m venv .venv
.venv/Scripts/pip install -r backend/requirements.txt pyinstaller
.venv/Scripts/python scripts/build_sidecar.py
cd frontend && npm install && cd ..
npx @tauri-apps/cli@latest dev
```

## 📄 License

MIT © PingVault Contributors

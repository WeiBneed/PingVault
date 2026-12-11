# Changelog

All notable changes to **PingVault** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- 补全开源社区治理文件：GitHub Issue/PR 模板、`CONTRIBUTING.md`、`SECURITY.md` 与 `CHANGELOG.md`。

### Changed
- 全面完成品牌与仓库迁移至 `WeiBneed/PingVault`，统一边车进程名 `pingvault-engine`、数据库名 `pingvault.db`、系统托盘标识与环境变量前缀 `PINGVAULT_*`。

## [1.0.1] - 2026-12-11

### Changed
- 优化中英文 README 文档结构与桌面端下载指引。
- 移除公开仓库中的内部文档目录。

## [1.0.0] - 2026-12-07

### Added
- 首个正式版本发布：基于 Tauri v2 + Vue 3 + FastAPI 的本地优先桌面端数字资产与订阅雷达。
- 支持订阅管理、多币种汇率换算、AI 视觉账单导入、8 类自动化探针（AI 余额 / 额度 / 域名 / SSL / 服务器探针等）与多渠道告警通知。
- 支持 Windows / macOS / Linux 三端 GitHub Actions 自动构建与发布。

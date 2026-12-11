# Contributing to PingVault

感谢你对 **PingVault** 的关注！无论是提交 Bug 报告、补充新的探针驱动、改进前端体验，还是完善文档，我们都非常欢迎。

## 本地开发环境准备

- **Python**: 3.11+（推荐 3.12 / 3.13）
- **Node.js**: 20+
- **Rust & Tauri CLI**（仅在需要调试或打包桌面客户端时安装）

### 1. 启动后端与前端

```bash
# 安装后端依赖
cd backend
pip install -e ".[dev]"

# 安装前端依赖
cd ../frontend
npm install
```

在项目根目录可使用一键脚本启动开发服务：
- Windows (PowerShell): `.\scripts\dev.ps1`
- macOS / Linux: `./scripts/dev.sh`

## 提交 PR 前的检查

在发起 Pull Request 之前，请确保本地通过以下全部校验：

```bash
# 1. Python 代码规范检查
ruff check backend scripts

# 2. 后端单元测试
cd backend && pytest

# 3. 前端类型检查与生产构建
cd frontend && npm run build
```

## 贡献新探针驱动

如果你想为 PingVault 适配新的 AI API 余额平台、Coding 额度服务或基础设施探针：
1. 在 `backend/app/services/probes/` 下实现对应的探针适配器，并在 `catalog.py` 中注册元数据；
2. 遵循 SSRF 防护规范，禁止绕过 URL 校验或明文打印用户凭证；
3. 在 `backend/tests/` 中补充对应的 Mock 单元测试。

## 行为准则

请保持友善、理性与建设性的沟通，共同维护良好的开源社区氛围。

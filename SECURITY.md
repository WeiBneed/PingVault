# Security Policy

## 安全设计原则

PingVault 坚持 **Local-First（本地优先）** 架构，所有敏感数据仅保存在用户本地设备中：

- **凭证静态加密**：API Key、SMTP 密码与 Webhook 密钥均通过本地主密钥加密后写入 SQLite（`data/pingvault.db`），日志与 API 响应均执行脱敏处理。
- **SSRF 防护**：探针请求内置目标 URL 校验，默认拦截内网 / 回环地址（`127.0.0.1`、`169.254.169.254`、私有网段等），防止服务端请求伪造。
- **零遥测与零云端托管**：应用不向任何第三方统计或云端服务器上传你的账单或密钥。

## 报告安全漏洞

如果你发现了潜在的安全漏洞（如凭证泄露、SSRF 绕过、本地提权等），**请勿直接公开提交 Issue**。

请通过以下方式私下联系维护者：
- 使用 GitHub 仓库的 **Security → Report a vulnerability**（Private Vulnerability Reporting）功能提交详情。

我们会在收到报告后尽快确认、评估并发布修复版本。

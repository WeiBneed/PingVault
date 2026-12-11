"""日志初始化与敏感凭证自动擦除模块。"""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.core.config import Settings, get_settings

# 预编译敏感信息匹配正则：覆盖 API Key（排除无秘密后缀的 sk-admin- / sk-ant-admin 纯类型前缀提示词）、
# 钉钉 SEC 加签密钥、飞书/钉钉 Webhook 令牌与 JSON 密码字段
_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"sk-(?!(?:ant-)?admin(?:-)?(?![A-Za-z0-9_-]))[A-Za-z0-9_-]{8,}"), "[REDACTED]"),
    (re.compile(r"SEC[A-Za-z0-9]{10,}"), "[REDACTED]"),
    (re.compile(r"hook/[A-Za-z0-9_-]{10,}"), "hook/[REDACTED]"),
    (re.compile(r'("password"\s*:\s*")[^"]+(")'), r"\1[REDACTED]\2"),
)


def scrub_sensitive_text(text: str) -> str:
    """将任意文本或异常栈中的敏感凭证片段替换为 [REDACTED]。"""
    if not text:
        return text
    cleaned = text
    for pattern, replacement in _SENSITIVE_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


class SensitiveDataFilter(logging.Filter):
    """日志过滤器：在日志落盘或打印前提前擦除消息与格式化参数中的密钥。"""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        record.msg = scrub_sensitive_text(message)
        record.args = ()
        if record.exc_text:
            record.exc_text = scrub_sensitive_text(record.exc_text)
        return True


class RedactingFormatter(logging.Formatter):
    """兜底脱敏格式化器：确保格式化生成的异常 traceback 同样经过正则脱敏。"""

    def format(self, record: logging.LogRecord) -> str:
        rendered = super().format(record)
        return scrub_sensitive_text(rendered)


def setup_logging(settings: Settings | None = None) -> None:
    """初始化控制台与轮转文件日志（单文件上限 5MB，保留最近 3 个备份）。"""
    cfg = settings or get_settings()
    logs_dir: Path = cfg.logs_dir
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "app.log"

    level = getattr(logging, cfg.pingvault_log_level.upper(), logging.INFO)
    fmt = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    formatter = RedactingFormatter(fmt=fmt, datefmt="%Y-%m-%d %H:%M:%S")
    sensitive_filter = SensitiveDataFilter()

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # 清理旧 Handler（避免热重载或多次测试启动时重复写入日志）
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()

    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(sensitive_filter)

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(sensitive_filter)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

"""标准业务错误码枚举、异常基类与 FastAPI 全局统一错误响应处理器。"""

from __future__ import annotations

import logging
import traceback
from enum import StrEnum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import scrub_sensitive_text

logger = logging.getLogger("pingvault.exceptions")


class ErrorCode(StrEnum):
    """工程规范第七节锁定的 13 个前后端契约标准错误码。"""

    SSRF_BLOCKED = "SSRF_BLOCKED"
    AI_NOT_CONFIGURED = "AI_NOT_CONFIGURED"
    CSV_FORMAT_INVALID = "CSV_FORMAT_INVALID"
    NOTIFICATION_SEND_FAILED = "NOTIFICATION_SEND_FAILED"
    BACKUP_INVALID = "BACKUP_INVALID"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    DUPLICATE_RUNNING = "DUPLICATE_RUNNING"
    DATA_NOT_EMPTY = "DATA_NOT_EMPTY"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    AI_UPSTREAM_ERROR = "AI_UPSTREAM_ERROR"
    PROBE_UPSTREAM_ERROR = "PROBE_UPSTREAM_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class AppException(Exception):
    """业务主动抛出的标准异常基类，自动对错误消息做敏感凭证脱敏。"""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str,
        status_code: int = 400,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = str(code)
        self.message = scrub_sensitive_text(message)
        self.status_code = status_code
        self.detail = detail


class SSRFBlockedError(AppException):
    def __init__(self, message: str, field: str = "target") -> None:
        super().__init__(
            code=ErrorCode.SSRF_BLOCKED,
            message=message,
            status_code=400,
            detail={"field": field},
        )


class ResourceNotFoundError(AppException):
    def __init__(self, message: str = "请求的资源不存在", detail: dict[str, Any] | None = None) -> None:
        super().__init__(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message=message,
            status_code=404,
            detail=detail,
        )


class DuplicateRunningError(AppException):
    def __init__(self, message: str = "任务正在执行中，请稍候", lock_key: str | None = None) -> None:
        super().__init__(
            code=ErrorCode.DUPLICATE_RUNNING,
            message=message,
            status_code=409,
            detail={"lock_key": lock_key} if lock_key else None,
        )


def _error_payload(
    code: str,
    message: str,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造统一的 4xx/5xx 错误响应外壳：{'error': {'code', 'message', 'detail'}}。"""
    return {
        "error": {
            "code": code,
            "message": scrub_sensitive_text(message),
            "detail": detail or {},
        }
    }


def _map_http_status_to_code(status_code: int) -> ErrorCode:
    if status_code == 404:
        return ErrorCode.RESOURCE_NOT_FOUND
    if status_code == 409:
        return ErrorCode.DUPLICATE_RUNNING
    if status_code == 413:
        return ErrorCode.FILE_TOO_LARGE
    if status_code == 422:
        return ErrorCode.VALIDATION_ERROR
    if status_code >= 500:
        return ErrorCode.INTERNAL_ERROR
    return ErrorCode.VALIDATION_ERROR


def register_exception_handlers(app: FastAPI) -> None:
    """向 FastAPI 实例挂载全量异常拦截器，覆盖 Pydantic 422、HTTPException 与未知 500 异常。"""

    @app.exception_handler(AppException)
    async def handle_app_exception(_request: Request, exc: AppException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.code, exc.message, exc.detail),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        first_field: str | None = None
        clean_items: list[dict[str, str]] = []
        for item in errors:
            loc_parts = [str(part) for part in item.get("loc", ()) if part != "body"]
            loc_str = ".".join(loc_parts) if loc_parts else "body"
            if first_field is None:
                first_field = loc_str
            clean_items.append(
                {
                    "field": loc_str,
                    "message": str(item.get("msg", "Invalid value")),
                }
            )
        summary_msg = (
            f"请求参数校验失败 ({first_field}: {clean_items[0]['message']})"
            if clean_items
            else "请求参数校验失败"
        )
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                ErrorCode.VALIDATION_ERROR,
                summary_msg,
                {"field": first_field, "errors": clean_items},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _map_http_status_to_code(exc.status_code)
        msg = exc.detail if isinstance(exc.detail, str) else "请求处理失败"
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(code, msg),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(_request: Request, exc: Exception) -> JSONResponse:
        # 后台日志记录脱敏堆栈，前端仅返回通用安全提示，严禁泄露本地路径或凭证
        tb = scrub_sensitive_text("".join(traceback.format_exception(exc)))
        logger.error("Unhandled internal error: %s\n%s", scrub_sensitive_text(str(exc)), tb)
        return JSONResponse(
            status_code=500,
            content=_error_payload(
                ErrorCode.INTERNAL_ERROR,
                "系统内部错误，请稍后重试",
            ),
        )

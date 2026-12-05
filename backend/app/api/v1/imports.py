"""CSV 账单上传与截图 AI 视觉提取路由（工程规范 §5.3 / §7.2）。"""

from __future__ import annotations

from fastapi import APIRouter, File, UploadFile

from app.api.deps import DBSessionDep, SettingsDep
from app.core.exceptions import AppException, ErrorCode
from app.schemas.inbox import (
    CsvImportResponse,
    PendingItemRead,
    ScreenshotImportResponse,
)
from app.services.csv_import import import_csv_bytes_to_inbox
from app.services.vision_import import import_screenshot_bytes_to_inbox

router = APIRouter(tags=["imports"])

MAX_CSV_BYTES = 20 * 1024 * 1024  # 20MB
MAX_SCREENSHOT_BYTES = 10 * 1024 * 1024  # 10MB


@router.post("/imports/csv", response_model=CsvImportResponse)
async def upload_csv_import(
    session: DBSessionDep,
    settings: SettingsDep,
    file: UploadFile = File(...),
) -> CsvImportResponse:
    """上传微信或支付宝原始账单 CSV（上限 20MB），自动解码挖掘并幂等写入待确认草稿箱。"""
    raw_bytes = await file.read(MAX_CSV_BYTES + 1)
    if len(raw_bytes) > MAX_CSV_BYTES:
        raise AppException(
            code=ErrorCode.FILE_TOO_LARGE,
            message="CSV 账单文件大小超过 20MB 上限",
            status_code=413,
        )

    res = await import_csv_bytes_to_inbox(session, raw_bytes, settings=settings)
    return CsvImportResponse(
        platform=res.platform,
        scanned_rows=res.scanned_rows,
        created_count=res.created_count,
        updated_count=res.updated_count,
        items=[PendingItemRead.model_validate(x) for x in res.items],
    )


@router.post("/imports/screenshot", response_model=ScreenshotImportResponse)
async def upload_screenshot_import(
    session: DBSessionDep,
    settings: SettingsDep,
    file: UploadFile = File(...),
) -> ScreenshotImportResponse:
    """上传订阅列表或收据截图（PNG/JPEG/WebP，上限 10MB），调用多模态视觉模型提取至草稿箱。"""
    raw_bytes = await file.read(MAX_SCREENSHOT_BYTES + 1)
    if len(raw_bytes) > MAX_SCREENSHOT_BYTES:
        raise AppException(
            code=ErrorCode.FILE_TOO_LARGE,
            message="截图文件大小超过 10MB 上限",
            status_code=413,
        )

    created_count, updated_count, items = await import_screenshot_bytes_to_inbox(
        session,
        raw_bytes,
        settings=settings,
    )
    return ScreenshotImportResponse(
        created_count=created_count,
        updated_count=updated_count,
        items=[PendingItemRead.model_validate(x) for x in items],
    )

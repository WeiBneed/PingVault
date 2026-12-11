"""系统健康探活、全局设置、自定义背景魔数上传、AI 连通测试、Demo 数据与全量脱敏备份恢复路由（工程规范 §5.1 / §5.5 / §9.5）。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, File, Query, Request, UploadFile
from fastapi.responses import Response

from app.api.deps import DBSessionDep, SettingsDep
from app.core.exceptions import AppException, ErrorCode
from app.schemas.system import (
    AiConnectivityTestRequest,
    AiConnectivityTestResponse,
    AppearanceSchema,
    BackupImportResponse,
    DemoResetRequest,
    DemoResetResponse,
    DemoSeedResponse,
    HealthResponse,
    SettingsRead,
    SettingsUpdate,
)
from app.services.backup_service import (
    MAX_BG_VIDEO_BYTES,
    export_sanitized_backup,
    import_backup_payload,
    reset_business_data,
    reset_custom_background,
    seed_demo_data,
    upload_custom_background,
)
from app.services.scheduler import scheduler_manager
from app.services.vision_import import (
    get_system_settings,
    test_ai_connectivity,
    update_system_settings,
)

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def get_health(settings: SettingsDep) -> HealthResponse:
    """容器存活探针与后台 APScheduler 运行状态查询。"""
    return HealthResponse(
        status="ok",
        scheduler_running=scheduler_manager.is_running,
        timezone=settings.pingvault_timezone,
        version=settings.version,
    )


@router.get("/settings", response_model=SettingsRead)
async def read_settings(
    session: DBSessionDep,
    settings: SettingsDep,
) -> SettingsRead:
    """获取系统全局配置（AI 掩码与已配置标记、全局告警策略、深海背景外观配置）。"""
    return await get_system_settings(session, settings=settings)


@router.put("/settings", response_model=SettingsRead)
async def put_settings(
    payload: SettingsUpdate,
    session: DBSessionDep,
    settings: SettingsDep,
) -> SettingsRead:
    """更新系统全局配置（ai_api_key 留空或传原掩码保留既有密文）。"""
    return await update_system_settings(session, payload, settings=settings)


@router.post("/settings/ai/test", response_model=AiConnectivityTestResponse)
async def post_ai_connectivity_test(
    session: DBSessionDep,
    settings: SettingsDep,
    payload: AiConnectivityTestRequest = Body(default_factory=AiConnectivityTestRequest),
) -> AiConnectivityTestResponse:
    """测试 AI 视觉模型接口连通性与响应延迟。"""
    return await test_ai_connectivity(session, payload, settings=settings)


@router.post("/settings/background", response_model=AppearanceSchema)
async def post_upload_background(
    session: DBSessionDep,
    settings: SettingsDep,
    file: UploadFile = File(...),
) -> AppearanceSchema:
    """上传自定义深海背景（强制校验 Magic Bytes：图片 `<=10MB`、视频 `<=30MB`，自动清理上一份旧文件）。"""
    # 分块流式读取至 30MB + 1B 硬上限，防止超大恶意流耗尽容器内存
    chunks: list[bytes] = []
    total_read = 0
    hard_cap = MAX_BG_VIDEO_BYTES + 1
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > hard_cap:
            raise AppException(
                code=ErrorCode.FILE_TOO_LARGE,
                message="上传背景文件体积超过最大允许上限 (30MB)",
                status_code=413,
                detail={"max_bytes": MAX_BG_VIDEO_BYTES},
            )
        chunks.append(chunk)

    raw_bytes = b"".join(chunks)
    return await upload_custom_background(session, raw_bytes, settings=settings)


@router.delete("/settings/background", response_model=AppearanceSchema)
async def delete_custom_background(
    session: DBSessionDep,
    settings: SettingsDep,
) -> AppearanceSchema:
    """恢复为内置默认暗夜动态海浪背景并删除已上传的自定义背景文件。"""
    return await reset_custom_background(session, settings=settings)


@router.post("/demo/seed", response_model=DemoSeedResponse)
async def post_demo_seed(
    session: DBSessionDep,
    settings: SettingsDep,
    force: bool = Query(default=False),
) -> DemoSeedResponse:
    """一键注入开箱即用演示数据；非空库未传 force=true 时返回 409 DATA_NOT_EMPTY。"""
    return await seed_demo_data(session, force=force, settings=settings)


@router.delete("/demo/reset", response_model=DemoResetResponse)
async def delete_demo_reset(
    session: DBSessionDep,
    payload: DemoResetRequest = Body(...),
) -> DemoResetResponse:
    """校验 confirm_text == 'RESET' 后清空全部业务记录（保留外观/AI/通知基础配置）。"""
    _ = payload
    return await reset_business_data(session)


@router.get("/backup/export")
async def get_backup_export(
    session: DBSessionDep,
    settings: SettingsDep,
) -> Response:
    """全量 JSON 脱敏备份导出（带下载附件头，严禁包含任何明文 API Key / Webhook / 密码）。"""
    backup_dict = await export_sanitized_backup(session)
    date_tag = datetime.now(settings.tz).strftime("%Y%m%d")
    filename = f"pingvault_backup_{date_tag}.json"
    body_bytes = json.dumps(backup_dict, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        content=body_bytes,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/backup/import", response_model=BackupImportResponse)
async def post_backup_import(
    request: Request,
    session: DBSessionDep,
    settings: SettingsDep,
) -> BackupImportResponse:
    """全量备份导入恢复（兼容 `application/json` 直传与 `multipart/form-data` 文件上传，支持异机密钥自动安全降级）。"""
    content_type = (request.headers.get("content-type") or "").lower()
    raw_payload: Any

    if "multipart/form-data" in content_type:
        form = await request.form()
        uploaded = form.get("file")
        if uploaded is None or not hasattr(uploaded, "read"):
            raise AppException(
                code=ErrorCode.BACKUP_INVALID,
                message="未找到上传的备份 JSON 文件 (`file` 字段)",
                status_code=400,
            )
        raw_bytes = await uploaded.read()  # type: ignore[misc]
        try:
            raw_payload = json.loads(raw_bytes.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise AppException(
                code=ErrorCode.BACKUP_INVALID,
                message="备份文件不是合法的 UTF-8 JSON 格式",
                status_code=400,
            ) from exc
    else:
        try:
            raw_payload = await request.json()
        except ValueError as exc:
            raise AppException(
                code=ErrorCode.BACKUP_INVALID,
                message="请求体不是合法的 JSON 格式",
                status_code=400,
            ) from exc

    return await import_backup_payload(session, raw_payload, settings=settings)

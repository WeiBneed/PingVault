"""Tauri v2 桌面端隐藏边车进程入口（`pingvault-engine`，工程规范 §14.1 / §14.3）。

职责与跨平台冻结约束：
1. 接收 Tauri 主进程传入的 `--host`、`--port`（动态空闲端口）与 `--data-dir`（操作系统标准用户数据目录）；
2. 在导入/实例化应用前将 `PINGVAULT_DATA_DIR` 写入环境变量并清空配置缓存，确保 SQLite、`.master_key` 与上传文件 100% 落在系统用户目录而非只读安装目录；
3. 在无外部 `alembic` CLI 的 PyInstaller 单文件冻结环境下，使用 SQLAlchemy 元数据幂等初始化全部 7 张核心表与复合索引，并同步烙印 `alembic_version`（`0001_initial_schema`）保持与 CLI 迁移双向兼容；
4. 显式设置 `log_config=None`、`use_colors=False`、`workers=1` 启动 `uvicorn.Server`，彻底消除 Windows 无控制台（`sys.stdout is None`）下 `uvicorn` 默认 `isatty()` 崩溃及多实例调度问题。
"""

from __future__ import annotations

import argparse
import asyncio
import multiprocessing
import os
import sys
from pathlib import Path

import uvicorn
from sqlalchemy import text

# 必须在导入业务模型前确保显式注册全量 ORM 表，防止 PyInstaller 裁剪或 Base.metadata 漏表
import app.models as _orm_models  # noqa: F401
from app.core.config import get_settings
from app.core.database import Base, build_async_engine, db_manager
from app.core.security import security_manager
from app.main import create_app

INITIAL_ALEMBIC_REVISION = "0001_initial_schema"


def parse_sidecar_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析 Tauri 主进程传递的命令行启动参数。"""
    parser = argparse.ArgumentParser(
        prog="pingvault-engine",
        description="PingVault Desktop Local-First Sidecar Engine",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback address to bind (strictly 127.0.0.1 for desktop security)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8000")),
        help="Dynamic free TCP port assigned by Tauri host",
    )
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("PINGVAULT_DATA_DIR", ""),
        help="OS-standard user application data directory",
    )
    return parser.parse_args(argv)


def _patch_windowless_stdio() -> None:
    """在 Windows PyInstaller 无黑框模式（`--noconsole`）下，为 `None` 的标准流挂载安全空设备，防止第三方库打印时报 AttributeError。"""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


async def bootstrap_sidecar_schema(data_dir: Path | None = None) -> None:
    """幂等初始化 SQLite WAL 全部 7 张业务表、复合索引与 `alembic_version` 版本标记。"""
    if data_dir is not None:
        resolved = data_dir.expanduser().resolve()
        resolved.mkdir(parents=True, exist_ok=True)
        os.environ["PINGVAULT_DATA_DIR"] = str(resolved)
        get_settings.cache_clear()
        security_manager.reset_cache()
        db_manager.reset_cache()

    cfg = get_settings()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.uploads_dir.mkdir(parents=True, exist_ok=True)
    cfg.logs_dir.mkdir(parents=True, exist_ok=True)

    engine = build_async_engine(cfg, use_null_pool=True)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS alembic_version ("
                    "version_num VARCHAR(32) NOT NULL PRIMARY KEY"
                    ")"
                )
            )
            existing_rev = (
                await conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
            ).scalar_one_or_none()
            if existing_rev is None:
                await conn.execute(
                    text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
                    {"rev": INITIAL_ALEMBIC_REVISION},
                )
    finally:
        await engine.dispose()


def run_sidecar(argv: list[str] | None = None) -> None:
    """边车进程主入口：完成环境变量绑定、幂等建表并以单 Worker 启动异步服务。"""
    _patch_windowless_stdio()
    args = parse_sidecar_args(argv)

    if not (1 <= args.port <= 65535):
        raise ValueError(f"Invalid TCP port: {args.port}")

    target_data_dir = Path(args.data_dir) if args.data_dir.strip() else None
    asyncio.run(bootstrap_sidecar_schema(target_data_dir))

    app = create_app()
    config = uvicorn.Config(
        app=app,
        host=args.host,
        port=args.port,
        workers=1,
        log_config=None,
        use_colors=False,
        access_log=False,
    )
    server = uvicorn.Server(config)
    server.run()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    run_sidecar()

"""M5.1 桌面边车入口（`sidecar_main.py`）、跨三端 Target Triple 打包命令与 Tauri CORS 预检测试。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from app.core.config import REPO_ROOT
from app.core.database import build_async_engine
from app.main import create_app
from sidecar_main import (
    INITIAL_ALEMBIC_REVISION,
    bootstrap_sidecar_schema,
    parse_sidecar_args,
)


def _load_build_sidecar_module():
    script_path = REPO_ROOT / "scripts" / "build_sidecar.py"
    spec = importlib.util.spec_from_file_location("build_sidecar", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sidecar_cli_args_and_cross_platform_target_triples(tmp_path: Path) -> None:
    """验证边车命令行解析与 Windows / macOS / Linux 三端 PyInstaller 命令组装。"""
    args = parse_sidecar_args(
        ["--host", "127.0.0.1", "--port", "54321", "--data-dir", str(tmp_path / "appdata")]
    )
    assert args.host == "127.0.0.1"
    assert args.port == 54321
    assert Path(args.data_dir) == tmp_path / "appdata"

    builder = _load_build_sidecar_module()

    # Windows x64 后缀必须带 .exe
    cmd_win, bin_win = builder.build_pyinstaller_command(
        python_executable="python",
        target_triple="x86_64-pc-windows-msvc",
        dist_dir=tmp_path / "bin",
        work_dir=tmp_path / "work",
    )
    assert bin_win.name == "pingvault-engine-x86_64-pc-windows-msvc.exe"
    assert "--noconsole" in cmd_win
    assert "tzdata" in cmd_win

    # macOS Apple Silicon 与 Linux 无 .exe 后缀
    _, bin_mac = builder.build_pyinstaller_command(
        python_executable="python3",
        target_triple="aarch64-apple-darwin",
        dist_dir=tmp_path / "bin",
        work_dir=tmp_path / "work",
    )
    assert bin_mac.name == "pingvault-engine-aarch64-apple-darwin"

    _, bin_linux = builder.build_pyinstaller_command(
        python_executable="python3",
        target_triple="x86_64-unknown-linux-gnu",
        dist_dir=tmp_path / "bin",
        work_dir=tmp_path / "work",
    )
    assert bin_linux.name == "pingvault-engine-x86_64-unknown-linux-gnu"


async def test_bootstrap_sidecar_schema_is_idempotent_and_stamps_alembic_version(
    tmp_path: Path,
) -> None:
    """验证冻结边车在无外部 alembic CLI 时，能将 7 张核心表与 alembic_version 幂等落盘至指定用户目录。"""
    desktop_data = tmp_path / "os_user_appdata" / "PingVault" / "data"

    # 连续执行两次验证升级覆盖安装时的完全幂等性
    await bootstrap_sidecar_schema(desktop_data)
    await bootstrap_sidecar_schema(desktop_data)

    assert (desktop_data / "pingvault.db").is_file()
    assert (desktop_data / "uploads").is_dir()
    assert (desktop_data / "logs").is_dir()

    engine = build_async_engine(use_null_pool=True)
    try:
        async with engine.connect() as conn:
            tables = {
                row[0]
                for row in (
                    await conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type='table'")
                    )
                ).all()
            }
            expected_tables = {
                "subscriptions",
                "pending_items",
                "probes",
                "probe_history",
                "notification_channels",
                "alert_logs",
                "app_settings",
                "alembic_version",
            }
            assert expected_tables.issubset(tables)

            rev = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one()
            assert rev == INITIAL_ALEMBIC_REVISION
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "desktop_origin",
    [
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
        "http://127.0.0.1:1420",
    ],
)
async def test_tauri_webview_cors_preflight_and_exposed_headers(desktop_origin: str) -> None:
    """验证 Windows (`http://tauri.localhost`) 与 macOS/Linux (`tauri://localhost`) WebView 跨域请求正常放行且暴露备份下载文件名头。"""
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        preflight = await client.options(
            "/api/v1/health",
            headers={
                "Origin": desktop_origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == desktop_origin

        actual = await client.get("/api/v1/health", headers={"Origin": desktop_origin})
        assert actual.status_code == 200
        assert actual.headers.get("access-control-allow-origin") == desktop_origin
        assert "Content-Disposition" in actual.headers.get("access-control-expose-headers", "")


def test_tauri_v2_manifest_capabilities_and_multiplatform_icons_integrity() -> None:
    """核验 `src-tauri/` 桌面配置、权限声明与三端图标文件头魔数（PNG / ICO / ICNS）100% 合规。"""
    import json

    tauri_dir = REPO_ROOT / "src-tauri"
    conf_path = tauri_dir / "tauri.conf.json"
    cap_path = tauri_dir / "capabilities" / "default.json"
    main_rs = tauri_dir / "src" / "main.rs"

    assert conf_path.is_file()
    assert cap_path.is_file()
    assert main_rs.is_file()

    conf = json.loads(conf_path.read_text(encoding="utf-8"))
    assert conf["identifier"] == "com.pingvault.app"
    assert "binaries/pingvault-engine" in conf["bundle"]["externalBin"]

    for rel_icon in conf["bundle"]["icon"]:
        icon_file = tauri_dir / rel_icon
        assert icon_file.is_file(), f"Missing declared Tauri icon: {rel_icon}"
        head = icon_file.read_bytes()[:8]
        if rel_icon.endswith(".png"):
            assert head == b"\x89PNG\r\n\x1a\n"
        elif rel_icon.endswith(".ico"):
            assert head[:4] == b"\x00\x00\x01\x00"
        elif rel_icon.endswith(".icns"):
            assert head[:4] == b"icns"

    rs_source = main_rs.read_text(encoding="utf-8")
    assert "__PINGVAULT_API_BASE__" in rs_source
    assert "WindowEvent::CloseRequested" in rs_source
    assert "RunEvent::Exit" in rs_source
    assert "tauri_plugin_notification::init()" in rs_source
    assert "/api/v1/notifications/desktop/drain" in rs_source

    cap_data = json.loads(cap_path.read_text(encoding="utf-8"))
    assert "notification:default" in cap_data["permissions"]


def test_github_actions_desktop_release_and_ci_workflows_exist() -> None:
    """核验 `.github/workflows/` 下三端矩阵打包与主干 CI 工作流配置关键锚点完整。"""
    ci_yml = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    rel_yml = REPO_ROOT / ".github" / "workflows" / "release-desktop.yml"
    assert ci_yml.is_file()
    assert rel_yml.is_file()

    rel_text = rel_yml.read_text(encoding="utf-8")
    for target in (
        "x86_64-pc-windows-msvc",
        "aarch64-apple-darwin",
        "x86_64-apple-darwin",
        "x86_64-unknown-linux-gnu",
    ):
        assert target in rel_text
    assert "scripts/build_sidecar.py" in rel_text
    assert "tauri-apps/tauri-action" in rel_text

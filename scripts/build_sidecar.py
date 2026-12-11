"""跨三端（Windows / macOS / Linux）PyInstaller 边车引擎自动构建脚本（工程规范 §14.3）。

用法：
    python scripts/build_sidecar.py [--target-triple <RUST_TRIPLE>]

功能：
1. 自动探测当前宿主机操作系统与 CPU 架构（或优先读取 `--target-triple` / `TAURI_ENV_TARGET_TRIPLE` 交叉编译标识），
   生成符合 Tauri v2 `externalBin` 强制命名规范的文件名：`pingvault-engine-<target_triple>[.exe]`；
2. 显式收集 `aiosqlite`、`sqlalchemy`、`cryptography`、`tzdata`（保障跨平台 `Asia/Shanghai` IANA 时区库完整）等动态模块；
3. Windows/macOS 下附带 `--noconsole` 消除命令行黑框闪烁，最终产物输出至 `src-tauri/binaries/`。
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
OUTPUT_BIN_DIR = REPO_ROOT / "src-tauri" / "binaries"


def detect_rust_target_triple(explicit_triple: str = "") -> str:
    """识别当前构建环境的标准 Rust Target Triple（支持 GitHub Actions 传入交叉目标，如 macOS Intel/ARM）。"""
    if explicit_triple.strip():
        return explicit_triple.strip()

    env_triple = os.environ.get("TAURI_ENV_TARGET_TRIPLE", "").strip()
    if env_triple:
        return env_triple

    # 优先询问本机 rustc（若已安装 Rust 工具链，100% 与 Cargo 一致）
    rustc_bin = shutil.which("rustc")
    if rustc_bin:
        try:
            out = subprocess.check_output([rustc_bin, "-vV"], text=True, timeout=5)
            for line in out.splitlines():
                if line.startswith("host:"):
                    return line.split(":", 1)[1].strip()
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"[build_sidecar] rustc probe skipped ({exc}), falling back to platform detection")

    sys_name = platform.system().lower()
    machine = platform.machine().lower()

    is_arm64 = machine in {"arm64", "aarch64"}
    if sys_name == "windows":
        return "aarch64-pc-windows-msvc" if is_arm64 else "x86_64-pc-windows-msvc"
    if sys_name == "darwin":
        return "aarch64-apple-darwin" if is_arm64 else "x86_64-apple-darwin"
    if sys_name == "linux":
        return "aarch64-unknown-linux-gnu" if is_arm64 else "x86_64-unknown-linux-gnu"

    raise RuntimeError(f"Unsupported platform for sidecar build: {sys_name} / {machine}")


def build_pyinstaller_command(
    *,
    python_executable: str,
    target_triple: str,
    dist_dir: Path,
    work_dir: Path,
) -> tuple[list[str], Path]:
    """组装 PyInstaller 命令行参数并返回 `(cmd, final_binary_path)`。"""
    is_windows = "windows" in target_triple.lower()
    binary_stem = f"pingvault-engine-{target_triple}"
    expected_path = dist_dir / (f"{binary_stem}.exe" if is_windows else binary_stem)

    hidden_imports = [
        "aiosqlite",
        "sqlalchemy.dialects.sqlite.aiosqlite",
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan.on",
        "apscheduler.triggers.cron",
        "apscheduler.triggers.interval",
        "apscheduler.triggers.date",
        "apscheduler.executors.asyncio",
        "apscheduler.jobstores.memory",
        "email.mime.text",
        "tzdata",
    ]

    cmd: list[str] = [
        python_executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--noconsole",
        "--name",
        binary_stem,
        "--paths",
        str(BACKEND_DIR),
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(work_dir),
        "--collect-data",
        "tzdata",
    ]

    # macOS Universal / 单架构定向编译参数支持
    if target_triple == "x86_64-apple-darwin" and platform.system().lower() == "darwin":
        cmd.extend(["--target-architecture", "x86_64"])
    elif target_triple == "aarch64-apple-darwin" and platform.system().lower() == "darwin":
        cmd.extend(["--target-architecture", "arm64"])

    for mod in hidden_imports:
        cmd.extend(["--hidden-import", mod])

    cmd.append(str(BACKEND_DIR / "sidecar_main.py"))
    return cmd, expected_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build PingVault PyInstaller Sidecar for Tauri v2")
    parser.add_argument("--target-triple", default="", help="Explicit Rust target triple override")
    args = parser.parse_args(argv)

    triple = detect_rust_target_triple(args.target_triple)
    OUTPUT_BIN_DIR.mkdir(parents=True, exist_ok=True)
    work_dir = REPO_ROOT / "backend" / "build" / f"pyinstaller-{triple}"
    work_dir.mkdir(parents=True, exist_ok=True)

    cmd, expected_bin = build_pyinstaller_command(
        python_executable=sys.executable,
        target_triple=triple,
        dist_dir=OUTPUT_BIN_DIR,
        work_dir=work_dir,
    )

    print(f"[build_sidecar] Target triple : {triple}")
    print(f"[build_sidecar] Output binary : {expected_bin}")
    subprocess.run(cmd, check=True, cwd=str(BACKEND_DIR))

    if not expected_bin.is_file():
        raise FileNotFoundError(f"Expected sidecar binary was not generated: {expected_bin}")

    if os.name != "nt":
        expected_bin.chmod(0o755)

    size_mb = expected_bin.stat().st_size / (1024 * 1024)
    print(f"[build_sidecar] Success! Sidecar size: {size_mb:.1f} MB -> {expected_bin}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

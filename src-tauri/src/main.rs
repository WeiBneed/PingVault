// Windows Release 模式下隐藏控制台黑框
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

//! PingVault Tauri v2 原生桌面外壳主入口（工程规范 §14.1 / §14.2）：
//! 1. 单实例锁（Single Instance）：重复双击图标自动唤醒并聚焦已有主窗口，防止争抢 SQLite 锁；
//! 2. 动态空闲端口与标准用户目录隔离：绑定 `127.0.0.1:0` 分配空闲端口，解析系统 `app_data_dir()/data`
//!    拉起隐藏的 `pingvault-engine` Python 边车子进程；
//! 3. 健康探活与零配置基址注入：后台轮询 `/api/v1/health` 就绪后，通过 `initialization_script`
//!    向 WebView 注入 `window.__PINGVAULT_API_BASE__` 并平滑呈现主窗口；
//! 4. 原生操作系统级桌面弹窗守护线程：常驻后台消费 `POST /api/v1/notifications/desktop/drain`，
//!    即使主窗口已关闭隐藏在系统托盘，也能第一时间通过 Windows Toast / macOS 通知中心 / Linux D-Bus 弹出止损告警；
//! 5. 系统托盘常驻与防孤儿进程：点击窗口右上角 `×` 隐藏至托盘保持后台 `APScheduler` 巡检在线；
//!    点击托盘「彻底退出」或进程结束时可靠终止 `pingvault-engine` 子进程。

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::Deserialize;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{
    AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_notification::NotificationExt;
use tauri_plugin_shell::process::CommandChild;
use tauri_plugin_shell::ShellExt;

/// 全局托管边车子进程句柄与退出标志，确保关闭窗口隐藏与彻底退出语义分离。
struct SidecarState {
    child: Mutex<Option<CommandChild>>,
    quitting: Mutex<bool>,
}

impl SidecarState {
    fn kill_sidecar(&self) {
        if let Ok(mut guard) = self.child.lock() {
            if let Some(child) = guard.take() {
                let _ = child.kill();
            }
        }
    }

    fn mark_quitting(&self) {
        if let Ok(mut q) = self.quitting.lock() {
            *q = true;
        }
    }

    fn is_quitting(&self) -> bool {
        self.quitting.lock().map(|q| *q).unwrap_or(false)
    }
}

/// 对应 Python 边车 `POST /api/v1/notifications/desktop/drain` 返回的单条原生通知载荷。
#[derive(Debug, Deserialize)]
struct DesktopPopupItem {
    title: String,
    body: String,
    #[serde(default = "default_sound_enabled")]
    sound: bool,
}

fn default_sound_enabled() -> bool {
    true
}

#[derive(Debug, Deserialize)]
struct DesktopPopupDrainPayload {
    #[serde(default)]
    items: Vec<DesktopPopupItem>,
}

/// 向操作系统申请一个当前 guaranteed 空闲的本地回环 TCP 端口（彻底规避 8000 端口冲突）。
fn allocate_free_loopback_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .and_then(|listener| listener.local_addr())
        .map(|addr| addr.port())
        .unwrap_or(18480)
}

/// 对本地回环边车发起一次轻量 HTTP 请求并返回 `(status_line_contains_200, json_body)`。
fn send_loopback_http(port: u16, method: &str, path: &str) -> Option<(bool, String)> {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_millis(350)).ok()?;
    let _ = stream.set_read_timeout(Some(Duration::from_millis(800)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));

    let req_bytes = format!(
        "{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
    );
    stream.write_all(req_bytes.as_bytes()).ok()?;

    let mut raw = String::new();
    stream.read_to_string(&mut raw).ok()?;

    let (headers, body) = raw
        .split_once("\r\n\r\n")
        .or_else(|| raw.split_once("\n\n"))?;
    let first_line = headers.lines().next().unwrap_or("");
    let is_ok = first_line.contains(" 200 ");
    let is_chunked = headers
        .lines()
        .any(|l| l.to_ascii_lowercase().contains("transfer-encoding: chunked"));

    let clean_body = if is_chunked {
        decode_http_chunked_body(body)
    } else {
        body.trim().to_string()
    };

    Some((is_ok, clean_body))
}

/// 兼容极简 HTTP/1.1 `Transfer-Encoding: chunked` 解包，确保任意长度 JSON 均能被 `serde_json` 精确解析。
fn decode_http_chunked_body(raw_body: &str) -> String {
    let mut cursor = raw_body;
    let mut out = String::new();
    while let Some((size_hex, rest)) = cursor.split_once("\r\n") {
        let trimmed = size_hex.split(';').next().unwrap_or("").trim();
        let Ok(chunk_len) = usize::from_str_radix(trimmed, 16) else {
            break;
        };
        if chunk_len == 0 || rest.len() < chunk_len {
            break;
        }
        out.push_str(&rest[..chunk_len]);
        let after_chunk = &rest[chunk_len..];
        cursor = after_chunk.strip_prefix("\r\n").unwrap_or(after_chunk);
    }
    if out.is_empty() {
        raw_body.trim().to_string()
    } else {
        out
    }
}

/// 使用原生轻量 TCP 探针轮询边车 `GET /api/v1/health`，等待 FastAPI 与 SQLite WAL 就绪。
fn wait_for_sidecar_ready(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if let Some((true, _)) = send_loopback_http(port, "GET", "/api/v1/health") {
            return true;
        }
        std::thread::sleep(Duration::from_millis(180));
    }
    false
}

/// 调用各操作系统原生通知中心（Windows Toast / macOS Notification Center / Linux D-Bus）弹出桌面卡片。
fn dispatch_os_native_notification(app: &AppHandle, item: &DesktopPopupItem) {
    let mut builder = app
        .notification()
        .builder()
        .title(&item.title)
        .body(&item.body);

    if item.sound {
        #[cfg(target_os = "windows")]
        {
            builder = builder.sound("Default");
        }
        #[cfg(target_os = "macos")]
        {
            builder = builder.sound("default");
        }
        #[cfg(target_os = "linux")]
        {
            builder = builder.sound("message-new-instant");
        }
    }

    let _ = builder.show();
}

/// 启动常驻后台原生桌面通知拉取线程：无论窗口打开还是隐藏在系统托盘均实时投递。
fn spawn_desktop_notification_worker(app_handle: AppHandle, port: u16) {
    std::thread::spawn(move || {
        loop {
            let quitting = app_handle
                .try_state::<SidecarState>()
                .map(|s| s.is_quitting())
                .unwrap_or(false);
            if quitting {
                break;
            }

            if let Some((true, json_text)) =
                send_loopback_http(port, "POST", "/api/v1/notifications/desktop/drain?limit=10")
            {
                if let Ok(payload) = serde_json::from_str::<DesktopPopupDrainPayload>(&json_text) {
                    for item in &payload.items {
                        dispatch_os_native_notification(&app_handle, item);
                    }
                }
            }

            std::thread::sleep(Duration::from_millis(1500));
        }
    });
}

/// 唤醒并置顶主窗口（供托盘双击、菜单点击及单实例二次激活共用）。
fn show_and_focus_main_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

fn setup_system_tray(app: &AppHandle) -> tauri::Result<()> {
    let show_item = MenuItem::with_id(app, "show_main", "打开 PingVault 主界面", true, None::<&str>)?;
    let sep = PredefinedMenuItem::separator(app)?;
    let quit_item = MenuItem::with_id(app, "quit_app", "彻底退出（停止后台巡检）", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show_item, &sep, &quit_item])?;

    let mut tray_builder = TrayIconBuilder::with_id("pingvault-tray")
        .tooltip("PingVault · 本地数字订阅与 AI 配额金库")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app_handle, event| match event.id.as_ref() {
            "show_main" => {
                show_and_focus_main_window(app_handle);
            }
            "quit_app" => {
                if let Some(state) = app_handle.try_state::<SidecarState>() {
                    state.mark_quitting();
                    state.kill_sidecar();
                }
                app_handle.exit(0);
            }
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_and_focus_main_window(tray.app_handle());
            }
        });

    if let Some(default_icon) = app.default_window_icon().cloned() {
        tray_builder = tray_builder.icon(default_icon);
    }

    let _ = tray_builder.build(app)?;
    Ok(())
}

fn main() {
    let port = allocate_free_loopback_port();
    let api_base = format!("http://127.0.0.1:{port}");

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_and_focus_main_window(app);
        }))
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_notification::init())
        .manage(SidecarState {
            child: Mutex::new(None),
            quitting: Mutex::new(false),
        })
        .setup(move |app| {
            let app_handle = app.handle().clone();

            // 1. 解析操作系统标准应用数据目录（升级重装安装包绝不丢失用户数据库与主密钥）
            let base_app_data = app
                .path()
                .app_data_dir()
                .unwrap_or_else(|_| std::env::temp_dir().join("PingVault"));
            let user_data_dir = base_app_data.join("data");
            let _ = std::fs::create_dir_all(&user_data_dir);

            // 2. 在非 Debug 自带外部后端模式下，静默拉起冻结的 pingvault-engine 边车
            let skip_sidecar = std::env::var("PINGVAULT_SKIP_SIDECAR")
                .map(|v| v == "1" || v.eq_ignore_ascii_case("true"))
                .unwrap_or(false);

            if !skip_sidecar {
                let sidecar_cmd = app
                    .shell()
                    .sidecar("pingvault-engine")
                    .map_err(|e| format!("Failed to locate pingvault-engine sidecar: {e}"))?
                    .args([
                        "--host",
                        "127.0.0.1",
                        "--port",
                        &port.to_string(),
                        "--data-dir",
                        &user_data_dir.to_string_lossy(),
                    ]);

                let (_rx, child) = sidecar_cmd
                    .spawn()
                    .map_err(|e| format!("Failed to spawn pingvault-engine sidecar: {e}"))?;

                if let Some(state) = app.try_state::<SidecarState>() {
                    if let Ok(mut guard) = state.child.lock() {
                        *guard = Some(child);
                    }
                }
            }

            // 3. 注册右下角 / 菜单栏系统托盘
            setup_system_tray(&app_handle)?;

            // 4. 创建主窗口（先隐藏，通过 initialization_script 在任意前端代码执行前注入动态端口基址）
            let init_js = format!(
                "window.__PINGVAULT_API_BASE__ = {:?};",
                api_base
            );

            let main_win = WebviewWindowBuilder::new(
                app,
                "main",
                WebviewUrl::App("index.html".into()),
            )
            .title("PingVault — 本地订阅止损 · AI 配额 · 资产监控金库")
            .inner_size(1280.0, 840.0)
            .min_inner_size(980.0, 660.0)
            .center()
            .visible(false)
            .initialization_script(&init_js)
            .build()?;

            // 5. 后台线程等待 Python Sidecar 健康检查就绪后再显示窗口，并拉起原生系统弹窗常驻投递器
            let win_for_ready = main_win.clone();
            let app_for_notify = app_handle.clone();
            std::thread::spawn(move || {
                if !skip_sidecar {
                    let _ = wait_for_sidecar_ready(port, Duration::from_secs(20));
                }
                let _ = win_for_ready.show();
                let _ = win_for_ready.set_focus();
                spawn_desktop_notification_worker(app_for_notify, port);
            });

            Ok(())
        })
        .on_window_event(|window, event| {
            // 点击窗口右上角关闭按钮时最小化隐藏至系统托盘，保持后台定时探针巡检与原生桌面弹窗持续工作
            if let WindowEvent::CloseRequested { api, .. } = event {
                let quitting = window
                    .app_handle()
                    .try_state::<SidecarState>()
                    .map(|s| s.is_quitting())
                    .unwrap_or(false);
                if !quitting {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building PingVault Tauri application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit) {
            if let Some(state) = app_handle.try_state::<SidecarState>() {
                state.mark_quitting();
                state.kill_sidecar();
            }
        }
    });
}

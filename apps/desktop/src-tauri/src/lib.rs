use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager, RunEvent, State};

mod updater;

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BackendConnection {
    pub api_base_url: String,
    pub session_token: String,
}

#[derive(Debug, Deserialize)]
struct ReadyEvent {
    event: String,
    port: u16,
}

#[cfg(windows)]
mod win_job {
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;
    use std::ptr;

    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    pub struct JobHandle(HANDLE);

    unsafe impl Send for JobHandle {}

    impl Drop for JobHandle {
        fn drop(&mut self) {
            if !self.0.is_null() {
                unsafe {
                    CloseHandle(self.0);
                }
            }
        }
    }

    pub fn attach_kill_on_close(child: &Child) -> Result<JobHandle, String> {
        unsafe {
            let job = CreateJobObjectW(ptr::null(), ptr::null());
            if job.is_null() {
                return Err("Failed to create Windows Job Object for sidecar".to_string());
            }
            let handle = JobHandle(job);

            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

            let ok = SetInformationJobObject(
                handle.0,
                JobObjectExtendedLimitInformation,
                (&info as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
                std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );
            if ok == 0 {
                return Err("Failed to configure JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE".to_string());
            }

            let assigned = AssignProcessToJobObject(handle.0, child.as_raw_handle() as HANDLE);
            if assigned == 0 {
                return Err("Failed to assign sidecar process to Windows Job Object".to_string());
            }

            Ok(handle)
        }
    }
}

struct SidecarProcess {
    child: Child,
    #[cfg(windows)]
    _job: Option<win_job::JobHandle>,
}

struct SidecarState {
    connection: Result<BackendConnection, String>,
    process: Mutex<Option<SidecarProcess>>,
}

pub fn generate_desktop_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes)
        .map_err(|err| format!("Failed to generate CSPRNG desktop token: {err}"))?;

    let mut hex = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        use std::fmt::Write as _;
        let _ = write!(&mut hex, "{byte:02x}");
    }
    Ok(hex)
}

pub fn parse_ready_event(line: &str) -> Result<u16, String> {
    let trimmed = line.trim();
    let parsed: ReadyEvent = serde_json::from_str(trimmed)
        .map_err(|err| format!("Invalid sidecar ready JSON: {err}"))?;
    if parsed.event != "ready" {
        return Err(format!("Unexpected sidecar event: {}", parsed.event));
    }
    if parsed.port < 1024 {
        return Err(format!("Invalid sidecar port: {}", parsed.port));
    }
    Ok(parsed.port)
}

pub fn resolve_sidecar_executable(resource_dir: Option<&Path>) -> Result<PathBuf, String> {
    if let Some(override_bin) = std::env::var_os("JOBN_SIDECAR_BIN") {
        if !override_bin.is_empty() {
            return Ok(PathBuf::from(override_bin));
        }
    }

    let base = resource_dir.ok_or_else(|| {
        "Unable to resolve Tauri resource directory for jobn-api sidecar".to_string()
    })?;
    let exe_name = if cfg!(windows) {
        "jobn-api.exe"
    } else {
        "jobn-api"
    };
    Ok(base.join("jobn-api").join(exe_name))
}

fn verify_health(port: u16, timeout: Duration) -> Result<(), String> {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let deadline = Instant::now() + timeout;

    while Instant::now() < deadline {
        if let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_secs(2)) {
            let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
            let _ = stream.set_write_timeout(Some(Duration::from_secs(2)));
            let req = b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n";
            if stream.write_all(req).is_ok() {
                let mut resp = String::new();
                if stream.read_to_string(&mut resp).is_ok()
                    && resp.starts_with("HTTP/1.1 200")
                    && resp.contains("\"status\":\"ok\"")
                {
                    return Ok(());
                }
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    }

    Err(format!("Sidecar healthcheck timed out on 127.0.0.1:{port}"))
}

fn spawn_sidecar(app: &AppHandle) -> (Result<BackendConnection, String>, Option<SidecarProcess>) {
    let token = match generate_desktop_token() {
        Ok(tok) => tok,
        Err(err) => return (Err(err), None),
    };

    // Packaged Desktop stores SQLCipher under Tauri's app_local_data_dir().
    // With bundle identifier `com.jobn.desktop` this is:
    //   Windows: %LOCALAPPDATA%\com.jobn.desktop
    //   Linux:   $XDG_DATA_HOME/com.jobn.desktop (or ~/.local/share/com.jobn.desktop)
    // The sidecar receives this exact path via JOBN_DATA_DIR. Do not relocate it:
    // existing encrypted workspaces already live here. The frozen Python fallback
    // `%LOCALAPPDATA%\JOBN` applies only when JOBN_DATA_DIR is unset.
    let data_dir = match app.path().app_local_data_dir() {
        Ok(dir) => dir,
        Err(err) => {
            return (
                Err(format!("Failed to resolve app_local_data_dir: {err}")),
                None,
            )
        }
    };

    if let Err(err) = std::fs::create_dir_all(&data_dir) {
        return (
            Err(format!("Failed to create JOBN data directory: {err}")),
            None,
        );
    }

    let resource_dir = app.path().resource_dir().ok();
    let sidecar_exe = match resolve_sidecar_executable(resource_dir.as_deref()) {
        Ok(path) => path,
        Err(err) => return (Err(err), None),
    };

    if !sidecar_exe.exists() {
        return (
            Err(format!(
                "Sidecar executable not found at {}",
                sidecar_exe.display()
            )),
            None,
        );
    }

    let updater_status = updater::updater_readiness(app);
    let mut command = Command::new(&sidecar_exe);
    command
        .env("JOBN_MODE", "desktop")
        .env("JOBN_DESKTOP_TOKEN", &token)
        .env("JOBN_DATA_DIR", &data_dir)
        .env("JOBN_APP_VERSION", env!("CARGO_PKG_VERSION"))
        .env(
            "JOBN_UPDATER_CONFIGURED",
            if updater_status.configured {
                "true"
            } else {
                "false"
            },
        )
        .env(
            "JOBN_UPDATER_PUBKEY",
            if updater_status.pubkey_configured {
                "configured"
            } else {
                ""
            },
        )
        .env(
            "JOBN_UPDATER_ENDPOINTS",
            if updater_status.endpoints_configured {
                "configured"
            } else {
                ""
            },
        )
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = match command.spawn() {
        Ok(c) => c,
        Err(err) => {
            return (
                Err(format!(
                    "Failed to spawn sidecar at {}: {err}",
                    sidecar_exe.display()
                )),
                None,
            );
        }
    };

    #[cfg(windows)]
    let job = match win_job::attach_kill_on_close(&child) {
        Ok(handle) => Some(handle),
        Err(err) => {
            let _ = child.kill();
            let _ = child.wait();
            return (Err(err), None);
        }
    };

    let stdout = match child.stdout.take() {
        Some(out) => out,
        None => {
            let _ = child.kill();
            let _ = child.wait();
            return (Err("Sidecar stdout pipe unavailable".to_string()), None);
        }
    };

    let mut reader = BufReader::new(stdout);
    let mut ready_line = String::new();
    let port = match reader.read_line(&mut ready_line) {
        Ok(0) => {
            let _ = child.kill();
            let _ = child.wait();
            return (
                Err("Sidecar exited before emitting ready event".to_string()),
                None,
            );
        }
        Ok(_) => match parse_ready_event(&ready_line) {
            Ok(p) => p,
            Err(err) => {
                let _ = child.kill();
                let _ = child.wait();
                return (Err(err), None);
            }
        },
        Err(err) => {
            let _ = child.kill();
            let _ = child.wait();
            return (
                Err(format!("Failed reading sidecar ready event: {err}")),
                None,
            );
        }
    };

    if let Err(err) = verify_health(port, Duration::from_secs(10)) {
        let _ = child.kill();
        let _ = child.wait();
        return (Err(err), None);
    }

    let connection = BackendConnection {
        api_base_url: format!("http://127.0.0.1:{port}"),
        session_token: token,
    };

    let process = SidecarProcess {
        child,
        #[cfg(windows)]
        _job: job,
    };

    (Ok(connection), Some(process))
}

fn shutdown_sidecar(app: &AppHandle) {
    if let Some(state) = app.try_state::<SidecarState>() {
        if let Ok(mut guard) = state.process.lock() {
            if let Some(mut proc_handle) = guard.take() {
                drop(proc_handle.child.stdin.take());
                let deadline = Instant::now() + Duration::from_secs(5);
                loop {
                    match proc_handle.child.try_wait() {
                        Ok(Some(_)) => break,
                        Ok(None) if Instant::now() < deadline => {
                            std::thread::sleep(Duration::from_millis(50));
                        }
                        _ => {
                            let _ = proc_handle.child.kill();
                            let _ = proc_handle.child.wait();
                            break;
                        }
                    }
                }
            }
        }
    }
}

#[tauri::command]
fn get_backend_connection(state: State<'_, SidecarState>) -> Result<BackendConnection, String> {
    state.connection.clone()
}

#[tauri::command]
fn get_updater_readiness(app: AppHandle) -> updater::UpdaterReadiness {
    updater::updater_readiness(&app)
}

#[tauri::command]
fn validate_update_manifest(manifest: String) -> Result<serde_json::Value, String> {
    updater::validate_latest_json(&manifest)
}

#[tauri::command]
async fn check_for_updates(app: AppHandle) -> Result<updater::UpdateCheckResult, String> {
    updater::check_for_updates(app).await
}

#[tauri::command]
async fn install_update(
    app: AppHandle,
    confirmed: bool,
) -> Result<updater::UpdateCheckResult, String> {
    updater::install_update(app, confirmed).await
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .setup(|app| {
            let handle = app.handle();
            let (connection, process) = spawn_sidecar(handle);
            if let Err(ref err) = connection {
                eprintln!("JOBN desktop sidecar startup error: {err}");
            }
            app.manage(SidecarState {
                connection,
                process: Mutex::new(process),
            });
            if let Err(err) = updater::maybe_init_plugin(handle) {
                eprintln!("JOBN desktop updater initialization skipped: {err}");
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_backend_connection,
            get_updater_readiness,
            validate_update_manifest,
            check_for_updates,
            install_update
        ])
        .build(tauri::generate_context!())
        .expect("error while building JOBN desktop application");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            shutdown_sidecar(app_handle);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_generate_desktop_token_is_64_hex_chars_and_unique() {
        let token_a = generate_desktop_token().expect("token A generated");
        let token_b = generate_desktop_token().expect("token B generated");

        assert_eq!(token_a.len(), 64);
        assert_eq!(token_b.len(), 64);
        assert!(token_a
            .chars()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()));
        assert_ne!(token_a, token_b);
    }

    #[test]
    fn test_parse_ready_event_valid_and_invalid() {
        assert_eq!(
            parse_ready_event(r#"{"event":"ready","port":54321}"#).unwrap(),
            54321
        );
        assert!(parse_ready_event(r#"{"event":"other","port":54321}"#).is_err());
        assert!(parse_ready_event(r#"{"event":"ready","port":80}"#).is_err());
        assert!(parse_ready_event("not-json").is_err());
    }

    #[test]
    fn test_backend_connection_serializes_camel_case() {
        let conn = BackendConnection {
            api_base_url: "http://127.0.0.1:45678".to_string(),
            session_token: "a".repeat(64),
        };
        let value = serde_json::to_value(&conn).expect("serialize BackendConnection");
        assert_eq!(value["apiBaseUrl"], "http://127.0.0.1:45678");
        assert_eq!(value["sessionToken"], "a".repeat(64));
        assert!(value.get("api_base_url").is_none());
        assert!(value.get("session_token").is_none());
    }

    #[test]
    fn test_resolve_sidecar_executable_respects_resource_dir() {
        let resource_dir = PathBuf::from("/opt/jobn/resources");
        let resolved = resolve_sidecar_executable(Some(&resource_dir)).unwrap();
        let expected_name = if cfg!(windows) {
            "jobn-api.exe"
        } else {
            "jobn-api"
        };
        assert_eq!(resolved, resource_dir.join("jobn-api").join(expected_name));
        assert!(resolve_sidecar_executable(None).is_err());
    }

    #[test]
    fn test_packaged_desktop_data_dir_uses_bundle_identifier() {
        let conf = include_str!("../tauri.conf.json");
        assert!(
            conf.contains("\"identifier\": \"com.jobn.desktop\""),
            "Tauri identifier must stay com.jobn.desktop so app_local_data_dir remains stable"
        );
        let source = include_str!("lib.rs");
        assert!(source.contains("app.path().app_local_data_dir()"));
        assert!(source.contains(".env(\"JOBN_DATA_DIR\", &data_dir)"));
    }
}

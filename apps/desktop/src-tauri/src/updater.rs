use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::AppHandle;

const ALLOWED_OS: [&str; 3] = ["linux", "darwin", "windows"];
const ALLOWED_ARCH: [&str; 4] = ["x86_64", "aarch64", "i686", "armv7"];

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdaterReadiness {
    pub configured: bool,
    pub status: String,
    pub auto_install: bool,
    pub auto_restart: bool,
    pub user_in_control: bool,
    pub pubkey_configured: bool,
    pub endpoints_configured: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateCheckResult {
    pub configured: bool,
    pub available: bool,
    pub current_version: String,
    pub latest_version: Option<String>,
    pub notes: Option<String>,
    pub signature_verified: bool,
    pub auto_install: bool,
    pub auto_restart: bool,
    pub user_in_control: bool,
    pub message: String,
}

#[derive(Debug, Deserialize)]
struct LatestManifest {
    version: String,
    notes: Option<String>,
    #[serde(rename = "pub_date")]
    pub_date: Option<String>,
    platforms: serde_json::Map<String, Value>,
}

pub fn is_semver(value: &str) -> bool {
    let trimmed = value.strip_prefix('v').unwrap_or(value);
    let mut parts = trimmed.splitn(2, ['-', '+']);
    let core = parts.next().unwrap_or("");
    let nums: Vec<&str> = core.split('.').collect();
    if nums.len() != 3 {
        return false;
    }
    nums.iter().all(|part| {
        !part.is_empty()
            && part.chars().all(|ch| ch.is_ascii_digit())
            && (part == &"0" || !part.starts_with('0'))
    })
}

pub fn is_platform_key(value: &str) -> bool {
    let mut pieces = value.split('-');
    let os = pieces.next().unwrap_or("");
    let arch = pieces.next().unwrap_or("");
    if !ALLOWED_OS.contains(&os) || !ALLOWED_ARCH.contains(&arch) {
        return false;
    }
    pieces.all(|extra| {
        !extra.is_empty()
            && extra
                .chars()
                .all(|ch| ch.is_ascii_alphanumeric() || matches!(ch, '.' | '_' | '-'))
    })
}

fn is_https_url(value: &str) -> bool {
    value.starts_with("https://") && value.len() > "https://".len() && !value.contains(' ')
}

fn is_rfc3339(value: &str) -> bool {
    // YYYY-MM-DDTHH:MM:SSZ or with offset. Strict enough for updater manifests.
    let bytes = value.as_bytes();
    if bytes.len() < 20 {
        return false;
    }
    bytes[4] == b'-'
        && bytes[7] == b'-'
        && bytes[10] == b'T'
        && bytes[13] == b':'
        && bytes[16] == b':'
        && (value.ends_with('Z') || value.contains('+') || value.rfind('-').unwrap_or(0) > 10)
}

pub fn validate_latest_json(raw: &str) -> Result<Value, String> {
    let parsed: Value =
        serde_json::from_str(raw).map_err(|err| format!("latest.json is not valid JSON: {err}"))?;
    let manifest: LatestManifest = serde_json::from_value(parsed.clone())
        .map_err(|err| format!("latest.json schema is invalid: {err}"))?;
    if !is_semver(&manifest.version) {
        return Err("latest.json version must be SemVer".to_string());
    }
    if let Some(notes) = &manifest.notes {
        if notes.len() > 16_384 {
            return Err("latest.json notes exceed the configured limit".to_string());
        }
    }
    if let Some(pub_date) = &manifest.pub_date {
        if !is_rfc3339(pub_date) {
            return Err("latest.json pub_date must be RFC 3339".to_string());
        }
    }
    if manifest.platforms.is_empty() {
        return Err("latest.json platforms must be a non-empty object".to_string());
    }
    for (target, entry) in &manifest.platforms {
        if !is_platform_key(target) {
            return Err(format!("unsupported platform key: {target}"));
        }
        let object = entry
            .as_object()
            .ok_or_else(|| format!("platforms.{target} must be an object"))?;
        let url = object
            .get("url")
            .and_then(Value::as_str)
            .ok_or_else(|| format!("platforms.{target}.url is required"))?;
        if !is_https_url(url) {
            return Err(format!("platforms.{target}.url must be HTTPS"));
        }
        let signature = object
            .get("signature")
            .and_then(Value::as_str)
            .ok_or_else(|| format!("platforms.{target}.signature is required"))?;
        if signature.trim().is_empty() {
            return Err(format!("platforms.{target}.signature is empty"));
        }
        if signature.starts_with("https://")
            || signature.starts_with("http://")
            || signature.starts_with('/')
            || signature.starts_with('.')
        {
            return Err(format!(
                "platforms.{target}.signature must be inline signature contents"
            ));
        }
    }
    if let Some(object) = parsed.as_object() {
        for key in object.keys() {
            if !matches!(key.as_str(), "version" | "notes" | "pub_date" | "platforms") {
                return Err(format!("latest.json contains unsupported key: {key}"));
            }
        }
    }
    Ok(parsed)
}

fn plugin_config(app: &AppHandle) -> Option<Value> {
    app.config().plugins.0.get("updater").cloned()
}

pub fn updater_readiness(app: &AppHandle) -> UpdaterReadiness {
    let config = plugin_config(app);
    let pubkey = config
        .as_ref()
        .and_then(|value| value.get("pubkey"))
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_string();
    let endpoints = config
        .as_ref()
        .and_then(|value| value.get("endpoints"))
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let endpoints_configured = endpoints.iter().any(|item| {
        item.as_str()
            .map(|url| url.starts_with("https://"))
            .unwrap_or(false)
    });
    let pubkey_configured = !pubkey.is_empty();
    let configured = pubkey_configured && endpoints_configured;
    UpdaterReadiness {
        configured,
        status: if configured {
            "configured".to_string()
        } else {
            "not_configured".to_string()
        },
        auto_install: false,
        auto_restart: false,
        user_in_control: true,
        pubkey_configured,
        endpoints_configured,
    }
}

pub fn maybe_init_plugin(app: &AppHandle) -> Result<bool, String> {
    let readiness = updater_readiness(app);
    if !readiness.configured {
        return Ok(false);
    }
    app.plugin(tauri_plugin_updater::Builder::new().build())
        .map_err(|err| format!("Failed to initialize Tauri updater plugin: {err}"))?;
    Ok(true)
}

pub async fn check_for_updates(app: AppHandle) -> Result<UpdateCheckResult, String> {
    let current_version = app.package_info().version.to_string();
    let readiness = updater_readiness(&app);
    if !readiness.configured {
        return Ok(UpdateCheckResult {
            configured: false,
            available: false,
            current_version,
            latest_version: None,
            notes: None,
            signature_verified: false,
            auto_install: false,
            auto_restart: false,
            user_in_control: true,
            message: "Updater is not configured. JOBN will not check or install updates."
                .to_string(),
        });
    }

    use tauri_plugin_updater::UpdaterExt;
    let updater = app
        .updater()
        .map_err(|err| format!("Updater is unavailable: {err}"))?;
    match updater.check().await {
        Ok(Some(update)) => Ok(UpdateCheckResult {
            configured: true,
            available: true,
            current_version,
            latest_version: Some(update.version.clone()),
            notes: update.body.clone(),
            signature_verified: true,
            auto_install: false,
            auto_restart: false,
            user_in_control: true,
            message: "A signed update is available. JOBN will not install it until you confirm."
                .to_string(),
        }),
        Ok(None) => Ok(UpdateCheckResult {
            configured: true,
            available: false,
            current_version,
            latest_version: None,
            notes: None,
            signature_verified: true,
            auto_install: false,
            auto_restart: false,
            user_in_control: true,
            message: "No signed update is available.".to_string(),
        }),
        Err(err) => Err(format!(
            "Signed update check failed; JOBN refused to install anything: {err}"
        )),
    }
}

pub async fn install_update(app: AppHandle, confirmed: bool) -> Result<UpdateCheckResult, String> {
    if !confirmed {
        return Err(
            "explicit user confirmation is required before installing an update".to_string(),
        );
    }
    let current_version = app.package_info().version.to_string();
    let readiness = updater_readiness(&app);
    if !readiness.configured {
        return Err(
            "Updater is not configured; refusing to install an unverified update".to_string(),
        );
    }

    use tauri_plugin_updater::UpdaterExt;
    let updater = app
        .updater()
        .map_err(|err| format!("Updater is unavailable: {err}"))?;
    let update = updater
        .check()
        .await
        .map_err(|err| format!("Signed update check failed: {err}"))?
        .ok_or_else(|| "No signed update is available to install".to_string())?;

    update
        .download_and_install(|_, _| {}, || {})
        .await
        .map_err(|err| format!("Signed update installation failed: {err}"))?;

    Ok(UpdateCheckResult {
        configured: true,
        available: false,
        current_version,
        latest_version: Some(update.version.clone()),
        notes: update.body.clone(),
        signature_verified: true,
        auto_install: false,
        auto_restart: false,
        user_in_control: true,
        message: "The signed update was installed after explicit confirmation. Restart JOBN when you are ready."
            .to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_validate_latest_json_accepts_tauri_v2_schema() {
        let raw = r#"{
            "version": "0.1.1",
            "notes": "Safe update",
            "pub_date": "2026-12-25T00:00:00Z",
            "platforms": {
                "windows-x86_64": {
                    "url": "https://example.test/JOBN_0.1.1_x64-setup.exe",
                    "signature": "dW50cnVzdGVkIGNvbW1lbnQ6IHNpZ25hdHVyZQ=="
                }
            }
        }"#;
        let parsed = validate_latest_json(raw).expect("valid manifest");
        assert_eq!(parsed["version"], "0.1.1");
    }

    #[test]
    fn test_validate_latest_json_rejects_http_and_path_signatures() {
        let http = r#"{
            "version": "0.1.1",
            "platforms": {
                "windows-x86_64": {
                    "url": "http://example.test/setup.exe",
                    "signature": "abc"
                }
            }
        }"#;
        assert!(validate_latest_json(http).is_err());

        let path_sig = r#"{
            "version": "0.1.1",
            "platforms": {
                "windows-x86_64": {
                    "url": "https://example.test/setup.exe",
                    "signature": "https://example.test/setup.exe.sig"
                }
            }
        }"#;
        assert!(validate_latest_json(path_sig).is_err());
        assert!(!is_semver("not-a-version"));
        assert!(is_platform_key("windows-x86_64"));
        assert!(!is_platform_key("windows"));
    }
}

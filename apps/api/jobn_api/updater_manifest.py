"""Tauri v2 updater `latest.json` schema validation and SHA-256 helpers.

These helpers never fetch the network. Release tooling and tests use them to
validate manifests before publication.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SEMVER_RE = re.compile(
    r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
PLATFORM_RE = re.compile(
    r"^(linux|darwin|windows)-(x86_64|aarch64|i686|armv7)(?:-[A-Za-z0-9._-]+)?$"
)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class UpdaterManifestError(ValueError):
    """Raised when a Tauri updater manifest fails schema validation."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _require_https_url(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise UpdaterManifestError(f"{field} must be a non-empty HTTPS URL")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise UpdaterManifestError(f"{field} must be an HTTPS URL")
    return value


def validate_latest_json(payload: Any) -> dict[str, Any]:
    """Validate a Tauri v2 static updater manifest.

    Required keys: version, platforms.[target].url, platforms.[target].signature.
    Optional keys: notes, pub_date.
    """
    if isinstance(payload, (bytes, bytearray)):
        try:
            payload = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise UpdaterManifestError("latest.json is not valid UTF-8 JSON") from exc
    elif isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise UpdaterManifestError("latest.json is not valid JSON") from exc

    if not isinstance(payload, dict):
        raise UpdaterManifestError("latest.json must be a JSON object")

    version = payload.get("version")
    if not isinstance(version, str) or not SEMVER_RE.match(version):
        raise UpdaterManifestError("version must be a SemVer string")

    notes = payload.get("notes")
    if notes is not None and not isinstance(notes, str):
        raise UpdaterManifestError("notes must be a string when present")

    pub_date = payload.get("pub_date")
    if pub_date is not None and (
        not isinstance(pub_date, str) or not RFC3339_RE.match(pub_date)
    ):
        raise UpdaterManifestError("pub_date must be RFC 3339 when present")

    platforms = payload.get("platforms")
    if not isinstance(platforms, dict) or not platforms:
        raise UpdaterManifestError("platforms must be a non-empty object")

    normalized_platforms: dict[str, dict[str, str]] = {}
    for target, entry in platforms.items():
        if not isinstance(target, str) or not PLATFORM_RE.match(target):
            raise UpdaterManifestError(f"unsupported platform key: {target!r}")
        if not isinstance(entry, dict):
            raise UpdaterManifestError(f"platforms.{target} must be an object")
        url = _require_https_url(entry.get("url"), f"platforms.{target}.url")
        signature = entry.get("signature")
        if not isinstance(signature, str) or not signature.strip():
            raise UpdaterManifestError(
                f"platforms.{target}.signature must be the contents of the .sig file"
            )
        if signature.strip().startswith(("http://", "https://", "/", ".")):
            raise UpdaterManifestError(
                f"platforms.{target}.signature must be inline signature contents, not a path"
            )
        normalized_platforms[target] = {"url": url, "signature": signature}

    extra_keys = set(payload) - {"version", "notes", "pub_date", "platforms"}
    if extra_keys:
        raise UpdaterManifestError(
            "latest.json contains unsupported keys: " + ", ".join(sorted(extra_keys))
        )

    result: dict[str, Any] = {"version": version, "platforms": normalized_platforms}
    if notes is not None:
        result["notes"] = notes
    if pub_date is not None:
        result["pub_date"] = pub_date
    return result


def build_latest_json(
    *,
    version: str,
    platforms: dict[str, dict[str, str]],
    notes: str | None = None,
    pub_date: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"version": version, "platforms": platforms}
    if notes is not None:
        payload["notes"] = notes
    if pub_date is not None:
        payload["pub_date"] = pub_date
    return validate_latest_json(payload)


def write_sha256sums(paths: list[Path], destination: Path, *, root: Path | None = None) -> str:
    lines: list[str] = []
    base = root.resolve() if root is not None else None
    for path in paths:
        digest = sha256_file(path)
        if not SHA256_RE.match(digest):
            raise UpdaterManifestError("SHA-256 digest is invalid")
        relative = path.resolve()
        label = relative.name
        if base is not None:
            try:
                label = relative.relative_to(base).as_posix()
            except ValueError:
                label = relative.name
        lines.append(f"{digest}  {label}")
    text = "\n".join(lines) + ("\n" if lines else "")
    destination.write_text(text, encoding="utf-8")
    return text

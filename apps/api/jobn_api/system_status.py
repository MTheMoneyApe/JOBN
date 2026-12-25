"""Honest update, signing, and schema readiness reporting.

JOBN never claims Authenticode signing or updater readiness unless the
corresponding evidence is actually present. Local and PR builds stay unsigned.
"""

from __future__ import annotations

import os
import sys
from typing import Any

from .preupgrade_backup import (
    current_schema_revision,
    head_schema_revision,
    list_preupgrade_snapshots,
    schema_migration_required,
)
from .storage import EncryptedStorage, StorageLockedError
from .version import APP_VERSION

UNSIGNED_LABEL = "Unsigned local/CI build"
SIGNED_LABEL = "Authenticode-signed Windows release"


def _env_flag(name: str) -> bool:
    value = os.environ.get(name, "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _windows_authenticode_verified() -> bool:
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return False

    wintrust = ctypes.WinDLL("wintrust", use_last_error=True)

    class WINTRUST_FILE_INFO(ctypes.Structure):
        _fields_ = [
            ("cbStruct", wintypes.DWORD),
            ("pcwszFilePath", wintypes.LPCWSTR),
            ("hFile", wintypes.HANDLE),
            ("pgKnownSubject", ctypes.c_void_p),
        ]

    class WINTRUST_DATA(ctypes.Structure):
        _fields_ = [
            ("cbStruct", wintypes.DWORD),
            ("pPolicyCallbackData", ctypes.c_void_p),
            ("pSIPClientData", ctypes.c_void_p),
            ("dwUIChoice", wintypes.DWORD),
            ("fdwRevocationChecks", wintypes.DWORD),
            ("dwUnionChoice", wintypes.DWORD),
            ("pFile", ctypes.POINTER(WINTRUST_FILE_INFO)),
            ("dwStateAction", wintypes.DWORD),
            ("hWVTStateData", wintypes.HANDLE),
            ("pwszURLReference", wintypes.LPCWSTR),
            ("dwProvFlags", wintypes.DWORD),
            ("dwUIContext", wintypes.DWORD),
            ("pSignatureSettings", ctypes.c_void_p),
        ]

    WTD_UI_NONE = 2
    WTD_REVOKE_NONE = 0
    WTD_CHOICE_FILE = 1
    WTD_STATEACTION_VERIFY = 1
    WTD_STATEACTION_CLOSE = 2
    # GUID {00AAC56B-CD44-11d0-8CC2-00C04FC295EE} as little-endian bytes.
    action = ctypes.c_byte * 16
    guid = action(
        0x6B,
        0xC5,
        0xAA,
        0x00,
        0x44,
        0xCD,
        0xD0,
        0x11,
        0x8C,
        0xC2,
        0x00,
        0xC0,
        0x4F,
        0xC2,
        0x95,
        0xEE,
    )

    file_info = WINTRUST_FILE_INFO()
    file_info.cbStruct = ctypes.sizeof(WINTRUST_FILE_INFO)
    file_info.pcwszFilePath = sys.executable
    file_info.hFile = None
    file_info.pgKnownSubject = None

    data = WINTRUST_DATA()
    data.cbStruct = ctypes.sizeof(WINTRUST_DATA)
    data.dwUIChoice = WTD_UI_NONE
    data.fdwRevocationChecks = WTD_REVOKE_NONE
    data.dwUnionChoice = WTD_CHOICE_FILE
    data.pFile = ctypes.pointer(file_info)
    data.dwStateAction = WTD_STATEACTION_VERIFY

    status = -1
    try:
        status = wintrust.WinVerifyTrust(None, ctypes.byref(guid), ctypes.byref(data))
    except Exception:  # noqa: BLE001
        return False
    finally:
        data.dwStateAction = WTD_STATEACTION_CLOSE
        try:
            wintrust.WinVerifyTrust(None, ctypes.byref(guid), ctypes.byref(data))
        except Exception:  # noqa: BLE001
            status = -1
    return status == 0


def signing_status() -> dict[str, Any]:
    verified = _windows_authenticode_verified()
    if verified:
        return {
            "authenticode_status": "signed",
            "label": SIGNED_LABEL,
            "verified": True,
            "channel": "windows_release",
        }
    return {
        "authenticode_status": "unsigned",
        "label": UNSIGNED_LABEL,
        "verified": False,
        "channel": "unsigned_local_or_ci",
    }


def updater_status() -> dict[str, Any]:
    pubkey = os.environ.get("JOBN_UPDATER_PUBKEY", "").strip()
    endpoints = os.environ.get("JOBN_UPDATER_ENDPOINTS", "").strip()
    configured = bool(pubkey) and bool(endpoints) and _env_flag("JOBN_UPDATER_CONFIGURED")
    return {
        "configured": configured,
        "status": "configured" if configured else "not_configured",
        "manifest_verification": "required" if configured else "not_configured",
        "auto_install": False,
        "auto_restart": False,
        "user_in_control": True,
        "endpoints_configured": bool(endpoints),
        "pubkey_configured": bool(pubkey),
    }


def update_readiness(storage: EncryptedStorage) -> dict[str, Any]:
    locked = not storage.unlocked
    current = None
    migration_required = None
    snapshots: list[dict[str, Any]] = []
    if not locked:
        try:
            current = current_schema_revision(storage)
            migration_required = schema_migration_required(storage)
            snapshots = list_preupgrade_snapshots(storage)
        except StorageLockedError:
            locked = True
    return {
        "app_version": APP_VERSION,
        "storage_locked": locked,
        "schema": {
            "current_revision": current,
            "head_revision": head_schema_revision(),
            "migration_required": migration_required,
        },
        "signing": signing_status(),
        "updater": updater_status(),
        "recent_preupgrade_snapshots": snapshots,
        "preupgrade_backup_required_before_migration": True,
        "silent_restart": False,
        "unverified_auto_install": False,
    }

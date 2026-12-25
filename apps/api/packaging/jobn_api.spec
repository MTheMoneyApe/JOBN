# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
API_DIR = SPEC_DIR.parent

sqlcipher_datas, sqlcipher_binaries, sqlcipher_hiddenimports = collect_all("sqlcipher3")
jobn_hiddenimports = collect_submodules("jobn_api")

hiddenimports = sorted(
    set(
        sqlcipher_hiddenimports
        + jobn_hiddenimports
        + [
            "uvicorn.logging",
            "uvicorn.loops.auto",
            "uvicorn.protocols.http.auto",
            "uvicorn.protocols.websockets.auto",
            "uvicorn.lifespan.on",
            "email_validator",
            "encodings",
            "sqlalchemy.dialects.sqlite",
            "alembic",
            "multipart",
            "python_multipart",
            "jwt",
            "cryptography",
            "docx",
            "pypdf",
            "numpy",
            "httpx",
            "lxml",
            "psutil",
            "pydantic",
            "pydantic_settings",
        ]
    )
)

datas = [
    (str(API_DIR / "alembic.ini"), "apps/api"),
    (str(API_DIR / "migrations"), "apps/api/migrations"),
] + sqlcipher_datas

a = Analysis(
    [str(API_DIR / "jobn_api" / "sidecar.py")],
    pathex=[str(API_DIR)],
    binaries=sqlcipher_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        ".local",
        ".env",
        "tests",
        "pytest",
        "ruff",
    ],
    noarchive=False,
    optimize=0,
)

# Defensive filter: never bundle local state, env files, or test files
a.datas = [
    entry
    for entry in a.datas
    if not any(
        part in entry[0].replace("\\", "/").split("/")
        for part in (".local", ".env", "tests")
    )
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="jobn-api",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="jobn-api",
)

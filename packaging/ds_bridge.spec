# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the portable single-file DeepSeek Bridge build."""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve().parent
BACKEND = ROOT / "backend"

datas = [
    (str(ROOT / "frontend" / "dist"), "frontend/dist"),
    (str(BACKEND / "app" / "bridge" / "selectors.yaml"), "app/bridge"),
]
binaries = []
hiddenimports = [
    "app.main",
    "app.bridge.browser",
    "app.bridge.login_helper",
    "app.bridge.manual_session",
    "app.telegram_bot.bot",
    "aiosqlite",
    "sqlalchemy.dialects.sqlite.aiosqlite",
    "greenlet",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
]

for package in ("playwright", "aiogram", "openai"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

hiddenimports += collect_submodules("app")

for dist_name in (
    "fastapi",
    "starlette",
    "uvicorn",
    "pydantic",
    "pydantic-settings",
    "SQLAlchemy",
    "aiosqlite",
    "playwright",
    "aiogram",
    "openai",
    "httpx",
    "httpcore",
    "anyio",
    "cryptography",
    "bcrypt",
    "PyJWT",
    "PyYAML",
    "redis",
    "greenlet",
):
    try:
        datas += copy_metadata(dist_name)
    except Exception:
        pass

a = Analysis(
    [str(ROOT / "packaging" / "portable_entry.py")],
    pathex=[str(BACKEND)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "_pytest", "ruff", "mypy"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ds-bridge",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "setup_tool" / "app.ico") if sys.platform == "win32" else None,
)

"""Chromium browser discovery and launch helpers.

Portable builds bundle the Playwright driver but not the ~700 MB Chromium
binary. Prefer Playwright's managed browser; if it is not installed, fall back
to a system Chrome / Edge / Chromium executable.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any


def find_system_browser() -> str | None:
    """Return a path to an installed Chromium-based browser, or None."""
    candidates: list[str] = []
    if os.name == "nt":
        bases = [
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("PROGRAMFILES"),
            os.environ.get("LOCALAPPDATA"),
        ]
        for base in bases:
            if not base:
                continue
            candidates.extend(
                [
                    os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                    os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"),
                    os.path.join(base, "Chromium", "Application", "chrome.exe"),
                ]
            )
    elif sys.platform == "darwin":
        candidates.extend(
            [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
                "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            ]
        )
    else:
        for name in (
            "google-chrome",
            "google-chrome-stable",
            "chromium",
            "chromium-browser",
            "microsoft-edge",
            "microsoft-edge-stable",
            "brave-browser",
        ):
            found = shutil.which(name)
            if found:
                candidates.append(found)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


async def launch_chromium(playwright: Any, *, headless: bool) -> Any:
    """Launch Playwright Chromium, falling back to a system Chromium browser."""
    try:
        return await playwright.chromium.launch(headless=headless)
    except Exception as exc:  # noqa: BLE001 - Playwright raises generic Error
        executable = find_system_browser()
        if not executable:
            raise RuntimeError(
                "Chromium is not installed for Playwright and no system Chrome/Edge/Chromium was found. "
                "Run `ds-bridge install-browser` (or `python -m playwright install chromium`) to download it."
            ) from exc
        try:
            return await playwright.chromium.launch(headless=headless, executable_path=executable)
        except Exception as fallback_exc:  # noqa: BLE001
            raise RuntimeError(
                f"Could not launch Playwright Chromium ({exc}) or the system browser at {executable} "
                f"({fallback_exc}). Run `ds-bridge install-browser` to install Playwright Chromium."
            ) from fallback_exc

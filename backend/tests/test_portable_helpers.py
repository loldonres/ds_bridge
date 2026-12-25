from types import SimpleNamespace

import pytest

import app.main as main_module
from app.bridge import browser


def test_frontend_dist_path_frozen(monkeypatch, tmp_path) -> None:
    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    monkeypatch.setattr(main_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(main_module.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert main_module.frontend_dist_path() == dist


@pytest.mark.asyncio
async def test_launch_chromium_falls_back_to_system_browser(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    class Chromium:
        async def launch(self, **kwargs):
            calls.append(kwargs)
            if "executable_path" not in kwargs:
                raise RuntimeError("missing managed browser")
            return "browser"

    fake = SimpleNamespace(chromium=Chromium())
    monkeypatch.setattr(browser, "find_system_browser", lambda: "/opt/google/chrome")
    assert await browser.launch_chromium(fake, headless=True) == "browser"
    assert calls[0] == {"headless": True}
    assert calls[1] == {"headless": True, "executable_path": "/opt/google/chrome"}

    monkeypatch.setattr(browser, "find_system_browser", lambda: None)
    with pytest.raises(RuntimeError, match="install-browser"):
        await browser.launch_chromium(fake, headless=True)

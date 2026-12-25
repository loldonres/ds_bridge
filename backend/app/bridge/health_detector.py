from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.bridge.selector_loader import split_selector_list

STATUS_TO_ERROR_CODE = {
    "login_required": "login_required",
    "challenge_detected": "challenge_detected",
    "rate_limited": "rate_limited",
}


@dataclass
class HealthResult:
    status: str  # ok | login_required | challenge_detected | rate_limited | unavailable
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


async def _is_any_visible(page: Any, selectors: list[str], timeout_ms: int) -> bool:
    for selector in selectors:
        try:
            locator = page.locator(selector).first
            if await locator.is_visible(timeout=timeout_ms):
                return True
        except Exception:
            continue
    return False


async def detect_health(page: Any, selectors: dict[str, Any], *, probe_timeout_ms: int = 400) -> HealthResult:
    """Check the page for login / challenge / rate limit indicators."""
    if page is None:
        return HealthResult("unavailable", "page_not_started")
    alerts = selectors.get("auth_and_alerts", {}) if isinstance(selectors, dict) else {}
    checks = (
        ("login_required", "login_indicators"),
        ("challenge_detected", "challenge_indicators"),
        ("rate_limited", "limit_indicators"),
    )
    for status, key in checks:
        raw = alerts.get(key)
        indicators = raw if isinstance(raw, list) else split_selector_list(raw)
        if not indicators:
            continue
        if await _is_any_visible(page, indicators, probe_timeout_ms):
            return HealthResult(status, status)
    return HealthResult("ok", None)

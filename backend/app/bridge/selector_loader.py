from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import yaml

from app.config import get_settings

DEFAULT_SELECTORS_PATH = Path(__file__).resolve().parent / "selectors.yaml"
REQUIRED_TOP_LEVEL = (
    "base_url",
    "completion_url_patterns",
    "input",
    "controls",
    "messages",
    "auth_and_alerts",
    "timings",
)
DEFAULT_BASE_URL = "https://chat.deepseek.com"


class SelectorValidationError(ValueError):
    """Raised when selectors.yaml has invalid structure."""


def split_selector_list(value: str | list[str] | None) -> list[str]:
    """Split a comma-separated CSS selector string, respecting quotes and brackets."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    result: list[str] = []
    current: list[str] = []
    depth_square = 0
    depth_round = 0
    quote: str | None = None
    for ch in str(value):
        if quote:
            current.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            current.append(ch)
        elif ch == "[":
            depth_square += 1
            current.append(ch)
        elif ch == "]":
            depth_square = max(0, depth_square - 1)
            current.append(ch)
        elif ch == "(":
            depth_round += 1
            current.append(ch)
        elif ch == ")":
            depth_round = max(0, depth_round - 1)
            current.append(ch)
        elif ch == "," and depth_square == 0 and depth_round == 0:
            item = "".join(current).strip()
            if item:
                result.append(item)
            current = []
        else:
            current.append(ch)
    tail = "".join(current).strip()
    if tail:
        result.append(tail)
    return result


def validate_selectors(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise SelectorValidationError("selectors.yaml must be a YAML mapping")
    missing = [key for key in REQUIRED_TOP_LEVEL if key not in data]
    if missing:
        raise SelectorValidationError(f"Missing required sections: {', '.join(missing)}")

    patterns = data.get("completion_url_patterns")
    if not isinstance(patterns, list) or not patterns or not all(isinstance(p, str) and p for p in patterns):
        raise SelectorValidationError("completion_url_patterns must be a non-empty list of strings")

    for section in ("input", "controls", "messages"):
        if not isinstance(data.get(section), dict):
            raise SelectorValidationError(f"Section '{section}' must be a mapping")

    for key in ("textarea", "send_button"):
        if not isinstance(data["input"].get(key), str) or not data["input"][key].strip():
            raise SelectorValidationError(f"input.{key} must be a non-empty selector string")

    for key in ("assistant_container", "reasoning_container"):
        if not isinstance(data["messages"].get(key), str) or not data["messages"][key].strip():
            raise SelectorValidationError(f"messages.{key} must be a non-empty selector string")

    alerts = data.get("auth_and_alerts")
    if not isinstance(alerts, dict):
        raise SelectorValidationError("Section 'auth_and_alerts' must be a mapping")
    for key in ("login_indicators", "challenge_indicators", "limit_indicators"):
        values = alerts.get(key)
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            raise SelectorValidationError(f"auth_and_alerts.{key} must be a list of selector strings")

    timings = data.get("timings")
    if not isinstance(timings, dict):
        raise SelectorValidationError("Section 'timings' must be a mapping")
    for key in ("poll_interval_ms", "idle_finish_ms", "navigation_timeout_ms", "generation_timeout_seconds"):
        if not isinstance(timings.get(key), (int, float)) or timings[key] <= 0:
            raise SelectorValidationError(f"timings.{key} must be a positive number")

    if not isinstance(data.get("base_url"), str) or not data["base_url"].strip():
        raise SelectorValidationError("base_url must be a non-empty string")
    return data


def _resolve_path() -> Path:
    env_path = os.environ.get("SELECTORS_PATH") or get_settings().selectors_path
    if env_path:
        return Path(env_path)
    return DEFAULT_SELECTORS_PATH


class SelectorLoader:
    """Loads selectors.yaml and supports hot reload when the file changes."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else _resolve_path()
        self._data: dict[str, Any] = {}
        self._mtime: float = 0.0
        self._updated_at: float = 0.0
        self.load()

    def load(self) -> dict[str, Any]:
        text = self.path.read_text(encoding="utf-8")
        data = validate_selectors(yaml.safe_load(text))
        self._data = data
        self._mtime = self.path.stat().st_mtime
        self._updated_at = time.time()
        return data

    def reload(self) -> dict[str, Any]:
        return self.load()

    def validate_text(self, yaml_text: str) -> dict[str, Any]:
        try:
            parsed = yaml.safe_load(yaml_text)
        except yaml.YAMLError as exc:
            raise SelectorValidationError(f"YAML syntax error: {exc}") from exc
        return validate_selectors(parsed)

    def save(self, yaml_text: str) -> dict[str, Any]:
        self.validate_text(yaml_text)
        self.path.write_text(yaml_text, encoding="utf-8")
        return self.load()

    def get_text(self) -> str:
        return self.path.read_text(encoding="utf-8")

    def _maybe_reload(self) -> None:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return
        if mtime != self._mtime:
            try:
                self.load()
            except Exception:
                # Keep the last known good configuration if the file becomes invalid on disk.
                pass

    @property
    def data(self) -> dict[str, Any]:
        self._maybe_reload()
        return self._data

    @property
    def version(self) -> int | None:
        version = self.data.get("version")
        return int(version) if isinstance(version, int) else None

    @property
    def updated_at(self) -> float:
        return self._updated_at

    def get(self, *keys: str, default: Any = None) -> Any:
        node: Any = self.data
        for key in keys:
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    def selectors(self, *keys: str) -> list[str]:
        """Return a list of individual selectors for a comma-separated field."""
        value = self.get(*keys)
        result = split_selector_list(value)
        if not result:
            raise SelectorValidationError(f"Selector list is empty: {'.'.join(keys)}")
        return result

    def selector(self, *keys: str) -> str:
        values = self.selectors(*keys)
        return ", ".join(values)

    def selector_groups(self, *keys: str) -> list[str]:
        """For indicator fields that are YAML lists (or comma-separated strings)."""
        value = self.get(*keys)
        if isinstance(value, list):
            return [str(v).strip() for v in value if str(v).strip()]
        return split_selector_list(value)

    def timings(self, key: str, default: float) -> float:
        value = self.get("timings", key, default=default)
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def completion_url_patterns(self) -> list[str]:
        patterns = self.get("completion_url_patterns", default=[]) or []
        return [str(p) for p in patterns if str(p)]

    def effective_base_url(self) -> str:
        """Env override (useful for local mock/tests); otherwise base_url from YAML."""
        settings = get_settings()
        env_override = os.environ.get("DEEPSEEK_BASE_URL")
        if env_override and env_override != DEFAULT_BASE_URL:
            return env_override
        yaml_url = str(self.data.get("base_url") or DEFAULT_BASE_URL)
        if yaml_url and yaml_url != DEFAULT_BASE_URL:
            return yaml_url
        return settings.deepseek_base_url or yaml_url


_loader: SelectorLoader | None = None


def get_selector_loader() -> SelectorLoader:
    global _loader
    if _loader is None:
        _loader = SelectorLoader()
    return _loader

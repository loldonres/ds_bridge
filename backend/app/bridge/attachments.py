from __future__ import annotations

import base64
import os
import re
from dataclasses import dataclass


@dataclass
class Attachment:
    name: str
    mime: str
    data: bytes


TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".json", ".csv", ".tsv", ".py", ".js", ".jsx", ".ts", ".tsx",
    ".html", ".htm", ".css", ".scss", ".xml", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".log",
    ".sql", ".sh", ".bat", ".ps1", ".c", ".h", ".cpp", ".hpp", ".cs", ".java", ".go", ".rs",
    ".php", ".rb", ".swift", ".kt", ".toml", ".env", ".gitignore", ".dockerfile", ".tex",
}
TEXT_MIME_HINTS = ("json", "xml", "javascript", "yaml", "x-yaml", "x-sh", "x-python", "toml", "sql")


def is_text_attachment(attachment: Attachment) -> bool:
    mime = (attachment.mime or "").lower()
    if mime.startswith("text/"):
        return True
    if any(hint in mime for hint in TEXT_MIME_HINTS):
        return True
    _, ext = os.path.splitext(attachment.name.lower())
    return ext in TEXT_EXTENSIONS


def sanitize_filename(name: str, default: str = "file") -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r"[^\w.\-() +]+", "_", base, flags=re.UNICODE).strip(" .")
    if not base or base in (".", ".."):
        base = default
    return base[:120]


def split_data_uri(uri: str, *, default_mime: str, default_name: str) -> tuple[str, str, str]:
    """Return (name, mime, base64_data) from a data: URI or raw base64 string."""
    text = uri.strip()
    if text.startswith("data:"):
        header, sep, payload = text[5:].partition(",")
        if not sep:
            raise ValueError("malformed data URI")
        mime = header.split(";")[0] or default_mime
        if ";base64" not in header.lower():
            raw = payload.encode("utf-8")
            return default_name, mime, base64.b64encode(raw).decode("ascii")
        name = default_name
        return name, mime, payload
    return default_name, default_mime, text


def decode_attachment(name: str, mime: str | None, data_base64: str) -> Attachment:
    mime_value = (mime or "application/octet-stream").strip() or "application/octet-stream"
    payload = (data_base64 or "").strip()
    if not payload:
        raise ValueError("empty file data")
    if payload.startswith("data:"):
        _, mime_value, payload = split_data_uri(payload, default_mime=mime_value, default_name=name)
    try:
        data = base64.b64decode(payload, validate=False)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("invalid base64 data") from exc
    if not data:
        raise ValueError("empty file data")
    return Attachment(name=sanitize_filename(name or "file"), mime=mime_value, data=data)

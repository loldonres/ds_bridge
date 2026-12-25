"""Output text normalization helpers.

Fixes a formatting glitch seen in DeepSeek responses: a bullet list sometimes
arrives with the dash on its own line and the item text on the next line:

    -
    Информация 1
    -
    Информация 2

Both the non-streaming and streaming paths convert such sequences into normal
single-line bullets ("- Информация 1").
"""

from __future__ import annotations

BULLET_MARKERS = {"-", "*", "•", "—", "–"}


class BulletListNormalizer:
    """Streaming-friendly normalizer for lone bullet markers.

    Lines that consist only of a bullet marker are held until the next line
    starts, then joined as "<marker> <text>". Normal text is streamed through
    immediately without waiting for the line to finish.
    """

    def __init__(self) -> None:
        self._line: str = ""
        self._normal_mode: bool = False
        self._pending_marker: str | None = None

    @staticmethod
    def _is_marker_candidate(text: str) -> bool:
        stripped = text.strip()
        if stripped == "":
            return True
        return stripped in BULLET_MARKERS

    def _start_normal_line(self, out: list[str]) -> None:
        content = self._line
        prefix = ""
        if self._pending_marker is not None:
            prefix = self._pending_marker + " "
            content = content.lstrip()
            self._pending_marker = None
        self._normal_mode = True
        self._line = ""
        out.append(prefix + content)

    def _finish_line(self, out: list[str]) -> None:
        if self._normal_mode:
            out.append("\n")
            self._normal_mode = False
            self._line = ""
            return
        line = self._line
        self._line = ""
        stripped = line.strip()
        if self._pending_marker is not None:
            if stripped == "":
                # Blank line between a lone marker and its text: skip it.
                return
            marker = self._pending_marker
            self._pending_marker = None
            out.append(marker + " " + line.lstrip() + "\n")
            return
        if stripped in BULLET_MARKERS:
            self._pending_marker = line.rstrip()
            return
        out.append(line + "\n")

    def feed(self, text: str) -> str:
        if not text:
            return ""
        out: list[str] = []
        for char in text:
            if char == "\n":
                self._finish_line(out)
            elif self._normal_mode:
                out.append(char)
            else:
                self._line += char
                if not self._is_marker_candidate(self._line):
                    self._start_normal_line(out)
        return "".join(out)

    def flush(self) -> str:
        out: list[str] = []
        if self._normal_mode:
            self._normal_mode = False
            self._line = ""
            return ""
        line = self._line
        self._line = ""
        if self._pending_marker is not None:
            marker = self._pending_marker
            self._pending_marker = None
            if line.strip():
                out.append(marker + " " + line.lstrip())
            else:
                out.append(marker)
            return "".join(out)
        if line:
            stripped = line.strip()
            if stripped in BULLET_MARKERS:
                out.append(line.rstrip())
            else:
                out.append(line)
        return "".join(out)


def normalize_list_bullets(text: str) -> str:
    if not text:
        return text
    normalizer = BulletListNormalizer()
    return normalizer.feed(text) + normalizer.flush()

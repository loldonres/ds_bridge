from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

DeltaKind = Literal["content", "reasoning"]

# Fragment types that belong to the visible assistant answer.
REASONING_FRAGMENT_TYPES = {"THINK", "REASONING", "THINKING", "THOUGHT"}
CONTENT_FRAGMENT_TYPES = {"RESPONSE", "ANSWER", "TEXT", "OUTPUT", "FINAL", "MESSAGE", "CONTENT"}
# Control markers sent by the DeepSeek web stream (not answer text).
CONTROL_MARKERS = {
    "FINISHED",
    "DONE",
    "STOP",
    "END",
    "COMPLETE",
    "COMPLETED",
    "CLOSED",
    "[DONE]",
    "WIP",
    "INCOMPLETE",
    "CONTENT_FILTER",
    "CONTEXT_LENGTH_EXCEEDED",
    "TIMEOUT",
}
# Named SSE events that carry service information, never answer text.
CONTROL_EVENTS = {
    "ready",
    "title",
    "update_session",
    "update_parent_message",
    "update_file",
    "toast",
    "hint",
    "close",
    "finish",
}


@dataclass
class StreamDelta:
    kind: DeltaKind
    text: str


class DeepSeekStreamParser:
    """Incremental parser for DeepSeek web completion streams.

    Current chat.deepseek.com uses a JSON-patch style SSE protocol:
      * first frame: {"v": {"response": {"fragments": [...], "status": "WIP", ...}}}
      * patches:     {"p": "response/fragments/-1/content", "o": "APPEND", "v": " text"}
                     {"v": " continued text"}  (path and operation are inherited)
                     {"p": "response/fragments", "o": "APPEND", "v": [{"type": "RESPONSE", ...}]}
                     {"p": "response/status", "o": "SET", "v": "FINISHED"}
                     {"p": "response", "o": "BATCH", "v": [...]}
      * named events: event: ready / update_session / title / close / finish

    The parser maintains the virtual response document, applies patches, and emits
    only visible text deltas: RESPONSE fragments -> content, THINK fragments ->
    reasoning. SEARCH/FILE/TIP and other service fragments as well as control
    frames are ignored.

    Older snapshot formats and OpenAI-style chunks are supported as fallbacks.
    """

    def __init__(self) -> None:
        self._buffer: str = ""
        self._doc: dict[str, Any] = {}
        self._prev_path: str = ""
        self._prev_op: str = "SET"
        self._event: str | None = None
        self._emitted: dict[str, str] = {"content": "", "reasoning": ""}
        self._fragments: dict[str, str] = {}
        self.done: bool = False
        self.finish_reason: str | None = None
        self.error: str | None = None
        self.saw_any_payload: bool = False

    # -- low level ---------------------------------------------------------
    def feed_chunk(self, chunk: str) -> list[StreamDelta]:
        if not chunk:
            return []
        self._buffer += chunk.replace("\r\n", "\n").replace("\r", "\n")
        out: list[StreamDelta] = []
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            out.extend(self.feed_line(line))
        return out

    def finish(self) -> list[StreamDelta]:
        out: list[StreamDelta] = []
        tail = self._buffer.strip()
        if tail:
            out.extend(self.feed_line(tail))
        self._buffer = ""
        return out

    def feed_line(self, line: str) -> list[StreamDelta]:
        raw = line.strip()
        if raw == "":
            self._event = None
            return []
        if raw.startswith(":") or raw.startswith("id:") or raw.startswith("retry:"):
            return []
        if raw.startswith("event:"):
            event = raw[6:].strip().lower()
            self._event = event
            if event in ("close", "finish"):
                self.done = True
            return []
        if raw.startswith("data:"):
            raw = raw[5:].strip()
        if not raw:
            return []
        if raw == "[DONE]":
            self.done = True
            return []
        if self._event in CONTROL_EVENTS:
            return []
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return []
        return self._parse_payload(payload)

    # -- payload dispatch --------------------------------------------------
    def _parse_payload(self, payload: Any) -> list[StreamDelta]:
        if isinstance(payload, str):
            return self._emit_plain("content", payload) if payload else []
        if not isinstance(payload, dict):
            return []
        self.saw_any_payload = True

        error = payload.get("error")
        if error:
            if isinstance(error, dict):
                self.error = str(error.get("message") or error.get("code") or error)
            else:
                self.error = str(error)
            return []

        choices = payload.get("choices")
        if isinstance(choices, list):
            return self._parse_choices(choices)

        if "v" in payload or "p" in payload or "o" in payload:
            return self._handle_patch_payload(payload)

        return self._parse_flat(payload)

    # -- OpenAI-style chunks (fallback) ------------------------------------
    def _parse_choices(self, choices: list[Any]) -> list[StreamDelta]:
        out: list[StreamDelta] = []
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            finish = choice.get("finish_reason")
            if finish:
                self.finish_reason = str(finish)
            delta = choice.get("delta")
            if isinstance(delta, dict):
                reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                if isinstance(reasoning, str) and reasoning:
                    out.extend(self._append_direct("reasoning", reasoning))
                content = delta.get("content")
                if isinstance(content, str) and content:
                    out.extend(self._append_direct("content", content))
            message = choice.get("message")
            if isinstance(message, dict):
                reasoning = message.get("reasoning_content") or message.get("reasoning")
                if isinstance(reasoning, str) and reasoning:
                    out.extend(self._append_direct("reasoning", reasoning))
                content = message.get("content")
                if isinstance(content, str) and content:
                    out.extend(self._append_direct("content", content))
        return out

    # -- DeepSeek JSON-patch / snapshot protocol ---------------------------
    def _handle_patch_payload(self, payload: dict[str, Any]) -> list[StreamDelta]:
        path = payload.get("p", None)
        if path is None:
            path = self._prev_path
        if not isinstance(path, str):
            path = ""
        op_raw = payload.get("o", None)
        if op_raw is None:
            op = self._prev_op
        else:
            op = str(op_raw).upper()
        if not op:
            op = "SET"
        has_value = "v" in payload
        value = payload.get("v", None)

        # A bare {"v": "FINISHED"} control marker (old captures) must never leak.
        if (
            isinstance(value, str)
            and value.strip().upper() in CONTROL_MARKERS
            and ("p" not in payload or path in ("response/status", "status"))
        ):
            self.done = True
            if "p" in payload:
                self._prev_path = path
                self._prev_op = op
            return []

        self._prev_path = path
        self._prev_op = op

        # Whole-document replacement or root-level plain text (legacy formats).
        if path == "" and op == "SET":
            if not has_value:
                return []
            if isinstance(value, dict):
                if isinstance(value.get("response"), dict):
                    self._doc = value
                else:
                    self._doc = {"response": value}
                return self._sync_doc()
            if isinstance(value, str):
                token = value.strip()
                upper = token.upper()
                if upper in CONTROL_MARKERS:
                    self.done = True
                    return []
                if token.isupper() and len(token) <= 32 and all(ch.isalnum() or ch in "_-[] ." for ch in token):
                    return []
                return self._emit_plain("content", value)
            return []

        if has_value:
            self._apply_patch(path, op, value)
        return self._sync_doc()

    def _apply_patch(self, path: str, op: str, value: Any, *, _depth: int = 0) -> None:
        if _depth > 16:
            return
        if op == "BATCH":
            if isinstance(value, list):
                for child in value:
                    if not isinstance(child, dict):
                        continue
                    child_path = child.get("p", "")
                    if not isinstance(child_path, str):
                        child_path = ""
                    child_op = str(child.get("o") or "SET").upper()
                    full_path = path + ("/" + child_path if child_path else "")
                    if "v" in child:
                        self._apply_patch(full_path, child_op, child.get("v"), _depth=_depth + 1)
            return

        segments = [seg for seg in path.split("/") if seg != ""]
        if not segments:
            if op == "SET" and isinstance(value, dict):
                self._doc = value if isinstance(value.get("response"), dict) else {"response": value}
            return
        if not isinstance(self._doc, dict):
            self._doc = {}

        node: Any = self._doc
        for index, segment in enumerate(segments[:-1]):
            next_segment = segments[index + 1]
            if isinstance(node, list):
                idx = self._resolve_index(segment, len(node))
                if idx is None or idx < 0 or idx >= len(node):
                    return
                node = node[idx]
                continue
            if not isinstance(node, dict):
                return
            if segment not in node or node[segment] is None:
                if next_segment == "-1" or self._is_index(next_segment):
                    node[segment] = []
                else:
                    node[segment] = {}
            node = node[segment]
        if node is None:
            return

        last = segments[-1]
        if isinstance(node, list):
            if last == "-1":
                if not node:
                    if op == "APPEND" and isinstance(value, list):
                        node.extend(value)
                    return
                target_idx = len(node) - 1
            else:
                idx = self._resolve_index(last, len(node))
                if idx is None:
                    return
                if idx == len(node):
                    if op == "SET":
                        node.append(value)
                    elif op == "APPEND":
                        if isinstance(value, list):
                            node.extend(value)
                        else:
                            node.append(value)
                    return
                if idx < 0 or idx > len(node):
                    return
                target_idx = idx
            if op == "SET":
                node[target_idx] = value
            elif op == "APPEND":
                current = node[target_idx]
                if isinstance(current, str) and isinstance(value, str):
                    node[target_idx] = current + value
                elif isinstance(current, list) and isinstance(value, list):
                    current.extend(value)
                elif current is None:
                    node[target_idx] = value
            return

        if not isinstance(node, dict) or last == "-1":
            return
        if op == "SET":
            node[last] = value
        elif op == "APPEND":
            current = node.get(last)
            if isinstance(current, str) and isinstance(value, str):
                node[last] = current + value
            elif isinstance(current, list):
                if isinstance(value, list):
                    current.extend(value)
                else:
                    current.append(value)
            elif current is None:
                node[last] = value
            elif isinstance(value, str):
                node[last] = str(current) + value
            else:
                node[last] = value

    @staticmethod
    def _is_index(segment: str) -> bool:
        if segment == "-1":
            return True
        try:
            int(segment)
            return True
        except ValueError:
            return False

    @staticmethod
    def _resolve_index(segment: str, length: int) -> int | None:
        try:
            idx = int(segment)
        except ValueError:
            return None
        if idx < 0:
            idx += length
        return idx

    def _sync_doc(self) -> list[StreamDelta]:
        """Compute visible text from the response document and emit new deltas."""
        doc = self._doc if isinstance(self._doc, dict) else {}
        response = doc.get("response")
        if not isinstance(response, dict):
            response = {}

        status = response.get("status")
        if isinstance(status, str) and status.strip().upper() in CONTROL_MARKERS:
            if status.strip().upper() not in ("WIP",):
                self.done = True

        content_parts: list[str] = []
        reasoning_parts: list[str] = []

        fragments = response.get("fragments")
        if isinstance(fragments, list):
            for fragment in fragments:
                if not isinstance(fragment, dict):
                    continue
                raw_type = fragment.get("type")
                if raw_type is None:
                    ftype = "RESPONSE"
                else:
                    ftype = str(raw_type).upper()
                if ftype in REASONING_FRAGMENT_TYPES:
                    text = fragment.get("content")
                    if isinstance(text, str) and text:
                        reasoning_parts.append(text)
                elif ftype in CONTENT_FRAGMENT_TYPES:
                    text = fragment.get("content")
                    if isinstance(text, str) and text:
                        content_parts.append(text)
                # SEARCH / FILE / TIP / REQUEST and other service fragments are ignored.

        flat_content = response.get("content")
        if isinstance(flat_content, str) and flat_content:
            content_parts.append(flat_content)
        flat_reasoning = response.get("thinking_content")
        if not isinstance(flat_reasoning, str):
            flat_reasoning = response.get("reasoning_content")
        if isinstance(flat_reasoning, str) and flat_reasoning:
            reasoning_parts.append(flat_reasoning)

        out: list[StreamDelta] = []
        out.extend(self._emit_target("reasoning", "".join(reasoning_parts)))
        out.extend(self._emit_target("content", "".join(content_parts)))
        return out

    def _emit_target(self, kind: DeltaKind, target: str) -> list[StreamDelta]:
        emitted = self._emitted[kind]
        if not target:
            return []
        if target == emitted:
            return []
        if target.startswith(emitted):
            delta = target[len(emitted) :]
            self._emitted[kind] = target
            return [StreamDelta(kind, delta)] if delta else []
        if emitted.startswith(target):
            # Snapshot temporarily shorter than already emitted text: wait for growth.
            return []
        if not emitted:
            self._emitted[kind] = target
            return [StreamDelta(kind, target)]
        # Diverged snapshot: emit only the part after the common prefix.
        limit = min(len(emitted), len(target))
        prefix = 0
        while prefix < limit and emitted[prefix] == target[prefix]:
            prefix += 1
        if prefix >= max(1, len(emitted) // 2):
            delta = target[prefix:]
            self._emitted[kind] = target
            return [StreamDelta(kind, delta)] if delta else []
        # Completely different content (new message in the same document):
        self._emitted[kind] = target
        return [StreamDelta(kind, target)]

    # -- helpers for fallback formats --------------------------------------
    def _append_direct(self, kind: DeltaKind, text: str) -> list[StreamDelta]:
        if not text:
            return []
        self._emitted[kind] = self._emitted[kind] + text
        return [StreamDelta(kind, text)]

    def _emit_plain(self, kind: DeltaKind, text: str) -> list[StreamDelta]:
        if not text:
            return []
        emitted = self._emitted[kind]
        if emitted and text == emitted:
            return []
        if emitted and text.startswith(emitted):
            candidate = text[len(emitted) :]
        else:
            candidate = text
        if not candidate:
            return []
        self._emitted[kind] = emitted + candidate
        return [StreamDelta(kind, candidate)]

    def _parse_flat(self, data: dict[str, Any]) -> list[StreamDelta]:
        out: list[StreamDelta] = []
        reasoning = data.get("reasoning_content") or data.get("reasoning")
        if isinstance(reasoning, str) and reasoning:
            out.extend(self._emit_plain("reasoning", reasoning))
        elif isinstance(reasoning, dict):
            text = reasoning.get("content")
            if isinstance(text, str) and text:
                out.extend(self._emit_plain("reasoning", text))
        content = data.get("content")
        kind_token = str(data.get("type") or "").upper()
        if (
            isinstance(content, str)
            and content
            and kind_token
            not in ("SEARCH", "TOOL", "FILE", "STATUS", "PROGRESS", "CITATION", "REFERENCE", "REFERENCE_LIST", "TIP")
        ):
            if kind_token in REASONING_FRAGMENT_TYPES:
                out.extend(self._emit_plain("reasoning", content))
            elif kind_token == "" or kind_token in CONTENT_FRAGMENT_TYPES:
                out.extend(self._emit_plain("content", content))
        if data.get("finish_reason"):
            self.finish_reason = str(data["finish_reason"])
        if data.get("done") is True:
            self.done = True
        return out


def parse_sse_text(text: str) -> tuple[str, str]:
    """Parse a full SSE body and return (reasoning_content, content)."""
    parser = DeepSeekStreamParser()
    reasoning: list[str] = []
    content: list[str] = []
    for delta in parser.feed_chunk(text):
        (reasoning if delta.kind == "reasoning" else content).append(delta.text)
    for delta in parser.finish():
        (reasoning if delta.kind == "reasoning" else content).append(delta.text)
    return "".join(reasoning), "".join(content)


class DomDiffTracker:
    """Tracks incremental text growth of a DOM element."""

    def __init__(self) -> None:
        self.accum: str = ""

    def update(self, text: str) -> str:
        if text is None:
            return ""
        if text == self.accum:
            return ""
        if self.accum and text.startswith(self.accum):
            delta = text[len(self.accum) :]
            self.accum = text
            return delta
        if self.accum and self.accum.startswith(text):
            # Text shrank (element replaced); wait for it to grow back.
            return ""
        if not self.accum:
            self.accum = text
            return text
        # The rendered text was revised (e.g. markdown/code block re-rendered
        # with highlighting). Emit only the suffix after the common prefix so
        # the answer is never duplicated wholesale.
        limit = min(len(self.accum), len(text))
        prefix = 0
        while prefix < limit and self.accum[prefix] == text[prefix]:
            prefix += 1
        if prefix >= max(1, len(self.accum) // 2):
            delta = text[prefix:]
            self.accum = text
            return delta
        self.accum = text
        return text

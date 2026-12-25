from __future__ import annotations

import json

from app.bridge.stream_parser import DeepSeekStreamParser, DomDiffTracker, parse_sse_text


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _merge(deltas) -> dict[str, str]:
    out: dict[str, str] = {"content": "", "reasoning": ""}
    for delta in deltas:
        out[delta.kind] += delta.text
    return out


def test_deepseek_web_cumulative_fragments_think_and_response() -> None:
    parser = DeepSeekStreamParser()
    stream = ""
    for text in ["Раз", "Размышляю", "Размышляю дальше"]:
        stream += _sse({"v": {"response": {"fragments": [{"id": 1, "type": "THINK", "content": text}]}}})
    for text in ["От", "Ответ", "Ответ готов"]:
        stream += _sse({"v": {"response": {"fragments": [{"id": 2, "type": "RESPONSE", "content": text}]}}})
    stream += "data: [DONE]\n\n"

    deltas = parser.feed_chunk(stream)
    merged = _merge(deltas)
    assert merged["reasoning"] == "Размышляю дальше"
    assert merged["content"] == "Ответ готов"
    assert parser.done is True


def test_deepseek_web_incremental_fragments() -> None:
    parser = DeepSeekStreamParser()
    stream = ""
    for text in ["При", "вет", ", мир"]:
        stream += _sse({"v": {"response": {"fragments": [{"type": "RESPONSE", "content": text}]}}})
    deltas = parser.feed_chunk(stream)
    assert _merge(deltas)["content"] == "Привет, мир"


def test_openai_style_chunks() -> None:
    parser = DeepSeekStreamParser()
    payloads = [
        {"choices": [{"delta": {"role": "assistant"}, "finish_reason": None}]},
        {"choices": [{"delta": {"reasoning_content": "хм "}, "finish_reason": None}]},
        {"choices": [{"delta": {"reasoning_content": "ладно"}, "finish_reason": None}]},
        {"choices": [{"delta": {"content": "Ответ"}, "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
    ]
    stream = "".join(_sse(p) for p in payloads) + "data: [DONE]\n\n"
    deltas = parser.feed_chunk(stream)
    merged = _merge(deltas)
    assert merged["reasoning"] == "хм ладно"
    assert merged["content"] == "Ответ"
    assert parser.finish_reason == "stop"
    assert parser.done is True


def test_incomplete_chunks_are_reassembled() -> None:
    parser = DeepSeekStreamParser()
    frame = _sse({"v": {"response": {"fragments": [{"id": 1, "type": "RESPONSE", "content": "Целый ответ"}]}}})
    collected = []
    for i in range(0, len(frame), 7):
        collected.extend(parser.feed_chunk(frame[i : i + 7]))
    collected.extend(parser.finish())
    assert _merge(collected)["content"] == "Целый ответ"


def test_parse_sse_text_helper_and_plain_json_body() -> None:
    body = _sse({"v": {"response": {"fragments": [{"id": 1, "type": "THINK", "content": "думаю"}]}}}) + _sse(
        {"v": {"response": {"fragments": [{"id": 2, "type": "RESPONSE", "content": "готово"}]}}}
    )
    reasoning, content = parse_sse_text(body)
    assert reasoning == "думаю"
    assert content == "готово"

    # Plain JSON body without SSE framing
    parser = DeepSeekStreamParser()
    deltas = parser.feed_chunk(json.dumps({"content": "просто json", "reasoning_content": "мысль"}))
    deltas.extend(parser.finish())
    merged = _merge(deltas)
    assert merged["content"] == "просто json"
    assert merged["reasoning"] == "мысль"


def test_interface_fragment_types_are_ignored() -> None:
    parser = DeepSeekStreamParser()
    stream = ""
    stream += _sse({"v": {"response": {"fragments": [{"id": 1, "type": "SEARCH", "content": "Поиск в интернете..."}]}}})
    stream += _sse({"v": {"response": {"fragments": [{"id": 2, "type": "TOOL", "content": "Открываю страницу"}]}}})
    stream += _sse({"v": {"response": {"fragments": [{"id": 3, "type": "STATUS", "content": "Готово"}]}}})
    stream += _sse({"v": {"response": {"fragments": [{"id": 4, "type": "THINK", "content": "рассуждаю"}]}}})
    stream += _sse({"v": {"response": {"fragments": [{"id": 5, "type": "RESPONSE", "content": "Чистый ответ"}]}}})
    deltas = parser.feed_chunk(stream)
    merged = _merge(deltas)
    assert merged["content"] == "Чистый ответ"
    assert merged["reasoning"] == "рассуждаю"

    flat = DeepSeekStreamParser()
    ui_deltas = flat.feed_line('data: {"type": "SEARCH", "content": "скрытый виджет"}')
    text_deltas = flat.feed_line('data: {"type": "RESPONSE", "content": "видимый текст"}')
    assert _merge(ui_deltas)["content"] == ""
    assert _merge(text_deltas)["content"] == "видимый текст"


def test_json_patch_protocol_spaces_language_and_control_frames() -> None:
    frames = [
        'event: ready\ndata: {"request_message_id": 1, "response_message_id": 2}\n\n',
        'data: {"v": {"response": {"message_id": 2, "fragments": [], "status": "WIP"}}}\n\n',
        'data: {"p": "response/fragments", "o": "APPEND", "v": [{"id": 1, "type": "THINK", "content": ""}]}\n\n',
        'data: {"p": "response/fragments/-1/content", "o": "APPEND", "v": "Let me "}\n\n',
        'data: {"v": "think in English."}\n\n',
        'data: {"p": "response/thinking_elapsed_secs", "o": "SET", "v": 2.5}\n\n',
        'data: {"p": "response/fragments", "o": "APPEND", "v": [{"id": 2, "type": "RESPONSE", "content": ""}]}\n\n',
        'data: {"p": "response/fragments/-1/content", "o": "APPEND", "v": "Привет"}\n\n',
        'data: {"v": " мир! Это"}\n\n',
        'data: {"v": " ответ без потерь."}\n\n',
        'data: {"p": "response/status", "o": "SET", "v": "FINISHED"}\n\n',
        'event: title\ndata: {"content": "Заголовок чата"}\n\n',
        'event: close\ndata: {"click_behavior": "none", "auto_resume": false}\n\n',
    ]
    parser = DeepSeekStreamParser()
    deltas = []
    for frame in frames:
        deltas.extend(parser.feed_chunk(frame))
    merged = _merge(deltas)
    assert merged["content"] == "Привет мир! Это ответ без потерь."
    assert merged["reasoning"] == "Let me think in English."
    assert "FINISHED" not in merged["content"]
    assert "Заголовок чата" not in merged["content"]
    assert parser.done is True


def test_json_patch_batch_and_flat_fields() -> None:
    parser = DeepSeekStreamParser()
    stream = 'data: {"v": {"response": {"fragments": [], "content": "", "thinking_content": ""}}}\n\n'
    stream += (
        'data: {"p": "response", "o": "BATCH", "v": ['
        '{"p": "fragments", "o": "APPEND", "v": [{"type": "RESPONSE", "content": "A"}]}, '
        '{"p": "fragments/-1/content", "o": "APPEND", "v": " B"}'
        "]}\n\n"
    )
    stream += 'data: {"p": "response/thinking_content", "o": "APPEND", "v": "думаю"}\n\n'
    stream += 'data: {"p": "response/content", "o": "APPEND", "v": "Ответ"}\n\n'
    stream += 'data: {"v": " готов"}\n\n'
    merged = _merge(parser.feed_chunk(stream))
    assert merged["reasoning"] == "думаю"
    assert merged["content"] == "A BОтвет готов"


def test_finished_control_marker_is_not_content() -> None:
    parser = DeepSeekStreamParser()
    stream = ""
    stream += _sse({"v": {"response": {"fragments": [{"id": 1, "type": "RESPONSE", "content": "Готово"}]}}})
    stream += _sse({"v": "FINISHED"})
    stream += _sse({"v": {"response": {"fragments": [{"id": 2, "type": "RESPONSE", "content": "Готово!"}], "status": "FINISHED"}}})
    stream += "data: [DONE]\n\n"
    merged = _merge(parser.feed_chunk(stream))
    assert merged["content"] == "Готово!"
    assert "FINISHED" not in merged["content"]
    assert parser.done is True


def test_replay_under_new_fragment_ids_is_not_duplicated() -> None:
    parser = DeepSeekStreamParser()
    full = 'Вот код:\n```python\nprint("hi")\n```\nГотово.'
    stream = ""
    for index, prefix in enumerate([full[:10], full[:25], full[:40], full]):
        # Same cumulative answer resent under a fresh fragment id every chunk.
        stream += _sse({"v": {"response": {"fragments": [{"id": 100 + index, "type": "RESPONSE", "content": prefix}]}}})
    # Replay of the identical fragment id with unchanged content is also ignored.
    stream += _sse({"v": {"response": {"fragments": [{"id": 103, "type": "RESPONSE", "content": full}]}}})
    merged = _merge(parser.feed_chunk(stream))
    assert merged["content"] == full
    assert merged["content"].count("print") == 1


def test_dom_diff_tracker_handles_revision_without_duplication() -> None:
    tracker = DomDiffTracker()
    assert tracker.update("Hello world") == "Hello world"
    # Re-render changed the middle of the text: only the new suffix is emitted.
    assert tracker.update("Hello brave world") == "brave world"
    assert tracker.update("Hello brave world!") == "!"


def test_error_payload_is_captured() -> None:
    parser = DeepSeekStreamParser()
    parser.feed_line('data: {"error": {"message": "limited"}}')
    assert parser.error == "limited"


def test_dom_diff_tracker() -> None:
    tracker = DomDiffTracker()
    assert tracker.update("") == ""
    assert tracker.update("При") == "При"
    assert tracker.update("При") == ""
    assert tracker.update("Привет") == "вет"
    assert tracker.update("Привет, мир") == ", мир"
    # Element replaced with a new message text
    assert tracker.update("Новое") == "Новое"

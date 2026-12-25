from __future__ import annotations

import httpx
import pytest
from openai import AsyncOpenAI


def _make_sdk(application, api_key: str) -> AsyncOpenAI:
    http_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=application), timeout=60.0)
    return AsyncOpenAI(
        api_key=api_key,
        base_url="http://test/v1",
        http_client=http_client,
        max_retries=0,
    )


@pytest.mark.asyncio
async def test_openai_sdk_non_stream(application, bridge) -> None:
    sdk = _make_sdk(application, bridge["api_key"])
    try:
        models = await sdk.models.list()
        assert {m.id for m in models.data} == {"deepseek-chat", "deepseek-reasoner", "deepseek-web"}

        completion = await sdk.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": "SDK привет"}],
            stream=False,
        )
        assert completion.choices[0].message.content == "Ответ DeepSeek: SDK привет"
        assert completion.model == "deepseek-chat"
        assert completion.usage.total_tokens > 0
    finally:
        await sdk.close()
        if sdk._client is not None:  # noqa: SLF001
            await sdk._client.aclose()  # noqa: SLF001


@pytest.mark.asyncio
async def test_openai_sdk_stream_reasoner(application, bridge) -> None:
    sdk = _make_sdk(application, bridge["api_key"])
    try:
        stream = await sdk.chat.completions.create(
            model="deepseek-reasoner",
            messages=[{"role": "user", "content": "SDK стрим"}],
            stream=True,
        )
        content = ""
        reasoning = ""
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            content += delta.content or ""
            extra = getattr(delta, "reasoning_content", None)
            if extra is None and delta.model_extra:
                extra = delta.model_extra.get("reasoning_content")
            reasoning += extra or ""
        assert content == "Ответ DeepSeek: SDK стрим"
        assert "Размышляю над запросом" in reasoning
    finally:
        await sdk.close()
        if sdk._client is not None:  # noqa: SLF001
            await sdk._client.aclose()  # noqa: SLF001

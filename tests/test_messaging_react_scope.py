"""Message reactions are scoped to the adapter that supports them.

Only Telegram implements ``setMessageReaction``. Every other adapter must
keep the base no-op: return False and make no HTTP request at all.
"""

from __future__ import annotations

import httpx
import pytest

from leo.integrations.messaging import (
    DiscordAdapter,
    MessagingAdapter,
    TelegramAdapter,
    WhatsAppAdapter,
)


def _recording_client(seen: list[httpx.Request]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "adapter_cls", [MessagingAdapter, DiscordAdapter, WhatsAppAdapter]
)
async def test_non_telegram_react_is_a_no_op(adapter_cls, monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake-token-for-test")
    seen: list[httpx.Request] = []
    async with _recording_client(seen) as client:
        adapter = adapter_cls(client=client)
        assert await adapter.react("123", "42") is False
    assert seen == []


@pytest.mark.asyncio
async def test_telegram_react_posts_to_telegram(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake-token-for-test")
    seen: list[httpx.Request] = []
    async with _recording_client(seen) as client:
        adapter = TelegramAdapter(client=client)
        assert await adapter.react("123", "42", "👍") is True
    assert len(seen) == 1
    assert seen[0].url.host == "api.telegram.org"
    assert seen[0].url.path.endswith("/setMessageReaction")

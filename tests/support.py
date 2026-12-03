"""Helpers for the tests."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from httpx import AsyncClient


async def event_stream(client: AsyncClient, url: str) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Reads server sent events as (name, data)."""

    async with client.stream("GET", url) as response:
        assert response.status_code == 200, response.status_code
        name: str | None = None
        data: str | None = None
        async for line in response.aiter_lines():
            if line.startswith(":"):
                continue
            if line == "":
                if name is not None and data is not None:
                    yield name, json.loads(data)
                name, data = None, None
                continue
            field, _, value = line.partition(":")
            value = value.lstrip(" ")
            if field == "event":
                name = value
            elif field == "data":
                data = value


async def next_event(
    stream: AsyncIterator[tuple[str, dict[str, Any]]],
    name: str,
    timeout: float = 3.0,
) -> dict[str, Any]:
    """Waits for the next named event."""

    async def find() -> dict[str, Any]:
        async for event, data in stream:
            if event == name:
                return data
        raise AssertionError(f"No {name} event")

    return await asyncio.wait_for(find(), timeout)


async def fake_mcp(url: str, calls: list[Any]) -> list[dict[str, Any]]:
    """Answers MCP calls without OfficeBuild."""

    return [
        {
            "name": call.name,
            "arguments": call.arguments,
            "content": f"Mock MCP answered {call.name}",
            "isError": False,
        }
        for call in calls
    ]

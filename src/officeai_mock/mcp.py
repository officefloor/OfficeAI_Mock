"""Calls OfficeBuild's MCP tools from the mock."""

from __future__ import annotations

import json
from typing import Any

from mcp import ClientSession
from mcp import types as mcp_types
from mcp.client.streamable_http import streamable_http_client

from .rules import McpCall

MAX_RESULT = 20_000
MAX_DETAIL = 2_000


async def call_mcp_tools(url: str, calls: list[McpCall]) -> list[dict[str, Any]]:
    """Calls the MCP tools, recording what each answered."""

    if not calls:
        return []
    results: list[dict[str, Any]] = []
    try:
        async with streamable_http_client(url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                for call in calls:
                    try:
                        result = await session.call_tool(call.name, call.arguments)
                        results.append(
                            {
                                "name": call.name,
                                "arguments": call.arguments,
                                "content": result_text(result),
                                "isError": bool(result.is_error),
                            }
                        )
                    except Exception as error:
                        results.append(failed_call(call, error))
    except Exception as error:
        # Those not yet called, such as all of them when OfficeBuild could not be reached
        results.extend(failed_call(call, error) for call in calls[len(results):])
    return results


def failed_call(call: McpCall, error: BaseException) -> dict[str, Any]:
    """Records a call that could not be made, with what went wrong."""

    cause = root_cause(error)
    return {
        "name": call.name,
        "arguments": call.arguments,
        "error": type(cause).__name__,
        "detail": describe_error(cause),
    }


def root_cause(error: BaseException) -> BaseException:
    """The first error inside any groups, such as a refused connection, not the group."""

    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]
    return error


def describe_error(error: BaseException) -> str:
    """The error's type and message, for the test to read."""

    cause = root_cause(error)
    message = str(cause).strip()
    text = f"{type(cause).__name__}: {message}" if message else type(cause).__name__
    return text[:MAX_DETAIL]


def describe_results(results: list[dict[str, Any]]) -> str:
    """What the MCP tools answered, as the AI would tell the person."""

    parts: list[str] = []
    for result in results:
        if "content" in result:
            parts.append(str(result["content"]))
        else:
            parts.append(f"{result['name']} could not be called: {result.get('error', 'unknown')}")
    return "\n".join(parts)


def result_text(result: Any) -> str:
    """Turns an MCP result into text."""

    parts: list[str] = []
    for item in getattr(result, "content", None) or []:
        if isinstance(item, mcp_types.TextContent):
            parts.append(item.text)
        else:
            try:
                parts.append(json.dumps(item.model_dump(), ensure_ascii=False))
            except Exception:
                parts.append(str(item))
    text = "\n".join(part for part in parts if part).strip()
    if not text and getattr(result, "structured_content", None):
        text = json.dumps(result.structured_content, ensure_ascii=False)
    return (text or "Done.")[:MAX_RESULT]

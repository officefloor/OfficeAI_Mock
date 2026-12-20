"""Calls the MCP tools of OfficeBuild and of OfficeAssistant from the mock."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from typing import Any

from mcp import ClientSession
from mcp import types as mcp_types
from mcp.client.streamable_http import streamable_http_client

from .rules import OFFICEBUILD, McpCall

MAX_RESULT = 20_000
MAX_DETAIL = 2_000


class NotGiven(Exception):
    """The MCP server's address was not given, so its tools are not offered."""


async def call_mcp_tools(url: str | None, calls: list[McpCall]) -> list[dict[str, Any]]:
    """Calls the MCP tools of the server at the address, recording what each answered."""

    if not calls:
        return []
    if url is None:
        # As a real AI not given the server: its tools are not there to call
        return [failed_call(call, NotGiven(f"The {call.server} MCP server's address was not given")) for call in calls]
    results: list[dict[str, Any]] = []
    try:
        async with streamable_http_client(url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                for call in calls:
                    try:
                        result = await session.call_tool(call.name, call.arguments)
                        results.append(called(call, result))
                    except Exception as error:
                        results.append(failed_call(call, error))
    except Exception as error:
        # Those not yet called, such as all of them when OfficeBuild could not be reached
        results.extend(failed_call(call, error) for call in calls[len(results):])
    return results


def called(call: McpCall, result: Any) -> dict[str, Any]:
    """Records what a tool answered, with its fixed status when it gives one."""

    value: dict[str, Any] = {
        "name": call.name,
        "arguments": call.arguments,
        "content": result_text(result),
        "isError": bool(result.is_error),
    }
    if call.server != OFFICEBUILD:
        value["server"] = call.server
    status = result_status(result)
    if status is not None:
        value["status"] = status
    given = result_files(result)
    if given:
        value["files"] = given
    return value


def result_files(result: Any) -> list[dict[str, Any]]:
    """What each image or resource a tool gave holds, by its kind, size and SHA 256,
    so a test confirms the AI was given a file whole without reading it."""

    files: list[dict[str, Any]] = []
    for item in getattr(result, "content", None) or []:
        content: bytes | None = None
        uri: str | None = None
        kind: str | None = None
        if isinstance(item, mcp_types.ImageContent):
            content, kind = decoded(item.data), item.mime_type
        elif isinstance(item, mcp_types.EmbeddedResource):
            resource = item.resource
            uri, kind = str(resource.uri), resource.mime_type
            if isinstance(resource, mcp_types.BlobResourceContents):
                content = decoded(resource.blob)
            elif isinstance(resource, mcp_types.TextResourceContents):
                content = resource.text.encode("utf-8")
        if content is None:
            continue
        given: dict[str, Any] = {
            "type": item.type,
            "mimeType": kind,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        if uri is not None:
            given["uri"] = uri
        files.append(given)
    return files


def decoded(data: str) -> bytes | None:
    """The bytes of base 64 text, or None when it is not."""

    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None


def result_status(result: Any) -> str | None:
    """The fixed status a tool answered, such as take_over, so a test never reads its words."""

    structured = getattr(result, "structured_content", None)
    status = structured.get("status") if isinstance(structured, dict) else None
    return status if isinstance(status, str) else None


def failed_call(call: McpCall, error: BaseException) -> dict[str, Any]:
    """Records a call that could not be made, with what went wrong."""

    cause = root_cause(error)
    value: dict[str, Any] = {
        "name": call.name,
        "arguments": call.arguments,
        "error": type(cause).__name__,
        "detail": describe_error(cause),
    }
    if call.server != OFFICEBUILD:
        value["server"] = call.server
    return value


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

"""The control port of the mock, for the end to end tests."""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from .app import APPLICATION
from .files import write_files
from .rules import FileWrite, McpCall, parse_call, parse_rules
from .state import MockState


def create_control_app(state: MockState) -> FastAPI:
    """Creates the control port, which records and scripts the mock."""

    app = FastAPI(title="OfficeAssistant Mock AI Control", version="1")

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/rules")
    async def get_rules() -> dict[str, Any]:
        return {"rules": [rule.to_dict() for rule in state.rules]}

    @app.post("/rules")
    async def set_rules(request: Request) -> Response:
        body = await json_body(request)
        try:
            rules = parse_rules(body.get("rules") if isinstance(body, dict) else None)
        except (ValueError, TypeError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from None
        state.set_rules(rules)
        return Response(status_code=202)

    @app.delete("/rules")
    async def clear_rules() -> Response:
        state.set_rules([])
        return Response(status_code=204)

    @app.get("/record")
    async def record() -> dict[str, Any]:
        # The sessions still open, so a test can see each is ended
        return {"turns": state.records, "signIns": state.sign_ins, "sessions": list(state.sessions)}

    @app.post("/record")
    async def restore_record(request: Request) -> Response:
        # A stage of the tests restored, so its turns, sign ins and failures are
        # as they were, the sessions left as they are, as the AI starts new ones
        body = await json_body(request)
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Give the turns, sign ins and failures")
        state.records = list(body.get("turns", []))
        state.sign_ins = list(body.get("signIns", []))
        state.failures = list(body.get("failures", []))
        return Response(status_code=204)

    @app.get("/failures")
    async def failures() -> dict[str, Any]:
        return {"failures": state.failures}

    @app.post("/reset")
    async def reset() -> Response:
        await state.reset()
        return Response(status_code=204)

    @app.post("/ready")
    async def set_ready(request: Request) -> JSONResponse:
        body = await json_body(request)
        ready = body.get("ready") if isinstance(body, dict) else None
        if not isinstance(ready, bool):
            raise HTTPException(status_code=400, detail="ready must be true or false.")
        state.set_ready(ready)
        return JSONResponse({"ready": state.ready})

    @app.post("/mcp")
    async def call_mcp(request: Request) -> dict[str, Any]:
        body = await json_body(request)
        calls = parse_calls(body)
        results: list[dict[str, Any]] = []
        for call in calls:
            # Each to its own server, as a rule's calls are
            results.extend(await state.mcp_runner(state.settings.mcp_url_of(call.server), [call]))
        return {"results": results}

    @app.post("/write")
    async def write(request: Request) -> dict[str, Any]:
        body = await json_body(request)
        files = parse_files(body)
        results = write_files(state.settings.work / application_of(state, body), files)
        return {"results": results}

    return app


def application_of(state: MockState, body: Any) -> str:
    """The application to write into: the one named, else the newest session's."""

    application = body.get("application") if isinstance(body, dict) else None
    if application is None:
        sessions = list(state.sessions.values())
        application = sessions[-1].application if sessions else "default"
    if not isinstance(application, str) or not APPLICATION.fullmatch(application):
        raise HTTPException(status_code=400, detail="application is not a valid name.")
    return application


def parse_calls(body: Any) -> list[McpCall]:
    """Reads MCP calls from the control request."""

    values = body.get("calls") if isinstance(body, dict) else None
    if values is None and isinstance(body, dict) and isinstance(body.get("name"), str):
        values = [{key: body[key] for key in ("name", "arguments", "server") if key in body}]
    if not isinstance(values, list):
        raise HTTPException(status_code=400, detail="calls must be a list.")
    try:
        return [parse_call(value) for value in values]
    except ValueError as error:
        raise HTTPException(status_code=400, detail=f"{error}.") from None


def parse_files(body: Any) -> list[FileWrite]:
    """Reads files from the control request."""

    values = body.get("files") if isinstance(body, dict) else None
    if not isinstance(values, list):
        raise HTTPException(status_code=400, detail="files must be a list.")
    files: list[FileWrite] = []
    for value in values:
        if not isinstance(value, dict) or not isinstance(value.get("path"), str) or not isinstance(value.get("content"), str):
            raise HTTPException(status_code=400, detail="Each file needs path and content text.")
        files.append(FileWrite(value["path"], value["content"]))
    return files


async def json_body(request: Request) -> Any:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="The request must be JSON.")
    raw = await request.body()
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="The request is not valid JSON.") from None

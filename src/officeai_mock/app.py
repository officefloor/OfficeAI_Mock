"""The AI interface of the mock, so OfficeAssistant can talk to it."""

from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .events import format_event
from .settings import AGENT_IMAGE
from .state import MockState

INTERFACE_VERSION = "1"

APPLICATION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")

STATUS = {
    "interface": INTERFACE_VERSION,
    "provider": "mock",
}


def create_app(state: MockState) -> FastAPI:
    """Creates the AI interface of the mock."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await state.close()

    app = FastAPI(title="OfficeAssistant Mock AI", version=INTERFACE_VERSION, lifespan=lifespan)
    app.state.office = state

    @app.middleware("http")
    async def refuse_web_pages(request: Request, call_next):
        """Refuses a request from a web page, as OfficeAssistant sends no Origin."""

        if request.url.path.startswith("/api") and "origin" in request.headers:
            return Response(status_code=403)
        return await call_next(request)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException) -> Response:
        """Answers a bare status, as the interface sends no words."""

        return Response(status_code=error.status_code)

    @app.get("/api/status")
    async def status() -> dict[str, Any]:
        return {
            **STATUS,
            "name": state.settings.name,
            "signInHint": "The mock AI needs no sign in.",
            "image": AGENT_IMAGE,
            "model": "mock",
            "modelName": "Mock AI",
            "models": [{"id": "mock", "name": "Mock AI"}],
            "authMode": "api_key",
            "ready": state.ready,
        }

    @app.post("/api/signin")
    async def sign_in() -> Response:
        state.sign_in()
        return Response(status_code=202)

    @app.post("/api/model")
    async def set_model(request: Request) -> Response:
        body = await json_body(request)
        model = body.get("model") if isinstance(body, dict) else None
        if model != "mock":
            raise HTTPException(status_code=400)
        return Response(status_code=202)

    @app.post("/api/sessions")
    async def create_session(request: Request) -> JSONResponse:
        body = await json_body(request)
        application = body.get("application", "default") if isinstance(body, dict) else "default"
        if not isinstance(application, str) or not APPLICATION.fullmatch(application):
            raise HTTPException(status_code=400)
        session = await state.create_session(application)
        return JSONResponse({"id": session.id}, status_code=201)

    @app.post("/api/sessions/{session_id}/messages")
    async def send_message(session_id: str, request: Request) -> Response:
        session = session_or_404(state, session_id)
        body = await json_body(request)
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(status_code=400)
        if not state.ready:
            raise HTTPException(status_code=409)
        await session.send(text)
        return Response(status_code=202)

    @app.get("/api/sessions/{session_id}/events")
    async def events(session_id: str, request: Request) -> StreamingResponse:
        session = session_or_404(state, session_id)
        last = request.headers.get("last-event-id", "").strip()
        after = int(last) if last.isdigit() else None
        listener, history = session.events.subscribe(after)

        async def stream():
            try:
                for event in history:
                    yield format_event(event)
                while True:
                    try:
                        event = await asyncio.wait_for(listener.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    if event is None:
                        return
                    yield format_event(event)
            finally:
                session.events.unsubscribe(listener)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/sessions/{session_id}/answers")
    async def answer(session_id: str, request: Request) -> Response:
        session = session_or_404(state, session_id)
        body = await json_body(request)
        question_id = body.get("id") if isinstance(body, dict) else None
        text = body.get("answer") if isinstance(body, dict) else None
        if not isinstance(question_id, str) or not isinstance(text, str) or not text.strip():
            raise HTTPException(status_code=400)
        if not session.questions.answer(question_id, text):
            raise HTTPException(status_code=404)
        return Response(status_code=202)

    @app.delete("/api/sessions/{session_id}")
    async def delete_session(session_id: str) -> Response:
        if not await state.remove_session(session_id):
            raise HTTPException(status_code=404)
        return Response(status_code=204)

    return app


def session_or_404(state: MockState, session_id: str):
    session = state.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404)
    return session


async def json_body(request: Request) -> Any:
    """Reads a JSON body, so another web site can not post a form.

    A body that is not JSON answers 415.
    """

    raw = await request.body()
    if not raw.strip():
        return {}
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415)
    try:
        return json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=415) from None

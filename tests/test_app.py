"""Tests the mock's AI interface and control port."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from officeai_mock.app import create_app
from officeai_mock.control import create_control_app
from officeai_mock.state import MockState
from support import event_stream, fake_mcp, next_event


def state_for(settings, runner=fake_mcp) -> MockState:
    return MockState(settings, runner)


async def create_session(http: AsyncClient) -> str:
    response = await http.post("/api/sessions", json={"application": "default"})
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.anyio
async def test_status(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as url:
        async with AsyncClient(base_url=url) as http:
            answer = (await http.get("/api/status")).json()
            assert answer["provider"] == "mock"
            assert answer["name"] == "Mock AI"
            assert answer["model"] == "mock"
            assert answer["ready"] is True
            assert answer["signInHint"] == "The mock AI needs no sign in."
            assert answer["image"].startswith("data:image/svg+xml;base64,")


@pytest.mark.anyio
async def test_can_be_signed_out_and_back_in(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            assert (await http.get("/api/status")).json()["ready"] is True
            assert (await control.post("/ready", json={"ready": False})).status_code == 200
            assert (await http.get("/api/status")).json()["ready"] is False
            assert (await http.post("/api/signin")).status_code == 202
            assert (await http.get("/api/status")).json()["ready"] is True
            record = (await control.get("/record")).json()
            assert len(record["signIns"]) == 1


@pytest.mark.anyio
async def test_replies_with_the_matching_rule(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            rules = {"rules": [{"match": "hello", "reply": "Hello from the mock."}]}
            assert (await control.post("/rules", json=rules)).status_code == 202
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "Well hello there"})

            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                message = await next_event(stream, "message")
                done = await next_event(stream, "done")
            finally:
                await stream.aclose()
            assert message == {"text": "Hello from the mock."}
            assert done == {"text": "Hello from the mock."}

            record = (await control.get("/record")).json()
            assert record["turns"][0]["rule"] == "hello"
            assert record["turns"][0]["reply"] == "Hello from the mock."


@pytest.mark.anyio
async def test_writes_files_into_the_application(make_settings, live_server):
    settings = make_settings()
    state = state_for(settings)
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            await control.post(
                "/rules",
                json={
                    "rules": [
                        {
                            "match": "make a page",
                            "reply": "The page is ready.",
                            "writeFiles": [{"path": "site/index.html", "content": "<h1>Mock page</h1>"}],
                        }
                    ]
                },
            )
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "make a page"})
            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                await next_event(stream, "done")
            finally:
                await stream.aclose()

            assert (settings.work / "default" / "site" / "index.html").read_text() == "<h1>Mock page</h1>"
            record = (await control.get("/record")).json()
            assert record["turns"][0]["files"] == [{"path": "site/index.html", "written": True}]


@pytest.mark.anyio
async def test_calls_officebuild_mcp(make_settings, live_server):
    calls = []

    async def runner(url, mcp_calls):
        calls.extend(mcp_calls)
        return [{"name": call.name, "content": "Built shop", "isError": False} for call in mcp_calls]

    state = state_for(make_settings(), runner)
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            await control.post(
                "/rules",
                json={
                    "rules": [
                        {
                            "match": "build it",
                            "reply": "The build was triggered. {mcp}",
                            "mcp": [{"name": "build", "arguments": {"tests": False}}],
                        }
                    ]
                },
            )
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "build it"})
            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                tool = await next_event(stream, "tool")
                message = await next_event(stream, "message")
                await next_event(stream, "done")
            finally:
                await stream.aclose()
            assert tool == {"name": "build", "state": "started"}
            assert message == {"text": "The build was triggered. Built shop"}
            assert [(call.name, call.arguments) for call in calls] == [("build", {"tests": False})]
            record = (await control.get("/record")).json()
            assert record["turns"][0]["mcp"][0]["name"] == "build"


@pytest.mark.anyio
async def test_asks_a_question_and_uses_the_answer(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            await control.post(
                "/rules",
                json={
                    "rules": [
                        {
                            "match": "ask me",
                            "question": {"text": "Which colour?", "options": ["Blue", "Green"]},
                            "reply": "You chose {answer}.",
                        }
                    ]
                },
            )
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "ask me"})
            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                question = await next_event(stream, "question")
                assert question["text"] == "Which colour?"
                assert question["options"] == ["Blue", "Green"]
                answered = await http.post(
                    f"/api/sessions/{session}/answers",
                    json={"id": question["id"], "answer": "Blue"},
                )
                assert answered.status_code == 202
                message = await next_event(stream, "message")
                await next_event(stream, "done")
            finally:
                await stream.aclose()
            assert message == {"text": "You chose Blue."}
            record = (await control.get("/record")).json()
            assert record["turns"][0]["answer"] == "Blue"


@pytest.mark.anyio
async def test_default_reply(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as url:
        async with AsyncClient(base_url=url) as http:
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "anything"})
            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                message = await next_event(stream, "message")
            finally:
                await stream.aclose()
            assert message == {"text": "Mock AI received: anything"}


@pytest.mark.anyio
async def test_control_writes_files_and_calls_mcp(make_settings, live_server):
    settings = make_settings()

    async def runner(url, calls):
        return [{"name": call.name, "content": "pong", "isError": False} for call in calls]

    state = state_for(settings, runner)
    with live_server(create_control_app(state)) as url:
        async with AsyncClient(base_url=url) as control:
            written = (await control.post(
                "/write",
                json={"files": [{"path": "direct.txt", "content": "direct"}]},
            )).json()
            assert written["results"] == [{"path": "direct.txt", "written": True}]
            assert (settings.work / "default" / "direct.txt").read_text() == "direct"

            called = (await control.post("/mcp", json={"name": "check", "arguments": {}})).json()
            assert called["results"][0]["content"] == "pong"


@pytest.mark.anyio
async def test_reset_clears_the_mock(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            await control.post("/rules", json={"rules": [{"match": "x", "reply": "y"}]})
            session = await create_session(http)
            assert (await control.post("/reset")).status_code == 204
            assert (await control.get("/rules")).json() == {"rules": []}
            assert (await control.get("/record")).json() == {"turns": [], "signIns": []}
            assert (await http.post(f"/api/sessions/{session}/messages", json={"text": "x"})).status_code == 404


@pytest.mark.anyio
async def test_refuses_an_invalid_rule(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_control_app(state)) as url:
        async with AsyncClient(base_url=url) as control:
            response = await control.post("/rules", json={"rules": [{"match": "x", "mode": "unknown"}]})
            assert response.status_code == 400


@pytest.mark.anyio
async def test_changes_the_model(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as url:
        async with AsyncClient(base_url=url) as http:
            assert (await http.post("/api/model", json={"model": "mock"})).status_code == 202
            assert (await http.post("/api/model", json={"model": "other"})).status_code == 400


@pytest.mark.anyio
async def test_api_requires_json(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as url:
        async with AsyncClient(base_url=url) as http:
            response = await http.post(
                "/api/sessions",
                content='{"application":"default"}',
                headers={"content-type": "text/plain"},
            )
            assert response.status_code == 415

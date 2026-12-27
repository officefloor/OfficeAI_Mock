"""Tests the mock's AI interface and control port."""

from __future__ import annotations

from dataclasses import replace

import pytest
from httpx import AsyncClient

from officeai_mock.app import create_app
from officeai_mock.control import create_control_app
from mcp import types as mcp_types

from officeai_mock.mcp import call_mcp_tools, called
from officeai_mock.rules import McpCall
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
            assert "image" not in answer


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

    told = []

    async def runner(url, mcp_calls):
        calls.extend(mcp_calls)
        # What was told when each is called
        told.append([event for event in session_events() if event == "tool"])
        return [{"name": call.name, "content": "Built shop", "isError": False} for call in mcp_calls]

    state = state_for(make_settings(), runner)

    def session_events():
        return [event.name for each in state.sessions.values() for event in each.events._events]
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            await control.post(
                "/rules",
                json={
                    "rules": [
                        {
                            "match": "build it",
                            "reply": "The build was triggered. {mcp}",
                            "mcp": [{"name": "build", "arguments": {"tests": False}}, {"name": "run", "arguments": {}}],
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
            assert message == {"text": "The build was triggered. Built shop\nBuilt shop"}
            assert [(call.name, call.arguments) for call in calls] == [("build", {"tests": False}), ("run", {})]
            # Each told as it is called, never all before the first
            assert told == [["tool"], ["tool", "tool"]]
            record = (await control.get("/record")).json()
            assert record["turns"][0]["mcp"][0]["name"] == "build"


@pytest.mark.anyio
async def test_calls_officeassistant_mcp_for_the_web_window(make_settings, live_server):
    """Calls the web window's tools on OfficeAssistant's server, beside OfficeBuild's."""

    urls = []

    async def runner(url, mcp_calls):
        urls.extend((url, call.name) for call in mcp_calls)
        # Typing a password is refused, as OfficeAssistant answers it
        return [
            {"name": call.name, "server": call.server, "content": "Ask the person", "isError": True, "status": "take_over"}
            if call.name == "web.browser_type"
            else {"name": call.name, "content": "Done.", "isError": False}
            for call in mcp_calls
        ]

    settings = replace(make_settings(), assistant_mcp_url="http://officeassistant:7880/mcp")
    state = state_for(settings, runner)
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            web = "officeassistant"
            rules = {
                "rules": [
                    {
                        "match": "sign in to my site",
                        "reply": "Please sign in in the web window.",
                        "mcp": [
                            {"name": "web.browser_navigate", "arguments": {"url": "https://example.com"}, "server": web},
                            {"name": "web.browser_type", "arguments": {"ref": "e1", "text": "secret"}, "server": web},
                            {"name": "list_components"},
                        ],
                    }
                ]
            }
            assert (await control.post("/rules", json=rules)).status_code == 202
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "sign in to my site"})
            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                tools = [await next_event(stream, "tool") for _ in range(3)]
                await next_event(stream, "done")
            finally:
                await stream.aclose()

            assert [tool["name"] for tool in tools] == ["web.browser_navigate", "web.browser_type", "list_components"]
            assert urls == [
                ("http://officeassistant:7880/mcp", "web.browser_navigate"),
                ("http://officeassistant:7880/mcp", "web.browser_type"),
                ("http://officeassistant:7879/mcp", "list_components"),
            ]
            record = (await control.get("/record")).json()
            assert [call.get("status") for call in record["turns"][0]["mcp"]] == [None, "take_over", None]
            # A refusal is the rule's to script, not the mock failing
            assert (await control.get("/failures")).json()["failures"] == []

            urls.clear()
            called = (await control.post("/mcp", json={"name": "web.browser_snapshot", "server": web})).json()
            assert called["results"][0]["content"] == "Done."
            assert urls == [("http://officeassistant:7880/mcp", "web.browser_snapshot")]
            unknown = await control.post("/mcp", json={"name": "web.browser_snapshot", "server": "web"})
            assert unknown.status_code == 400


@pytest.mark.anyio
async def test_reports_officeassistant_mcp_not_given(make_settings, live_server):
    """As a real AI not given OfficeAssistant's server, its tools are not there."""

    state = state_for(make_settings(), call_mcp_tools)
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            rules = {"rules": [{"match": "look", "reply": "{mcp}", "mcp": [{"name": "web.browser_snapshot", "server": "officeassistant"}]}]}
            assert (await control.post("/rules", json=rules)).status_code == 202
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "look"})
            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                message = await next_event(stream, "message")
            finally:
                await stream.aclose()

            assert message["text"] == "web.browser_snapshot could not be called: NotGiven"
            record = (await control.get("/record")).json()
            assert record["turns"][0]["mcp"][0]["server"] == "officeassistant"
            failures = (await control.get("/failures")).json()["failures"]
            assert [failure["detail"] for failure in failures] == [
                "web.browser_snapshot could not be called: NotGiven: The officeassistant MCP server's address was not given"
            ]


def test_records_the_status_a_tool_answers():
    """A test checks the fixed status, such as take_over, never the words."""

    refused = mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="This is a password field.")],
        structuredContent={"status": "take_over", "message": "This is a password field."},
        isError=True,
    )
    call = McpCall("web.browser_type", {"ref": "e1"}, "officeassistant")
    assert called(call, refused) == {
        "name": "web.browser_type",
        "arguments": {"ref": "e1"},
        "content": "This is a password field.",
        "isError": True,
        "server": "officeassistant",
        "status": "take_over",
    }

    built = mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text="Built")])
    assert called(McpCall("build", {}), built) == {"name": "build", "arguments": {}, "content": "Built", "isError": False}


def test_records_each_file_a_tool_gives_by_its_digest():
    """A test checks the AI was given a file whole, by its size and SHA 256, never its bytes."""

    import base64
    import hashlib

    pdf = b"%PDF-1.7\n%order form\n"
    png = b"\x89PNG\r\n\x1a\nimage"
    given = mcp_types.CallToolResult(
        content=[
            mcp_types.TextContent(type="text", text="The file order-form.pdf the person gave."),
            mcp_types.EmbeddedResource(
                type="resource",
                resource=mcp_types.BlobResourceContents(
                    uri="officeassistant://examples/order-form.pdf",
                    mimeType="application/pdf",
                    blob=base64.b64encode(pdf).decode(),
                ),
            ),
            mcp_types.EmbeddedResource(
                type="resource",
                resource=mcp_types.TextResourceContents(
                    uri="officeassistant://examples/prices.csv", mimeType="text/csv", text="name,price\n"
                ),
            ),
            mcp_types.ImageContent(type="image", data=base64.b64encode(png).decode(), mimeType="image/png"),
        ],
        structuredContent={"status": "given"},
    )
    recorded = called(McpCall("examples.read", {"name": "order-form.pdf"}, "officeassistant"), given)
    assert recorded["status"] == "given"
    assert recorded["files"] == [
        {
            "type": "resource",
            "mimeType": "application/pdf",
            "size": len(pdf),
            "sha256": hashlib.sha256(pdf).hexdigest(),
            "uri": "officeassistant://examples/order-form.pdf",
        },
        {
            "type": "resource",
            "mimeType": "text/csv",
            "size": 11,
            "sha256": hashlib.sha256(b"name,price\n").hexdigest(),
            "uri": "officeassistant://examples/prices.csv",
        },
        {"type": "image", "mimeType": "image/png", "size": len(png), "sha256": hashlib.sha256(png).hexdigest()},
    ]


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
async def test_calls_tools_once_the_question_is_answered(make_settings, live_server):
    called = []

    async def runner(url, calls):
        called.extend(call.name for call in calls)
        return [{"name": call.name, "isError": False, "text": "ok"} for call in calls]

    state = state_for(make_settings())
    state.mcp_runner = runner
    rule = {
        "match": "ask me",
        "mcp": [{"name": "before"}],
        "question": {"text": "Finished?", "options": ["Done"]},
        "answeredMcp": [{"name": "after", "arguments": {}}],
        "reply": "Thank you.",
    }
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            assert (await control.post("/rules", json={"rules": [rule]})).status_code < 300
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "ask me"})
            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                question = await next_event(stream, "question")
                assert called == ["before"], "Nothing more until the person answers"
                await http.post(f"/api/sessions/{session}/answers", json={"id": question["id"], "answer": "Done"})
                await next_event(stream, "done")
            finally:
                await stream.aclose()
            assert called == ["before", "after"]
            turn = (await control.get("/record")).json()["turns"][0]
            assert [call["name"] for call in turn["mcp"]] == ["before", "after"]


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
async def test_control_writes_into_the_session_application(make_settings, live_server):
    settings = make_settings()
    state = state_for(settings)
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            created = await http.post("/api/sessions", json={"application": "my-application"})
            assert created.status_code == 201
            await control.post("/write", json={"files": [{"path": "newest.txt", "content": "newest"}]})
            assert (settings.work / "my-application" / "newest.txt").read_text() == "newest"

            await control.post(
                "/write", json={"application": "other", "files": [{"path": "named.txt", "content": "named"}]}
            )
            assert (settings.work / "other" / "named.txt").read_text() == "named"

            refused = await control.post("/write", json={"application": "../x", "files": []})
            assert refused.status_code == 400


@pytest.mark.anyio
async def test_reset_clears_the_mock(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            await control.post("/rules", json={"rules": [{"match": "x", "reply": "y"}]})
            session = await create_session(http)
            assert (await control.post("/reset")).status_code == 204
            assert (await control.get("/rules")).json() == {"rules": []}
            assert (await control.get("/record")).json() == {"turns": [], "signIns": [], "sessions": []}
            assert (await control.get("/failures")).json() == {"failures": []}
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


async def error_of(http: AsyncClient, session: str) -> dict:
    """Waits for the session's error event."""

    stream = event_stream(http, f"/api/sessions/{session}/events")
    try:
        return await next_event(stream, "error")
    finally:
        await stream.aclose()


@pytest.mark.anyio
async def test_a_rule_fails_the_turn_with_its_reason(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            rules = {"rules": [{"match": "too busy", "error": "busy", "reply": "unused {prompt}"}]}
            assert (await control.post("/rules", json=rules)).status_code == 202
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "too busy"})
            assert await error_of(http, session) == {"reason": "busy"}
            record = (await control.get("/record")).json()
            assert record["turns"][0]["error"] == "busy"
            assert record["turns"][0]["reply"] is None
            # Asked for by the rule, so not a failure of the mock
            assert (await control.get("/failures")).json() == {"failures": []}


@pytest.mark.anyio
async def test_control_refuses_an_error_that_is_not_a_reason(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_control_app(state)) as url:
        async with AsyncClient(base_url=url) as control:
            response = await control.post("/rules", json={"rules": [{"match": "x", "error": "It broke."}]})
            assert response.status_code == 400
            assert "error must be one of" in response.json()["detail"]


@pytest.mark.anyio
async def test_an_unanswered_question_fails_as_unanswered(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            rules = {"rules": [{"match": "ask", "question": {"text": "Which?", "timeoutSeconds": 0.2}}]}
            await control.post("/rules", json=rules)
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "ask"})
            assert await error_of(http, session) == {"reason": "unanswered"}
            record = (await control.get("/record")).json()
            assert record["turns"][0]["error"] == "unanswered"


@pytest.mark.anyio
async def test_an_internal_failure_fails_as_failed(make_settings, live_server):
    async def broken(url, calls):
        raise RuntimeError("no MCP")

    state = state_for(make_settings(), broken)
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            await control.post("/rules", json={"rules": [{"match": "build", "mcp": [{"name": "build"}]}]})
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "build"})
            assert await error_of(http, session) == {"reason": "failed"}
            record = (await control.get("/record")).json()
            assert record["turns"][0]["error"] == "failed"
            failures = (await control.get("/failures")).json()["failures"]
            assert [(failure["session"], failure["where"], failure["detail"]) for failure in failures] == [
                (session, "turn", "RuntimeError: no MCP")
            ]


@pytest.mark.anyio
async def test_a_message_while_signed_out_answers_409(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            await control.post("/ready", json={"ready": False})
            session = await create_session(http)
            response = await http.post(f"/api/sessions/{session}/messages", json={"text": "hello"})
            assert response.status_code == 409
            assert response.content == b""
            assert (await control.get("/record")).json()["turns"] == []
            assert (await control.get("/record")).json()["sessions"] == [session]
            assert (await http.delete(f"/api/sessions/{session}")).status_code == 204
            assert (await control.get("/record")).json()["sessions"] == []
            again = await http.delete(f"/api/sessions/{session}")
            assert again.status_code == 404
            assert again.content == b""

            await http.post("/api/signin")
            session = await create_session(http)
            assert (await http.post(f"/api/sessions/{session}/messages", json={"text": "hello"})).status_code == 202


@pytest.mark.anyio
async def test_refuses_a_request_from_a_web_page(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as url:
        async with AsyncClient(base_url=url) as http:
            origin = {"origin": "http://example.com"}
            for method, path, body in [
                ("GET", "/api/status", None),
                ("POST", "/api/signin", None),
                ("POST", "/api/model", {"model": "mock"}),
                ("POST", "/api/sessions", {"application": "default"}),
                ("POST", "/api/sessions/any/messages", {"text": "hello"}),
                ("GET", "/api/sessions/any/events", None),
                ("POST", "/api/sessions/any/answers", {"id": "q", "answer": "a"}),
                ("DELETE", "/api/sessions/any", None),
            ]:
                response = await http.request(method, path, json=body, headers=origin)
                assert response.status_code == 403, (method, path)
                assert response.content == b""
            assert state.sessions == {}
            assert state.sign_ins == []


@pytest.mark.anyio
async def test_errors_are_bare_statuses(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as url:
        async with AsyncClient(base_url=url) as http:
            session = await create_session(http)
            answers = [
                await http.post("/api/model", json={"model": "other"}),
                await http.post("/api/sessions", json={"application": "../bad"}),
                await http.post(f"/api/sessions/{session}/messages", json={}),
                await http.post(f"/api/sessions/{session}/messages", json={"text": "  "}),
                await http.post(f"/api/sessions/{session}/answers", json={"id": "q"}),
            ]
            assert [answer.status_code for answer in answers] == [400] * 5

            answers = [
                await http.post("/api/sessions/unknown/messages", json={"text": "hello"}),
                await http.get("/api/sessions/unknown/events"),
                await http.post("/api/sessions/unknown/answers", json={"id": "q", "answer": "a"}),
                await http.post(f"/api/sessions/{session}/answers", json={"id": "q", "answer": "a"}),
            ]
            assert [answer.status_code for answer in answers] == [404] * 4

            answers = [
                await http.post("/api/sessions", content="application=default",
                                headers={"content-type": "application/x-www-form-urlencoded"}),
                await http.post(f"/api/sessions/{session}/messages", content="{not json",
                                headers={"content-type": "application/json"}),
            ]
            assert [answer.status_code for answer in answers] == [415] * 2

            for answer in answers:
                assert answer.content == b""
            bad = await http.post("/api/model", json={"model": "other"})
            assert bad.content == b""
            missing = await http.get("/api/sessions/unknown/events")
            assert missing.content == b""


@pytest.mark.anyio
async def test_reports_an_mcp_tool_it_could_not_call(make_settings, live_server):
    """OfficeBuild could not be reached, so the test learns at once, with why."""

    # Nothing listens on port 1, as OfficeBuild while it starts
    state = state_for(replace(make_settings(), mcp_url="http://127.0.0.1:1/mcp"), call_mcp_tools)
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            rules = {"rules": [{"match": "build", "reply": "Done. {mcp}", "mcp": [{"name": "build"}]}]}
            assert (await control.post("/rules", json=rules)).status_code == 202
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "build"})
            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                message = await next_event(stream, "message", timeout=10)
            finally:
                await stream.aclose()

            # Not hidden in a group of errors
            assert message["text"] == "Done. build could not be called: ConnectError"
            failures = (await control.get("/failures")).json()["failures"]
            assert len(failures) == 1
            assert failures[0]["session"] == session
            assert failures[0]["where"] == "mcp"
            assert failures[0]["detail"].startswith("build could not be called: ConnectError")


@pytest.mark.anyio
async def test_reports_a_file_it_could_not_write(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_app(state)) as ai_url, live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=ai_url) as http, AsyncClient(base_url=control_url) as control:
            rules = {"rules": [{"match": "write", "reply": "Written.", "writeFiles": [{"path": "../outside.txt", "content": "no"}]}]}
            assert (await control.post("/rules", json=rules)).status_code == 202
            session = await create_session(http)
            await http.post(f"/api/sessions/{session}/messages", json={"text": "write"})
            stream = event_stream(http, f"/api/sessions/{session}/events")
            try:
                await next_event(stream, "done")
            finally:
                await stream.aclose()
            failures = (await control.get("/failures")).json()["failures"]
            assert [(failure["where"], failure["detail"]) for failure in failures] == [
                ("writeFiles", "../outside.txt: That path is outside the application.")
            ]


@pytest.mark.anyio
async def test_record_is_restored(make_settings, live_server):
    state = state_for(make_settings())
    with live_server(create_control_app(state)) as control_url:
        async with AsyncClient(base_url=control_url) as control:
            saved = {"turns": [{"rule": "made", "text": "Build it"}], "signIns": ["2026-12-21T00:00:00Z"],
                     "failures": [{"where": "turn"}]}
            assert (await control.post("/record", json=saved)).status_code == 204
            record = (await control.get("/record")).json()
            assert record["turns"] == saved["turns"]
            assert record["signIns"] == saved["signIns"]
            assert (await control.get("/failures")).json() == {"failures": saved["failures"]}
            assert (await control.post("/record", json=[])).status_code == 400

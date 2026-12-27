"""One conversation with the person, answered by the mock's rules."""

from __future__ import annotations

import asyncio
from typing import Any

from .events import EventBus
from .files import write_files
from .mcp import describe_error, describe_results
from .questions import QuestionCancelled, QuestionRegistry
from .rules import McpCall, Rule, render


class SessionClosed(Exception):
    """Raised when a message arrives after the session ended."""


class Session:
    """A conversation, with its events and its rule matching."""

    def __init__(self, session_id: str, application: str, state: Any) -> None:
        self.id = session_id
        self.application = application
        self.state = state
        self.folder = state.settings.work / application
        self.events = EventBus()
        self.questions = QuestionRegistry(self.events)
        self._inbox: asyncio.Queue[str | None] = asyncio.Queue()
        self._runner: asyncio.Task[None] | None = None
        self._closed = False

    async def start(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._runner = asyncio.create_task(self._run())

    async def send(self, text: str) -> None:
        if self._closed:
            raise SessionClosed()
        await self._inbox.put(text)

    async def delete(self) -> None:
        if self._closed:
            return
        self._closed = True
        await self._inbox.put(None)
        runner = self._runner
        self._runner = None
        if runner is not None and not runner.done():
            runner.cancel()
            try:
                await runner
            except (asyncio.CancelledError, Exception):
                pass
        self.questions.cancel_all()
        self.events.close()

    async def _run(self) -> None:
        try:
            while True:
                text = await self._inbox.get()
                if text is None:
                    return
                await self._turn(text)
        finally:
            self._closed = True

    async def _turn(self, text: str) -> None:
        rule = next((rule for rule in list(self.state.rules) if rule.matches(text)), None)
        answer: str | None = None
        record: dict[str, Any] = {
            "session": self.id,
            "text": text,
            "at": self.state.now(),
            "rule": rule.name if rule else "default",
            "reply": None,
            "error": None,
            "files": [],
            "mcp": [],
        }
        try:
            if rule is not None and rule.delay_seconds:
                await asyncio.sleep(rule.delay_seconds)

            if rule is not None and rule.write_files:
                record["files"] = write_files(self.folder, rule.write_files)
                for written in record["files"]:
                    if "error" in written:
                        self.state.add_failure(self.id, "writeFiles", f"{written['path']}: {written['error']}")

            if rule is not None:
                await self._call(rule.mcp, record)

            if rule is not None and rule.question is not None:
                asked = rule.question
                try:
                    answer = await asyncio.wait_for(
                        self.questions.ask(asked.text, asked.options),
                        timeout=asked.timeout_seconds,
                    )
                except (asyncio.TimeoutError, QuestionCancelled):
                    self._fail(record, "unanswered")
                    return
                await self._call(rule.answered_mcp, record)

            if rule is not None and rule.error is not None:
                self._fail(record, rule.error)
                return

            mcp = describe_results(record["mcp"])

            template = rule.reply if rule is not None and rule.reply is not None else "Mock AI received: {prompt}"
            reply = render(template, text, answer, mcp)
            record["reply"] = reply
            if answer is not None:
                record["answer"] = answer
            self.events.emit("message", {"text": reply})
            self.events.emit("done", {"text": reply})
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.state.add_failure(self.id, "turn", describe_error(error))
            self._fail(record, "failed")
        finally:
            self.state.add_record(record)

    async def _call(self, calls: list[McpCall], record: dict[str, Any]) -> None:
        """Calls MCP tools, in order, keeping what each answered in the turn's record.

        Each is told as it is called, as a real AI does, so OfficeAssistant sees
        each tool start in its turn, such as run once built.
        """

        for call in calls:
            self.events.emit("tool", {"name": call.name, "state": "started"})
            url = self.state.settings.mcp_url_of(call.server)
            for called in await self.state.mcp_runner(url, [call]):
                record["mcp"].append(called)
                if "error" in called:
                    detail = called.get("detail", called["error"])
                    self.state.add_failure(self.id, "mcp", f"{called['name']} could not be called: {detail}")

    def _fail(self, record: dict[str, Any], reason: str) -> None:
        """Ends the turn with one of the interface's fixed reasons."""

        record["error"] = reason
        self.events.emit("error", {"reason": reason})


def find_rule(rules: list[Rule], text: str) -> Rule | None:
    """Finds the first rule answering the prompt."""

    return next((rule for rule in rules if rule.matches(text)), None)

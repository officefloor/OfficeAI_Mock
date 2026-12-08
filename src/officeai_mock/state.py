"""State shared by the mock's AI interface and its control port."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from .mcp import call_mcp_tools
from .rules import McpCall, Rule
from .session import Session
from .settings import Settings

LOGGER = logging.getLogger(__name__)

McpRunner = Callable[[str | None, list[McpCall]], Awaitable[list[dict[str, Any]]]]


class MockState:
    """Rules, records and sessions of the mock."""

    def __init__(self, settings: Settings, mcp_runner: McpRunner | None = None) -> None:
        self.settings = settings
        self.ready = True
        self.rules: list[Rule] = []
        self.records: list[dict[str, Any]] = []
        self.sign_ins: list[str] = []
        self.failures: list[dict[str, Any]] = []
        self.sessions: dict[str, Session] = {}
        self.mcp_runner: McpRunner = mcp_runner or call_mcp_tools

    def now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def set_rules(self, rules: list[Rule]) -> None:
        self.rules = rules

    def set_ready(self, ready: bool) -> None:
        self.ready = ready

    def sign_in(self) -> None:
        self.ready = True
        self.sign_ins.append(self.now())

    def add_record(self, record: dict[str, Any]) -> None:
        self.records.append(record)

    def add_failure(self, session: str | None, where: str, detail: str) -> None:
        """Keeps what the mock failed to do, for the test to read straight away.

        A failure the rules ask for, such as an error reason or a failing build,
        is not one: this is the mock not doing what it was told.
        """

        self.failures.append({"at": self.now(), "session": session, "where": where, "detail": detail})
        LOGGER.warning("Mock failed in %s: %s", where, detail)

    async def create_session(self, application: str) -> Session:
        session = Session(uuid.uuid4().hex, application, self)
        await session.start()
        self.sessions[session.id] = session
        return session

    def get_session(self, session_id: str) -> Session | None:
        return self.sessions.get(session_id)

    async def remove_session(self, session_id: str) -> bool:
        """Ends a session, answering whether there was one."""

        session = self.sessions.pop(session_id, None)
        if session is None:
            return False
        await session.delete()
        return True

    async def close(self) -> None:
        for session in list(self.sessions.values()):
            await session.delete()
        self.sessions.clear()

    async def reset(self) -> None:
        await self.close()
        self.rules = []
        self.records = []
        self.sign_ins = []
        self.failures = []
        self.ready = True

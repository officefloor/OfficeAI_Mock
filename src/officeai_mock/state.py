"""State shared by the mock's AI interface and its control port."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from .mcp import call_mcp_tools
from .rules import McpCall, Rule
from .session import Session
from .settings import Settings

McpRunner = Callable[[str, list[McpCall]], Awaitable[list[dict[str, Any]]]]


class MockState:
    """Rules, records and sessions of the mock."""

    def __init__(self, settings: Settings, mcp_runner: McpRunner | None = None) -> None:
        self.settings = settings
        self.ready = True
        self.rules: list[Rule] = []
        self.records: list[dict[str, Any]] = []
        self.sign_ins: list[str] = []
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
        self.ready = True

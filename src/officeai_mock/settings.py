"""Settings of the mock AI image, read from the environment."""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from pathlib import Path

from .rules import OFFICEASSISTANT

DEFAULT_WORK = "/work"
DEFAULT_MCP_URL = "http://officeassistant:7879/mcp"
DEFAULT_NAME = "Mock AI"

# A plain test picture, so OfficeAssistant has one to show.
AGENT_IMAGE = "data:image/svg+xml;base64," + base64.b64encode(
    (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<rect width="64" height="64" rx="16" fill="#6b7280"/>'
        '<path d="M18 34l10 10 18-24" fill="none" stroke="#fff" stroke-width="6" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        "</svg>"
    ).encode("utf-8")
).decode("ascii")


@dataclass(frozen=True)
class Settings:
    """What the mock server needs to run."""

    home: Path
    work: Path
    mcp_url: str
    name: str
    assistant_mcp_url: str | None = None
    """OfficeAssistant's own MCP server, with the web window's tools, if given."""

    def mcp_url_of(self, server: str) -> str | None:
        """The address of the MCP server a call goes to, or None when not given."""

        return self.assistant_mcp_url if server == OFFICEASSISTANT else self.mcp_url

    @classmethod
    def from_environment(cls) -> "Settings":
        return cls(
            home=Path(os.environ.get("HOME") or Path.home()),
            work=Path(os.environ.get("OFFICEASSISTANT_WORK") or DEFAULT_WORK),
            mcp_url=os.environ.get("OFFICEBUILD_MCP_URL", DEFAULT_MCP_URL),
            name=os.environ.get("OFFICEASSISTANT_AI_NAME", DEFAULT_NAME),
            # As a real AI, carrying on without the web window when not given
            assistant_mcp_url=os.environ.get("OFFICEASSISTANT_MCP_URL") or None,
        )

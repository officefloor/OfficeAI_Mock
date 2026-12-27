"""The responses the mock is told to give."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

MODES = ("contains", "exact", "regex")

REASONS = (
    "signed_out",
    "billing",
    "busy",
    "too_many_steps",
    "not_understood",
    "unanswered",
    "tools_unavailable",
    "failed",
)
"""The reasons a turn may fail, as the AI interface fixes them."""

OFFICEBUILD = "officebuild"
OFFICEASSISTANT = "officeassistant"
SERVERS = (OFFICEBUILD, OFFICEASSISTANT)
"""The MCP servers a call can go to: OfficeBuild's, for building the
application and its window, and OfficeAssistant's own, for the web window."""


MAX_DELAY_SECONDS = 900
"""Longest a rule waits before answering, longer than OfficeAssistant waits on a silent AI."""

@dataclass(frozen=True)
class FileWrite:
    path: str
    # None deletes the file
    content: str | None


@dataclass(frozen=True)
class McpCall:
    name: str
    arguments: dict[str, Any]
    server: str = OFFICEBUILD


@dataclass(frozen=True)
class Question:
    text: str
    options: list[str]
    timeout_seconds: float = 60


@dataclass(frozen=True)
class Rule:
    name: str
    match: str
    mode: str = "contains"
    reply: str | None = None
    delay_seconds: float = 0
    write_files: list[FileWrite] = field(default_factory=list)
    mcp: list[McpCall] = field(default_factory=list)
    error: str | None = None
    question: Question | None = None
    # Called once the person answers the question
    answered_mcp: list[McpCall] = field(default_factory=list)

    def matches(self, text: str) -> bool:
        """Whether the rule answers this prompt."""

        if self.mode == "exact":
            return text == self.match
        if self.mode == "regex":
            return re.search(self.match, text, re.IGNORECASE) is not None
        return self.match.lower() in text.lower()

    def to_dict(self) -> dict[str, Any]:
        """Reads back the rule, for the control API."""

        value: dict[str, Any] = {
            "name": self.name,
            "match": self.match,
            "mode": self.mode,
        }
        if self.reply is not None:
            value["reply"] = self.reply
        if self.delay_seconds:
            value["delaySeconds"] = self.delay_seconds
        if self.write_files:
            value["writeFiles"] = [
                {"path": write.path, "delete": True} if write.content is None
                else {"path": write.path, "content": write.content}
                for write in self.write_files
            ]
        if self.mcp:
            value["mcp"] = [call_to_dict(call) for call in self.mcp]
        if self.error is not None:
            value["error"] = self.error
        if self.question is not None:
            value["question"] = {
                "text": self.question.text,
                "options": self.question.options,
                "timeoutSeconds": self.question.timeout_seconds,
            }
        if self.answered_mcp:
            value["answeredMcp"] = [call_to_dict(call) for call in self.answered_mcp]
        return value


def parse_rules(value: Any) -> list[Rule]:
    """Reads the rules from the control API."""

    if not isinstance(value, list):
        raise ValueError("rules must be a list")
    return [parse_rule(rule) for rule in value]


def parse_rule(value: Any) -> Rule:
    """Reads one rule."""

    if not isinstance(value, dict):
        raise ValueError("Each rule must be an object")
    match = value.get("match")
    if not isinstance(match, str) or not match:
        raise ValueError("Each rule needs match text")
    mode = str(value.get("mode", "contains")).lower()
    if mode not in MODES:
        raise ValueError("mode must be contains, exact or regex")
    if mode == "regex":
        try:
            re.compile(match)
        except re.error:
            raise ValueError("match is not a valid regular expression") from None

    reply = value.get("reply")
    if reply is not None and not isinstance(reply, str):
        raise ValueError("reply must be text")
    error = value.get("error")
    if error is not None and error not in REASONS:
        raise ValueError("error must be one of " + ", ".join(REASONS))
    delay = float(value.get("delaySeconds", 0))
    if delay < 0 or delay > MAX_DELAY_SECONDS:
        raise ValueError(f"delaySeconds must be between 0 and {MAX_DELAY_SECONDS}")

    writes: list[FileWrite] = []
    for write in value.get("writeFiles", []) or []:
        if not isinstance(write, dict) or not isinstance(write.get("path"), str):
            raise ValueError("Each written file needs path and content text")
        if write.get("delete") is True:
            writes.append(FileWrite(write["path"], None))
            continue
        if not isinstance(write.get("content"), str):
            raise ValueError("Each written file needs path and content text")
        writes.append(FileWrite(write["path"], write["content"]))

    calls = [parse_call(call) for call in value.get("mcp", []) or []]

    question = None
    if value.get("question") is not None:
        asked = value["question"]
        if not isinstance(asked, dict) or not isinstance(asked.get("text"), str) or not asked["text"]:
            raise ValueError("A question needs text")
        options = asked.get("options", [])
        if not isinstance(options, list) or any(not isinstance(option, str) for option in options):
            raise ValueError("Question options must be text")
        timeout = float(asked.get("timeoutSeconds", 60))
        if timeout <= 0 or timeout > 600:
            raise ValueError("Question timeoutSeconds must be between 0 and 600")
        question = Question(asked["text"], options, timeout)

    answered = [parse_call(call) for call in value.get("answeredMcp", []) or []]
    if answered and question is None:
        raise ValueError("answeredMcp needs a question to be answered")

    name = str(value.get("name") or match)
    return Rule(name, match, mode, reply, delay, writes, calls, error, question, answered)


def parse_call(value: Any) -> McpCall:
    """Reads one MCP call, going to OfficeBuild's server unless another is named."""

    if not isinstance(value, dict) or not isinstance(value.get("name"), str) or not value["name"]:
        raise ValueError("Each MCP call needs a name")
    arguments = value.get("arguments", {})
    if not isinstance(arguments, dict):
        raise ValueError("MCP call arguments must be an object")
    server = value.get("server", OFFICEBUILD)
    if server not in SERVERS:
        raise ValueError("MCP call server must be one of " + ", ".join(SERVERS))
    return McpCall(value["name"], arguments, server)


def call_to_dict(call: McpCall) -> dict[str, Any]:
    """Reads back an MCP call, naming its server only when not OfficeBuild's."""

    value: dict[str, Any] = {"name": call.name, "arguments": call.arguments}
    if call.server != OFFICEBUILD:
        value["server"] = call.server
    return value


def render(template: str, prompt: str, answer: str | None = None, mcp: str | None = None) -> str:
    """Puts the prompt, the answer and what the MCP tools answered into the reply."""

    return (
        template.replace("{prompt}", prompt)
        .replace("{answer}", answer or "")
        .replace("{mcp}", mcp or "")
    )

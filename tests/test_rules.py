"""Tests the rules and file writing."""

from __future__ import annotations

import pytest

from officeai_mock.files import safe_path, write_files
from officeai_mock.rules import REASONS, FileWrite, McpCall, parse_rule, parse_rules, render


def test_matches_by_contains_exact_and_regex():
    contains, exact, regex = parse_rules(
        [
            {"match": "hello"},
            {"match": "Make a page", "mode": "exact"},
            {"match": r"book\s+a\s+time", "mode": "regex"},
        ]
    )

    assert contains.matches("Well hello there")
    assert not exact.matches("make a page")
    assert exact.matches("Make a page")
    assert regex.matches("I need to book a time")


def test_renders_the_prompt_and_answer():
    assert render("You said {prompt}. You chose {answer}.", "hello", "Blue") == "You said hello. You chose Blue."


def test_renders_what_the_mcp_tools_answered():
    assert render("Done. {mcp}", "build it", mcp="Built shop") == "Done. Built shop"
    assert render("{mcp}", "build it") == ""


def test_refuses_a_bad_rule():
    with pytest.raises(ValueError):
        parse_rules([{"match": "x", "mode": "unknown"}])
    with pytest.raises(ValueError):
        parse_rules([{"match": "x", "writeFiles": [{"path": "a"}]}])
    with pytest.raises(ValueError):
        parse_rules([{"match": "x", "question": {"options": ["a"]}}])


def test_accepts_each_reason_as_error():
    for reason in REASONS:
        rule = parse_rule({"match": "x", "error": reason})
        assert rule.error == reason
        assert rule.to_dict()["error"] == reason


@pytest.mark.parametrize("error", ["The build failed.", "BUSY", "", 1, {"reason": "busy"}])
def test_refuses_an_error_that_is_not_a_reason(error):
    with pytest.raises(ValueError):
        parse_rule({"match": "x", "error": error})


def test_writes_files_and_stays_in_the_application(tmp_path):
    results = write_files(
        tmp_path,
        [
            FileWrite("nested/page.html", "<h1>Page</h1>"),
            FileWrite("../outside.txt", "no"),
        ],
    )

    assert results[0] == {"path": "nested/page.html", "written": True}
    assert (tmp_path / "nested" / "page.html").read_text() == "<h1>Page</h1>"
    assert results[1]["error"]
    assert safe_path(tmp_path, "/etc/passwd") is None


def test_deletes_a_file_and_stays_in_the_application(tmp_path):
    (tmp_path / "gone.sql").write_text("SELECT 1;")
    rule = parse_rule({"match": "x", "writeFiles": [{"path": "gone.sql", "delete": True}, {"path": "../outside.sql", "delete": True}]})
    assert rule.to_dict()["writeFiles"][0] == {"path": "gone.sql", "delete": True}

    results = write_files(tmp_path, rule.write_files)

    assert results[0] == {"path": "gone.sql", "deleted": True}
    assert not (tmp_path / "gone.sql").exists()
    assert results[1]["error"]


def test_waits_longer_than_a_silent_ai_is_waited_for():
    assert parse_rule({"match": "x", "delaySeconds": 330}).delay_seconds == 330
    with pytest.raises(ValueError):
        parse_rule({"match": "x", "delaySeconds": 901})


CHANGE = "2026-12-05T10-15-00Z"
"""A change, named as OfficeAssistant names it."""

RELEASE_STAGES = {
    "tests": f"Release the change {CHANGE}: the tests stage. Write black box tests for the change in `tests`,"
    " from what the person asked for and what they did while trying it, so at least one fails without the change,"
    " as At the release in AGENTS.md says. If the change only alters how the application looks or its"
    f" configuration, write `changes/{CHANGE}/tests.json` instead. Then use check, with quality false, until it"
    " passes, as the quality of the code is checked once the change is made again cleanly.",
    "clean code": f"Release the change {CHANGE}: the clean code stage. Make the change again cleanly from"
    f" `.release/prototype.diff`, never changing `tests`, and write `changes/{CHANGE}/release.json`, as At the"
    " release in AGENTS.md says. Then use check until it passes.",
    "security": f"Release the change {CHANGE}: the security stage. Attack the running application as a person"
    " trying to break in would: every endpoint signed out, and as a seed user of each role, and read the code. Fix"
    f" every issue found, each with a test repeating its attack, and write `changes/{CHANGE}/security.json`, as At"
    " the release in AGENTS.md says. Never change or remove a test already there. Then use check until it passes.",
}
"""Each stage's instruction, as OfficeAssistant's Release words it."""


def test_scripts_each_release_stage():
    rules = parse_rules(
        [{"name": stage, "match": f"the {stage} stage"} for stage in RELEASE_STAGES]
    )

    for stage, instruction in RELEASE_STAGES.items():
        assert [rule.name for rule in rules if rule.matches(instruction)] == [stage]


FOLLOW_UP = (
    f"Release the change {CHANGE}: the security stage's follow up. Fix only these findings, without looking for"
    " more:\nhigh: Orders were open to all. (GET /api/orders)\nThen mark each of your own fixed in"
    f" `changes/{CHANGE}/security.json`, naming the test that repeats its attack, and use check until it passes."
    " Never change or remove a test already there."
)
"""The security stage's one follow up, as OfficeAssistant's Release words it."""


def test_scripts_the_security_follow_up_before_the_stage():
    follow_up, security = parse_rules(
        [
            {"name": "follow up", "match": "the security stage's follow up"},
            {"name": "security", "match": "the security stage"},
        ]
    )

    assert follow_up.matches(FOLLOW_UP)
    assert not follow_up.matches(RELEASE_STAGES["security"])
    # The stage's words are in the follow up too, so its rule comes first
    assert security.matches(FOLLOW_UP)


def test_scripts_a_try_after_one_failed():
    retry, first = parse_rules(
        [
            {"name": "retry", "match": "the tests stage.*The last try failed: check_failed", "mode": "regex"},
            {"name": "first", "match": "the tests stage"},
        ]
    )
    instruction = RELEASE_STAGES["tests"]
    again = instruction + " The last try failed: check_failed, check did not pass."

    assert not retry.matches(instruction)
    assert first.matches(instruction)
    assert retry.matches(again)


def test_mcp_calls_go_to_officebuild_unless_another_server_is_named():
    rule = parse_rule(
        {
            "match": "read my site",
            "mcp": [
                {"name": "build"},
                {"name": "web.browser_navigate", "arguments": {"url": "https://example.com"}, "server": "officeassistant"},
            ],
        }
    )

    assert rule.mcp == [
        McpCall("build", {}),
        McpCall("web.browser_navigate", {"url": "https://example.com"}, "officeassistant"),
    ]
    # Read back as given, naming the server only when not OfficeBuild's
    assert rule.to_dict()["mcp"] == [
        {"name": "build", "arguments": {}},
        {"name": "web.browser_navigate", "arguments": {"url": "https://example.com"}, "server": "officeassistant"},
    ]


def test_rejects_an_unknown_mcp_server():
    with pytest.raises(ValueError, match="officebuild, officeassistant"):
        parse_rule({"match": "x", "mcp": [{"name": "web.browser_snapshot", "server": "web"}]})


def test_tools_called_once_answered_need_a_question():
    asked = {"match": "x", "question": {"text": "Finished?"}, "answeredMcp": [{"name": "web.take_back", "server": "officeassistant"}]}
    [rule] = parse_rules([asked])
    assert rule.to_dict()["answeredMcp"] == [{"name": "web.take_back", "arguments": {}, "server": "officeassistant"}]
    with pytest.raises(ValueError):
        parse_rules([{"match": "x", "answeredMcp": [{"name": "web.take_back"}]}])

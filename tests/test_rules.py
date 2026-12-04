"""Tests the rules and file writing."""

from __future__ import annotations

import pytest

from officeai_mock.files import safe_path, write_files
from officeai_mock.rules import REASONS, FileWrite, parse_rule, parse_rules, render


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

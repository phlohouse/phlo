"""phlo writes and reads ``NAME=value`` files by one set of rules."""

from __future__ import annotations

import subprocess

import pytest

from phlo.config.dotenv import edit_dotenv, parse_dotenv, text_of, value_of
from phlo.plugins.compose.env import render_env

AWKWARD = [
    "",
    "plain",
    "a$b${HOME}c",
    "ab #c",
    "a#b",
    '"half',
    "'half",
    '"quoted"',
    "'quoted'",
    " lead and trail ",
    "it's",
    'it\'s "both" $HOME #x',
    "back\\slash",
    "ends with \\",
    "C:\\new",
    "a=b==",
    "café \u65e5\u672c",
    "`tick`",
]


@pytest.mark.parametrize("value", AWKWARD)
def test_a_written_value_is_read_back(value: str) -> None:
    text = edit_dotenv("", {"NAME": value, "NEXT": "1"})
    assert parse_dotenv(text) == {"NAME": value, "NEXT": "1"}
    assert text == f"NAME={text_of(value)}\nNEXT=1\n"
    raw = parse_dotenv(text, as_written=True)
    assert parse_dotenv(f"NAME={raw['NAME']}\n")["NAME"] == value


# A shell and Compose differ about the rest, in quotes and backslashes.
SAME_IN_A_SHELL = [value for value in AWKWARD if not set(value) & {"`", "\\"}]


@pytest.mark.parametrize("value", SAME_IN_A_SHELL)
def test_a_shell_reads_the_same_value(value: str) -> None:
    script = f'NAME={text_of(value)}\nprintf %s "$NAME"\n'
    done = subprocess.run(["sh", "-c", script], capture_output=True, check=True)
    assert done.stdout.decode() == value


def test_hand_written_files() -> None:
    text = (
        "\ufeffexport FIRST=1\r\n# comment\nTWO='2' # why\n  THREE = three # because\n"
        'not a setting\nexported=4\nFIVE="a\\"b\\$c"\n'
    )
    assert parse_dotenv(text) == {
        "FIRST": "1",
        "TWO": "2",
        "THREE": "three",
        "exported": "4",
        "FIVE": 'a"b$c',
    }


def test_an_edit_keeps_comments_and_untouched_lines() -> None:
    text = "# Header\n\n# About A\nA='one' # mine\nB=2\nnot a setting\nC=3\nA=4\n"
    assert edit_dotenv(text, {"A": "4", "B": "two words", "D": "new"}) == (
        "# Header\n\n# About A\nB='two words'\nnot a setting\nA=4\nD=new\n"
    )


def test_settings_from_phlo_yaml_survive_the_generated_file() -> None:
    values = {"PLAIN": "x", "HASH": "a #b", "SPACE": " x ", "FLAG": True, "LIST": ["a", "b"]}
    text = render_env(
        [],
        env_overrides=values,
        include_secrets=False,
        include_non_secrets=True,
        existing_values=None,
        header_lines=[],
    )
    assert parse_dotenv(text) == {
        "PLAIN": "x",
        "HASH": "a #b",
        "SPACE": " x ",
        "FLAG": "true",
        "LIST": '["a", "b"]',
    }


def test_value_of_handles_escaped_single_quotes_unclosed_quotes_and_trailing_spaces() -> None:
    assert value_of(r"'it\'s'") == "it's"
    assert value_of("'unclosed # keep") == "'unclosed # keep"
    assert value_of('"unclosed # keep') == '"unclosed # keep'
    assert value_of("hello   ") == "hello"

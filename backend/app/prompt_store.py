"""Reads/writes the agent's system prompt template from disk.

Deliberately NOT cached in memory: the file is tiny, and reading it fresh on
every chat turn means an edit made through the Developer Resources UI takes
effect on the very next message, with no backend restart needed.
"""
from __future__ import annotations

import os

_PROMPTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")
_PROMPT_PATH = os.path.join(_PROMPTS_DIR, "system_prompt.txt")
_BACKUP_PATH = os.path.join(_PROMPTS_DIR, "system_prompt.backup.txt")

# Dummy values used to sanity-check a template actually formats before it's
# saved — catches a stray "{typo}" placeholder immediately in the UI instead
# of it silently breaking every chat turn until someone notices.
_PLACEHOLDER_CHECK_VALUES = {
    "account_id": "ACCT-000",
    "account_name": "Example Co",
    "plan": "Enterprise",
    "snapshot_time": "2026-01-01T00:00:00+05:30",
}


def get_prompt_template() -> str:
    with open(_PROMPT_PATH, encoding="utf-8") as f:
        return f.read()


def validate_template(text: str) -> str | None:
    """Returns an error message if the template won't format cleanly with
    the placeholders the agent actually supplies, else None."""
    try:
        text.format(**_PLACEHOLDER_CHECK_VALUES)
    except (KeyError, IndexError, ValueError) as exc:
        return f"Invalid prompt template: unrecognized placeholder {exc}."
    return None


def set_prompt_template(text: str) -> None:
    error = validate_template(text)
    if error:
        raise ValueError(error)
    if os.path.exists(_PROMPT_PATH):
        with open(_PROMPT_PATH, encoding="utf-8") as f:
            previous = f.read()
        with open(_BACKUP_PATH, "w", encoding="utf-8") as f:
            f.write(previous)
    with open(_PROMPT_PATH, "w", encoding="utf-8") as f:
        f.write(text)

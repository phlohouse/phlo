"""Deletes old questions and answers, also when nobody asks anything new."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from phlo.ai_functions.answers import AnswerStore
from phlo.asks import AskStore
from phlo.assistant import AssistantNotReady, assistant_settings

from phlo_api.api.operation_controls import project_root

logger = logging.getLogger(__name__)
_EVERY = 3600


async def keep_tidy() -> None:
    """Delete what is older than ``assistant.keep_days``, now and once an hour."""
    while True:
        try:
            await asyncio.to_thread(tidy, project_root())
        # reason: the next hour is another chance, and the API works without this.
        except Exception:
            logger.exception("assistant_tidy_failed")
        await asyncio.sleep(_EVERY)


def tidy(root: Path) -> None:
    """Delete what is older than the project keeps it, whether or not Ask phlo is on."""
    try:
        keep_days = assistant_settings(root).keep_days
    except AssistantNotReady:
        # The file cannot be read now, so how long to keep things is not known.
        return
    AskStore(root).tidy(keep_days)
    AnswerStore(root, model="", question="").tidy(keep_days)


__all__ = ["keep_tidy", "tidy"]

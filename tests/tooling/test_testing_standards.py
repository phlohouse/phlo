"""Keep the root test session from writing phlo logs into the checkout."""

from __future__ import annotations

import logging


def test_the_tests_do_not_log_to_the_checkout() -> None:
    """phlo takes the checkout for the project, whose ``.phlo/logs`` belong to its developer."""
    files = [
        handler.baseFilename
        for handler in logging.getLogger().handlers
        if isinstance(handler, logging.FileHandler) and hasattr(handler, "_phlo_handler")
    ]
    assert files == []

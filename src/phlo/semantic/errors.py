"""Errors of the semantic layer; their messages are safe to show a person."""

from __future__ import annotations


class SemanticError(ValueError):
    """Base error of the semantic layer."""


class SemanticDefinitionError(SemanticError):
    """A ``semantic/`` definition is invalid."""


class SemanticQueryError(SemanticError):
    """A semantic query is invalid; the message says how to fix it."""

"""Links to the published phlo documentation.

Messages that point people at a guide must link the published site, not a
path in the source repository, which a PyPI install does not contain. Pages
are named by their path under ``docs/`` without ``.md``.
"""

from __future__ import annotations

DOCS_BASE_URL = "https://phlohouse.github.io/phlo/docs"


def docs_url(page: str, anchor: str | None = None) -> str:
    """Return the published URL of ``docs/<page>.md``, optionally at ``anchor``.

    >>> docs_url("guides/secure-the-stack")
    'https://phlohouse.github.io/phlo/docs/guides/secure-the-stack'
    """
    url = f"{DOCS_BASE_URL}/{page.strip('/').removesuffix('.md')}"
    return f"{url}#{anchor}" if anchor else url

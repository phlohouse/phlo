"""How a page follows a command that the helper runs."""

from __future__ import annotations

#: Set to 1, a ``--json`` run says on stderr how it goes while it works, instead
#: of in the ``warnings`` of its result. A page follows a job by these lines.
JSON_LINES_ENV = "PHLO_JSON_LINES"

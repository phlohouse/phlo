"""Reports: pages of words, charts and tables, built from the project's own tables.

A report is ``domains/<domain>/reports/<name>.md``. ``<name>.yml`` beside it says who may
open it, and when it is built. Each report is an asset, so it runs on the
project's orchestrator, and every version that was built is kept.
"""

from __future__ import annotations

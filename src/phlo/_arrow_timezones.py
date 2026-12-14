"""Keep pyarrow converting timezone-aware datetimes to UTC.

Pandera sets ``PYARROW_IGNORE_TIMEZONE=1`` for every process that imports
it, whether or not PySpark is installed. pyarrow then stores an aware
datetime built from Python values (``pa.array``, ``Table.from_pylist``) at
its local wall-clock time as if that were UTC, shifting it by its offset:
12:00+02:00 is stored as 12:00 UTC instead of 10:00 UTC.

pyarrow treats any non-empty value as true, including ``"0"``, so the
variable is kept empty. An empty value also stops Pandera setting it when it
is imported later. PySpark needs the setting, so it is left alone where
PySpark is installed.
"""

from __future__ import annotations

import os
from importlib.util import find_spec

VARIABLE = "PYARROW_IGNORE_TIMEZONE"


def keep_arrow_timezones() -> None:
    """Clear pyarrow's ignore-timezone switch unless PySpark is installed."""
    if os.environ.get(VARIABLE) == "":
        return
    if find_spec("pyspark") is not None:
        return
    os.environ[VARIABLE] = ""

"""Try a changed model on a private copy of the lakehouse (``phlo try``).

A try makes two copies of the live tables: one it never writes, which is what
"before" means, and one it builds the model and everything downstream on. The
two are then compared. Every step goes through a capability (lakehouse copies,
query catalogues per ref, private runs), so this package names no engine, table
store or orchestrator, and refuses when a selected one offers no such thing.
"""

from phlo.tries.compare import TableComparison, compare_table, sample_table
from phlo.tries.plan import TryPlan, plan_try
from phlo.tries.records import TryRecord, list_records, read_record
from phlo.tries.session import discard_try, drop_expired_tries, run_try, sample_try

__all__ = [
    "TableComparison",
    "TryPlan",
    "TryRecord",
    "compare_table",
    "discard_try",
    "drop_expired_tries",
    "list_records",
    "plan_try",
    "read_record",
    "run_try",
    "sample_table",
    "sample_try",
]

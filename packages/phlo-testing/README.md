# phlo-testing

Testing utilities for Phlo packages.

## Description

Shared testing utilities, fixtures, and mocks for developing and testing Phlo packages. This is a development utility library, not a runtime plugin.

## Installation

```bash
uv add phlo-testing
```

## Usage

### Fixtures

```python
from phlo_testing.fixtures import mock_iceberg_catalog, sample_partition_date


def test_my_ingestion(mock_iceberg_catalog, sample_partition_date):
    # Test with a catalog in memory
    pass
```

### Test Utilities

```python
from phlo_testing import MockHookBus, mock_dlt_source

# A source that returns these rows without a network
source = mock_dlt_source([{"id": 1, "name": "Alice"}], resource_name="users")

# A hook bus with only the hooks that you register
bus = MockHookBus()
```

## Auto-Configuration

This package is a **utility library** with no auto-configuration:

| Feature       | Status                 |
| ------------- | ---------------------- |
| Entry Points  | None - utility library |
| Runtime Hooks | None - testing only    |

## Note

This package does not register any entry points as it is intended for development and testing only.

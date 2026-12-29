"""phlo Polaris catalogue package.

Provides the Apache Polaris Iceberg REST catalogue service, snapshot-based WAP
promotion, Trino catalogue properties, PyIceberg configuration, the bootstrap
hook, and the Nessie migration command.
"""

from importlib.metadata import version

from phlo_polaris.plugin import PolarisServicePlugin

__all__ = ["PolarisServicePlugin"]
__version__ = version("phlo-polaris")

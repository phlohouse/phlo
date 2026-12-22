"""SeaweedFS service plugin package.

Runs SeaweedFS (Apache 2.0, S3-compatible object storage) as the stack's
object store, in a container or, with ``phlo services start --native``, as a
``weed mini`` process on this machine with no container at all.

Exports:
    SeaweedfsServicePlugin: Service plugin for the SeaweedFS ``weed mini`` server.
    SeaweedfsSettings: Configuration settings for SeaweedFS connectivity.
    get_settings: Cached factory function returning SeaweedfsSettings instance.
"""

from importlib.metadata import version

from phlo_seaweedfs.plugin import SeaweedfsServicePlugin
from phlo_seaweedfs.settings import SeaweedfsSettings, get_settings

__all__ = ["SeaweedfsServicePlugin", "SeaweedfsSettings", "get_settings"]

__version__ = version("phlo-seaweedfs")

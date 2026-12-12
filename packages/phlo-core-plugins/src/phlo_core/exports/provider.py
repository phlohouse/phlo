"""Registers the folder, bucket and SFTP export destinations as capabilities."""

from __future__ import annotations

from phlo.capabilities import ExportDestinationSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin


class ExportDestinationsProvider(ResourceProviderPlugin):
    """Export destinations for ``file://``, ``s3://`` and ``sftp://`` URLs."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="export_destinations",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Deliver export sets to folders, S3-compatible buckets and SFTP servers",
            tags=["exports"],
        )

    def get_resources(self) -> list:
        return []

    def get_export_destinations(self) -> list[ExportDestinationSpec]:
        from phlo_core.exports.local import FolderDestination
        from phlo_core.exports.s3 import BucketDestination
        from phlo_core.exports.sftp import SftpDestination

        return [
            ExportDestinationSpec(name="folder", provider=FolderDestination()),
            ExportDestinationSpec(name="bucket", provider=BucketDestination()),
            ExportDestinationSpec(name="sftp", provider=SftpDestination()),
        ]

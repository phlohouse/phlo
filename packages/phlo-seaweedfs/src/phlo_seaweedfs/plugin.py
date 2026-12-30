"""SeaweedFS service plugin.

Registers the ``seaweedfs`` service (one ``weed mini`` process that serves S3)
and the object-store capability other components read its address from.
Consumers never name SeaweedFS: they read the ``object_store`` role the
service manifest provides.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.capabilities import ConnectEndpointSpec, ObjectStoreSpec, ResourceSpec
from phlo.config.object_store import ObjectStoreAddressing, S3Access
from phlo.config.secrets import require_secret
from phlo.connect.storage import object_store_endpoint
from phlo.plugins import PluginMetadata, ResourceProviderPlugin, service_plugin_class

if TYPE_CHECKING:
    from phlo.connect import ConnectContext, ConnectEndpoint

SeaweedfsServicePlugin = service_plugin_class(
    "SeaweedfsServicePlugin",
    name="seaweedfs",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="S3-compatible object storage for data lake (SeaweedFS)",
    author="phlo Team",
    tags=["core", "storage", "s3"],
)

#: The bucket ``weed mini -bucket=lake`` creates for table data and staged files.
LAKE_BUCKET = "lake"
#: The S3 gateway's port inside the stack.
S3_PORT = 8333


class SeaweedfsObjectStoreProvider:
    """S3 connection details for the SeaweedFS gateway."""

    def to_sling_connection(self) -> dict[str, Any]:
        """Return a Sling-compatible S3 connection definition for the lakehouse bucket."""
        from phlo_seaweedfs.settings import get_settings

        settings = get_settings()
        return {
            "type": "s3",
            # Sling refuses an S3 connection without a bucket.
            "bucket": LAKE_BUCKET,
            "endpoint": f"http://{settings.seaweedfs_endpoint()}",
            "access_key_id": settings.seaweedfs_access_key,
            "secret_access_key": require_secret(
                settings.seaweedfs_secret_key, "SEAWEEDFS_SECRET_KEY"
            ),
            "region": settings.s3_region,
        }

    def addressing(self) -> ObjectStoreAddressing:
        """Where SeaweedFS keeps the lakehouse: one path-style ``lake`` bucket.

        The endpoint is the one the stack's services use (the role's value);
        host-side clients map it to the published port themselves.
        """
        from phlo_seaweedfs.settings import get_settings

        return ObjectStoreAddressing(
            root=f"s3://{LAKE_BUCKET}",
            endpoint=f"http://seaweedfs:{S3_PORT}",
            region=get_settings().s3_region,
            path_style=True,
        )

    def s3_access(self) -> S3Access:
        """The gateway's address from this process and the project's SeaweedFS keys."""
        from phlo_seaweedfs.settings import get_settings

        settings = get_settings()
        return S3Access(
            endpoint=f"http://{settings.seaweedfs_endpoint()}",
            access_key=settings.seaweedfs_access_key,
            secret_key=settings.seaweedfs_secret_key,
            secret_name="SEAWEEDFS_SECRET_KEY",
        )


class _SeaweedfsConnectEndpoint:
    """The SeaweedFS S3 API as a ``phlo connect`` endpoint."""

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        return object_store_endpoint(
            context,
            service="seaweedfs",
            container_port=S3_PORT,
            access_key=context.env.get("SEAWEEDFS_ACCESS_KEY") or "phloadmin",
            secret="SEAWEEDFS_SECRET_KEY",
            title="SeaweedFS object store",
        )


class SeaweedfsResourceProvider(ResourceProviderPlugin):
    """Exposes SeaweedFS as an object store and a ``phlo connect`` endpoint."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for the SeaweedFS resource provider."""
        return PluginMetadata(
            name="seaweedfs",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="SeaweedFS object-store capability for phlo",
            tags=["core", "storage", "s3"],
        )

    def get_resources(self) -> list[ResourceSpec]:
        """SeaweedFS exposes no generic resources, only an object store."""
        return []

    def get_connect_endpoints(self) -> list[ConnectEndpointSpec]:
        """Offer the S3 API to tools reading tables from outside the stack."""
        return [ConnectEndpointSpec(name="seaweedfs", provider=_SeaweedfsConnectEndpoint())]

    def get_object_stores(self) -> list[ObjectStoreSpec]:
        """Return the ``seaweedfs`` object-store capability."""
        from phlo_seaweedfs.settings import get_settings

        return [
            ObjectStoreSpec(
                name="seaweedfs",
                provider=SeaweedfsObjectStoreProvider(),
                metadata={
                    "storage_system": "s3",
                    "type": "s3",
                    # Endpoint only: registering the store must not need its secret.
                    "endpoint": f"http://{get_settings().seaweedfs_endpoint()}",
                },
            )
        ]

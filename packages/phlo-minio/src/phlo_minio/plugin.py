"""MinIO service and resource provider plugin for phlo.

This module provides the complete MinIO integration for phlo, including:
- Service plugin for MinIO server deployment
- Bucket initialization (setup) service
- Object storage capability provider
- Resource provider for S3-compatible storage

The module implements phlo's plugin interfaces to provide S3-compatible
object storage capabilities for data lake operations.

Examples:
    Service plugin usage:
        >>> from phlo_minio.plugin import MinioServicePlugin
        >>> plugin = MinioServicePlugin()
        >>> defn = plugin.service_definition
        >>> print(defn['services'].keys())
        dict_keys(['minio'])

    Object store provider:
        >>> from phlo_minio.plugin import MinioObjectStoreProvider
        >>> provider = MinioObjectStoreProvider()
        >>> conn = provider.to_sling_connection()
        >>> print(conn['type'])
        's3'

    Resource provider integration:
        >>> from phlo_minio.plugin import MinioResourceProvider
        >>> rp = MinioResourceProvider()
        >>> stores = rp.get_object_stores()
        >>> print(stores[0].name)
        'minio'

See Also:
    phlo_minio.settings: Configuration management for MinIO connections.
    phlo.plugins: phlo plugin framework interfaces.


    MinIO plugin module; its resource and service plugins register via phlo plugin entry points.
    Builds on phlo.capabilities, the phlo.plugins interfaces, and phlo_minio.settings.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.capabilities import (
    BackendReadinessSpec,
    CapabilitySupport,
    ConnectEndpointSpec,
    GovernanceBackendSpec,
    ObjectStoreSpec,
    ResourceSpec,
    SecurityAdvisorSpec,
)
from phlo.config.object_store import ObjectStoreAddressing, S3Access
from phlo.config.secrets import require_secret
from phlo.connect.storage import object_store_endpoint
from phlo.plugins import PluginMetadata, ResourceProviderPlugin, service_plugin_class

if TYPE_CHECKING:
    from phlo.connect import ConnectContext, ConnectEndpoint

MinioServicePlugin = service_plugin_class(
    "MinioServicePlugin",
    name="minio",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="S3-compatible object storage for data lake",
    author="phlo Team",
    tags=["core", "storage", "s3"],
)


MinioSetupServicePlugin = service_plugin_class(
    "MinioSetupServicePlugin",
    name="minio-setup",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Initialize MinIO buckets for data lake",
    author="phlo Team",
    tags=["core", "storage", "bootstrap"],
    service_definition_file="minio-setup.yaml",
)


#: The bucket the setup service creates for table data and staged files.
LAKE_BUCKET = "lake"


class MinioObjectStoreProvider:
    """Capability provider for MinIO-backed S3-compatible object storage.

    This class provides object storage capabilities compatible with
    S3 SDKs and tools. It handles configuration translation between
    phlo settings and various S3 client formats.

    The provider supports:
    - S3 API operations (boto3, aws-sdk, etc.)
    - Sling replication tool integration
    - Standard S3 endpoint configuration

    Examples:
        Basic provider usage:
            >>> provider = MinioObjectStoreProvider()
            >>> conn = provider.to_sling_connection()
            >>> print(conn['endpoint'])
            'http://minio:10001'

        Integration with boto3:
            >>> import boto3
            >>> provider = MinioObjectStoreProvider()
            >>> conn = provider.to_sling_connection()
            >>> s3 = boto3.client(
            ...     's3',
            ...     endpoint_url=conn['endpoint'],
            ...     aws_access_key_id=conn['access_key_id'],
            ...     aws_secret_access_key=conn['secret_access_key'],
            ...     region_name=conn['region']
            ... )
            >>> # Now use s3.list_buckets(), s3.put_object(), etc.

        List buckets:
            >>> import boto3
            >>> provider = MinioObjectStoreProvider()
            >>> conn = provider.to_sling_connection()
            >>> s3 = boto3.client('s3', **conn)
            >>> response = s3.list_buckets()
            >>> print([b['Name'] for b in response['Buckets']])
            ['bronze', 'silver', 'gold']

    Note:
        Uses phlo_minio.settings.get_settings() for configuration.
        Settings are cached for performance.

    """

    def to_sling_connection(self) -> dict[str, Any]:
        """Return a Sling-compatible S3 connection definition (type, endpoint,
        root credentials, region) built from MinIO settings.

        Examples:
            Sling connection:
                >>> provider = MinioObjectStoreProvider()
                >>> conn = provider.to_sling_connection()
                >>> print(conn)
                {
                    'type': 's3',
                    'endpoint': 'http://minio:10001',
                    'access_key_id': 'minio',
                    'secret_access_key': '<MINIO_ROOT_PASSWORD>',
                    'region': 'us-east-1'
                }

            Sling replication config:
                >>> provider = MinioObjectStoreProvider()
                >>> conn = provider.to_sling_connection()
                >>> sling_config = {
                ...     'source': conn,
                ...     'target': {'type': 'postgres', ...},
                ...     'streams': {'s3://bucket/key': {'mode': 'full_refresh'}}
                ... }

            Direct S3 operations:
                >>> import boto3
                >>> provider = MinioObjectStoreProvider()
                >>> conn = provider.to_sling_connection()
                >>> s3 = boto3.client(
                ...     's3',
                ...     endpoint_url=conn['endpoint'],
                ...     aws_access_key_id=conn['access_key_id'],
                ...     aws_secret_access_key=conn['secret_access_key'],
                ...     region_name=conn['region']
                ... )
                >>> # Upload a file
                >>> s3.upload_file('data.csv', 'my-bucket', 'data.csv')
                >>> # Download a file
                >>> s3.download_file('my-bucket', 'data.csv', 'downloaded.csv')
                >>> # List objects
                >>> response = s3.list_objects_v2(Bucket='my-bucket', Prefix='data/')
                >>> print([obj['Key'] for obj in response.get('Contents', [])])

        """
        from phlo_minio.settings import get_settings

        settings = get_settings()
        config = {
            "type": "s3",
            # Sling refuses an S3 connection without a bucket; the setup
            # service creates this one for the lakehouse.
            "bucket": LAKE_BUCKET,
            "endpoint": settings.minio_url(),
            "access_key_id": settings.minio_root_user,
            "secret_access_key": require_secret(
                settings.minio_root_password, "MINIO_ROOT_PASSWORD"
            ),
            "region": settings.s3_region,
        }
        if ca_bundle := settings.minio_ca_bundle():
            config["ca_bundle"] = ca_bundle
        return config

    def addressing(self) -> ObjectStoreAddressing:
        """Where the bundled MinIO keeps the lakehouse: one path-style ``lake`` bucket.

        The endpoint is the one the stack's services use (the role's value);
        host-side clients map it to the published port themselves.
        """
        from phlo.config.tls import http_scheme

        from phlo_minio.settings import get_settings

        settings = get_settings()
        return ObjectStoreAddressing(
            root=f"s3://{LAKE_BUCKET}",
            endpoint=f"{http_scheme()}://minio:9000",
            region=settings.s3_region,
            path_style=True,
        )

    def s3_access(self) -> S3Access:
        """MinIO's address from this process and the project's MinIO root keys."""
        from phlo_minio.settings import get_settings

        settings = get_settings()
        return S3Access(
            endpoint=settings.minio_url(),
            access_key=settings.minio_root_user,
            secret_key=settings.minio_root_password,
            secret_name="MINIO_ROOT_PASSWORD",
        )


class _MinioConnectEndpoint:
    """MinIO's S3 API as a ``phlo connect`` endpoint."""

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        return object_store_endpoint(
            context,
            service="minio",
            container_port=9000,
            access_key=context.env.get("MINIO_ROOT_USER") or "minio",
            secret="MINIO_ROOT_PASSWORD",
            title="MinIO object store",
        )


class MinioResourceProvider(ResourceProviderPlugin):
    """Resource provider plugin exposing MinIO object storage capabilities.

    This plugin implements the ResourceProviderPlugin interface to
    expose MinIO as an object storage capability within phlo's
    capability framework. It enables other phlo components to
    discover and use MinIO for S3-compatible storage operations.

    The provider exposes:
    - ObjectStoreSpec for S3 operations
    - Metadata for capability discovery
    - Connection parameters for client configuration

    Examples:
        Plugin metadata:
            >>> provider = MinioResourceProvider()
            >>> print(provider.metadata.name)
            'minio'
            >>> print(provider.metadata.tags)
            ['core', 'storage', 's3']

        Get object stores:
            >>> provider = MinioResourceProvider()
            >>> stores = provider.get_object_stores()
            >>> store = stores[0]
            >>> print(store.name)
            'minio'
            >>> print(store.metadata['storage_system'])
            's3'

        Access store provider:
            >>> provider = MinioResourceProvider()
            >>> store = provider.get_object_stores()[0]
            >>> conn = store.provider.to_sling_connection()
            >>> print(conn['endpoint'])
            'http://minio:10001'

    The provider exposes an ObjectStoreSpec for S3 operations plus metadata
    for capability discovery. See phlo.capabilities.ObjectStoreSpec and
    MinioObjectStoreProvider for the underlying implementation.

    See Also:
        phlo.capabilities.ObjectStoreSpec: Object storage capability spec.
        MinioObjectStoreProvider: The underlying capability implementation.

    """

    def get_connect_endpoints(self) -> list[ConnectEndpointSpec]:
        """Offer MinIO's S3 API to tools reading Iceberg tables from outside the stack."""
        return [ConnectEndpointSpec(name="minio", provider=_MinioConnectEndpoint())]

    def get_security_advisor_checks(self) -> list[SecurityAdvisorSpec]:
        """Expose the minio security advisor checks (read-only)."""
        from phlo_minio.security_advisor import MinioSecurityAdvisor

        return [SecurityAdvisorSpec(name="minio", provider=MinioSecurityAdvisor())]

    def get_backend_readiness(self) -> list[BackendReadinessSpec]:
        """Expose the minio security readiness inspector (read-only)."""
        from phlo_minio.security_readiness import MinioReadinessProvider

        return [BackendReadinessSpec(name="minio", provider=MinioReadinessProvider())]

    def get_governance_backends(self) -> list[GovernanceBackendSpec]:
        """Expose the minio governance backend for managed policy documents."""
        from phlo_minio.governance import MinioGovernanceBackend

        return [
            GovernanceBackendSpec(
                name="minio",
                provider=MinioGovernanceBackend(),
                support=CapabilitySupport(),
            )
        ]

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for the MinIO resource provider."""
        return PluginMetadata(
            name="minio",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="MinIO object-store capability for phlo",
            tags=["core", "storage", "s3"],
        )

    def get_resources(self) -> list[ResourceSpec]:
        """Return an empty list — MinIO exposes no traditional resources;
        object storage is provided via get_object_stores().

        Examples:
            Check resources:
                >>> provider = MinioResourceProvider()
                >>> resources = provider.get_resources()
                >>> len(resources)
                0

        """
        return []

    def get_object_stores(self) -> list[ObjectStoreSpec]:
        """Return the MinIO ObjectStoreSpec with its provider instance and
        storage metadata (type, storage_system, endpoint).

        Examples:
            Get object stores:
                >>> provider = MinioResourceProvider()
                >>> stores = provider.get_object_stores()
                >>> len(stores)
                1
                >>> store = stores[0]
                >>> store.name
                'minio'

            Access store metadata:
                >>> provider = MinioResourceProvider()
                >>> store = provider.get_object_stores()[0]
                >>> print(store.metadata['type'])
                's3'
                >>> print(store.metadata['storage_system'])
                's3'
                >>> print(store.metadata['endpoint'])
                'http://minio:10001'

            Use with S3 client:
                >>> provider = MinioResourceProvider()
                >>> store = provider.get_object_stores()[0]
                >>> conn = store.provider.to_sling_connection()
                >>>
                >>> # Use with boto3
                >>> import boto3
                >>> s3 = boto3.client('s3', **conn)
                >>> buckets = s3.list_buckets()
                >>> print([b['Name'] for b in buckets['Buckets']])
                ['bronze', 'silver', 'gold']

            Use with Sling:
                >>> provider = MinioResourceProvider()
                >>> store = provider.get_object_stores()[0]
                >>> conn = store.provider.to_sling_connection()
                >>>
                >>> # Configure Sling replication
                >>> sling_replication = {
                ...     'source': conn,
                ...     'target': {'type': 'postgres', 'url': '...'},
                ...     'streams': {
                ...         's3://bronze/raw-data/*.csv': {
                ...             'mode': 'incremental',
                ...             'primary_key': ['id']
                ...         }
                ...     }
                ... }

        """
        from phlo_minio.settings import get_settings as get_minio_settings

        provider = MinioObjectStoreProvider()
        return [
            ObjectStoreSpec(
                name="minio",
                provider=provider,
                metadata={
                    "storage_system": "s3",
                    "type": "s3",
                    # Endpoint only: registering the store must not need its secret.
                    "endpoint": get_minio_settings().minio_url(),
                },
            )
        ]

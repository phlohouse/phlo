"""Plugins that make an Azure storage container the project's object store.

``AzureServicePlugin`` fills the stack's ``object_store`` role from phlo.yaml,
so Nessie, Trino and Dagster read and write the container; it renders no
container of its own. ``AzureResourceProvider`` registers the same container
as the ``object_store`` capability for phlo's own code. phlo's storage clients
speak S3 by default, so ``AzureObjectStore`` configures them for Azure itself
(PyIceberg, delta-rs, and the fsspec filesystem DuckDB reads through).
Both are found through phlo's plugin entry points.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities import ConnectEndpointSpec, ObjectStoreSpec, ResourceSpec
from phlo.config.object_store import (
    ListedObject,
    ObjectListPage,
    ObjectStoreAddressing,
    ObjectStoreUnreachable,
)
from phlo.connect.model import ConnectCredential, ConnectEndpoint
from phlo.plugins import PluginMetadata, ResourceProviderPlugin, service_plugin_class

from phlo_azure.settings import (
    ENDPOINT_SUFFIX,
    KEY_FILE,
    KEY_SECRET,
    PROVIDER,
    AzureContainer,
    container_from_config,
    generate_provides,
    parse_key,
    selected,
)

if TYPE_CHECKING:
    from phlo.connect.context import ConnectContext

AzureServicePlugin = service_plugin_class(
    "AzureServicePlugin",
    name=PROVIDER,
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Azure Storage as the object store, outside the stack",
    author="phlo Team",
    tags=["storage", "azure", "cloud"],
    provides_generator=generate_provides,
)


def _project_container() -> AzureContainer:
    from phlo.config.env import resolve_project_root
    from phlo.config.project import load_project_config

    return container_from_config(load_project_config(resolve_project_root()))


def _key_text() -> str | None:
    """The account key: the file a stack service mounts, else the project secret."""
    path = Path(KEY_FILE)
    if path.is_file() and os.access(path, os.R_OK):
        text = path.read_text(encoding="utf-8").strip()
        if text:
            return text
    from phlo.config.env import load_project_env

    return load_project_env().get(KEY_SECRET) or None


def account_key() -> str:
    """The key phlo signs requests with; ObjectStoreUnreachable when missing or bad."""
    text = _key_text()
    if not text:
        raise ObjectStoreUnreachable(
            f"{KEY_SECRET} not set for the azure object store",
            fix=f"Run phlo secrets set {KEY_SECRET} --stdin with one of the account's access keys.",
        )
    try:
        return parse_key(text)
    except ValueError as exc:
        raise ObjectStoreUnreachable(
            str(exc), fix=f"Set {KEY_SECRET} to one of the storage account's access keys."
        ) from None


def filesystem_options_for(container: AzureContainer, key: str) -> dict[str, Any]:
    """adlfs arguments for the account."""
    return {"account_name": container.account, "account_key": key}


def container_client(container: AzureContainer, key: str) -> Any:
    """An Azure SDK client for the container."""
    from azure.storage.blob import ContainerClient

    return ContainerClient(
        account_url=container.blob_endpoint,
        container_name=container.container,
        credential={"account_name": container.account, "account_key": key},
    )


class AzureObjectStore:
    """The project's container, for phlo code that reads or writes objects."""

    def addressing(self) -> ObjectStoreAddressing:
        """Where the data lives, from phlo.yaml."""
        return _project_container().addressing()

    def pyiceberg_properties(self) -> dict[str, Any]:
        """PyIceberg FileIO properties: fsspec's adlfs, signed with the account key."""
        container = _project_container()
        return {
            "py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO",
            "adls.account-name": container.account,
            "adls.account-key": account_key(),
        }

    def delta_storage_options(self) -> dict[str, str]:
        """delta-rs storage options for the account."""
        container = _project_container()
        return {
            "azure_storage_account_name": container.account,
            "azure_storage_account_key": account_key(),
        }

    def filesystem_options(self) -> tuple[str, dict[str, Any]]:
        """The fsspec filesystem for the account, for DuckDB to read table files through."""
        return "abfs", filesystem_options_for(_project_container(), account_key())

    def list_page(
        self, bucket: str, prefix: str, *, page_size: int, token: str | None
    ) -> ObjectListPage:
        """One page of the objects under ``prefix``, through the Blob service's own paging.

        ``bucket`` is the location's ``<container>@<host>`` part; it must be the
        project's own container.
        """
        container = _project_container()
        expected = container.addressing().bucket
        if bucket != expected:
            raise ValueError(f"{bucket} is not the project's container ({expected})")
        client = container_client(container, account_key())
        pages = client.list_blobs(name_starts_with=prefix, results_per_page=page_size).by_page(
            continuation_token=token
        )
        page = next(pages, None)
        objects = [] if page is None else list(page)
        next_token = pages.continuation_token or None
        return listed_page(objects, next_token)

    def to_sling_connection(self) -> dict[str, Any]:
        """No Sling connection: Sling's runs stage their files and phlo commits them."""
        return {}

    def check_access(self) -> str:
        """List the container's prefix with the project's key; say what failed."""
        return check_container(_project_container(), account_key())


def listed_page(blobs: list[Any], next_token: str | None) -> ObjectListPage:
    """Read one page of ``list_blobs`` results; ValueError for anything malformed."""
    objects = []
    for blob in blobs:
        name = getattr(blob, "name", None)
        if not isinstance(name, str) or not name:
            raise ValueError("Azure list_blobs returned a blob without a name.")
        size = getattr(blob, "size", None)
        if not isinstance(size, int):
            raise ValueError(f"Azure blob {name} has no size.")
        etag = getattr(blob, "etag", None)
        objects.append(
            ListedObject(
                key=name,
                size=size,
                modified_at=getattr(blob, "last_modified", None),
                version=str(etag).strip('"') if etag else None,
            )
        )
    return ObjectListPage(objects=tuple(objects), next_token=next_token)


def check_container(container: AzureContainer, key: str) -> str:
    """Raise ObjectStoreUnreachable unless the container can be listed with ``key``."""
    from azure.core.exceptions import (
        ClientAuthenticationError,
        HttpResponseError,
        ResourceNotFoundError,
        ServiceRequestError,
    )

    client = container_client(container, key)
    try:
        client.get_container_properties()
        prefix = f"{container.prefix}/" if container.prefix else None
        next(iter(client.list_blobs(name_starts_with=prefix, results_per_page=1)), None)
    except ResourceNotFoundError as exc:
        raise ObjectStoreUnreachable(
            f"Container {container.container} does not exist in storage account "
            f"{container.account}",
            fix="Create the container first; phlo never creates a container outside the stack.",
        ) from exc
    except ClientAuthenticationError as exc:
        raise ObjectStoreUnreachable(
            f"{container.blob_endpoint} refused the project's key for {container.root}",
            fix=f"Check {KEY_SECRET} is one of the storage account's current access keys.",
        ) from exc
    except HttpResponseError as exc:
        if exc.status_code in (401, 403):
            raise ObjectStoreUnreachable(
                f"{container.blob_endpoint} refused the project's key for {container.root}",
                fix=(
                    f"Check {KEY_SECRET}, and that the account's network rules let this machine in."
                ),
            ) from exc
        raise ObjectStoreUnreachable(
            f"{container.blob_endpoint} answered {exc.status_code} for {container.root}",
            fix="Check the location.",
        ) from exc
    except (ServiceRequestError, OSError) as exc:
        raise ObjectStoreUnreachable(
            f"Could not reach {container.blob_endpoint} from this machine",
            fix="Check the storage account name and the network.",
            local=False,
        ) from exc
    return f"{container.root} reachable at {container.blob_endpoint}"


class AzureConnectEndpoint:
    """The project's container as a ``phlo connect`` endpoint, for Iceberg recipes.

    The container is outside the stack, so tools reach it at the storage
    account's own endpoints, signing in with the account's key unless the
    person hands out a narrower credential.
    """

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        """The container's endpoint, or None when phlo.yaml picks another object store."""
        if not selected(context.config):
            return None
        container = container_from_config(context.config)
        return ConnectEndpoint(
            name=PROVIDER,
            protocol="azure",
            title=f"Azure storage container {container.root}",
            url=container.blob_endpoint,
            credential=ConnectCredential(
                sign_in="access_key",
                access="write",
                user=container.account,
                secret=KEY_SECRET,
            ),
            host=f"{container.account}.blob.{ENDPOINT_SUFFIX}",
            port=443,
            tls=True,
            properties={
                "location": container.root,
                "account": container.account,
                "endpoint_suffix": ENDPOINT_SUFFIX,
            },
            warnings=(
                "This is the storage account's own key: a tool holding it can change and "
                "delete every file in the account.",
            ),
            hints=(
                "For read-only access, give the tool a SAS token or a Microsoft Entra identity "
                f"with Storage Blob Data Reader on the {container.container} container instead.",
            ),
        )


class AzureResourceProvider(ResourceProviderPlugin):
    """Registers the project's container as the ``azure`` object store capability."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for the Azure resource provider."""
        return PluginMetadata(
            name=PROVIDER,
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Azure Storage as the object store",
            tags=["storage", "azure", "cloud"],
        )

    def get_resources(self) -> list[ResourceSpec]:
        """No generic resources: the container is exposed as an object store."""
        return []

    def get_connect_endpoints(self) -> list[ConnectEndpointSpec]:
        """Offer the container to tools reading Iceberg tables from outside the stack."""
        return [ConnectEndpointSpec(name=PROVIDER, provider=AzureConnectEndpoint())]

    def get_object_stores(self) -> list[ObjectStoreSpec]:
        """Return the ``azure`` object store; reading phlo.yaml waits until it is used."""
        return [
            ObjectStoreSpec(
                name=PROVIDER,
                provider=AzureObjectStore(),
                metadata={"storage_system": "azure", "type": "abfss", "external": True},
            )
        ]

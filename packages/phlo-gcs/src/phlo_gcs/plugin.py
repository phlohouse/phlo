"""Plugins that make a Google Cloud Storage bucket the project's object store.

``GCSServicePlugin`` fills the stack's ``object_store`` role from phlo.yaml, so
Nessie, Trino and Dagster read and write the bucket; it renders no container.
``GCSResourceProvider`` registers the same bucket as the ``object_store``
capability for phlo's own code. phlo's storage clients speak S3 by default,
so ``GCSObjectStore`` configures them for Google Cloud Storage itself
(PyIceberg, delta-rs, and the fsspec filesystem DuckDB reads through).
Both are found through phlo's plugin entry points.
"""

from __future__ import annotations

import json
import os
import socket
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from phlo.capabilities import ConnectEndpointSpec, ObjectStoreSpec, ResourceSpec
from phlo.config.object_store import (
    ListedObject,
    ObjectListPage,
    ObjectStoreAddressing,
    ObjectStoreUnreachable,
)
from phlo.connect.model import ConnectCredential, ConnectEndpoint
from phlo.plugins import PluginMetadata, ResourceProviderPlugin, service_plugin_class

from phlo_gcs.settings import (
    KEY_FILE,
    KEY_SECRET,
    PROVIDER,
    GCSBucket,
    bucket_from_config,
    generate_provides,
    parse_key,
    selected,
)

if TYPE_CHECKING:
    from phlo.connect.context import ConnectContext

GCSServicePlugin = service_plugin_class(
    "GCSServicePlugin",
    name=PROVIDER,
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Google Cloud Storage as the object store, outside the stack",
    author="phlo Team",
    tags=["storage", "gcs", "cloud"],
    provides_generator=generate_provides,
)


def _project_bucket() -> GCSBucket:
    from phlo.config.env import resolve_project_root
    from phlo.config.project import load_project_config

    return bucket_from_config(load_project_config(resolve_project_root()))


def _key_text() -> str | None:
    """The service account key: the file a stack service mounts, else the project secret."""
    path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    if path == KEY_FILE and Path(path).is_file():
        return Path(path).read_text(encoding="utf-8")
    from phlo.config.env import load_project_env

    return load_project_env().get(KEY_SECRET) or None


def service_account_key(bucket: GCSBucket) -> dict[str, Any] | None:
    """The key phlo signs requests with, or None for ``credentials: none``.

    Raises ObjectStoreUnreachable when the key is required but missing or bad.
    """
    if bucket.auth == "none":
        return None
    text = _key_text()
    if not text:
        raise ObjectStoreUnreachable(
            f"{KEY_SECRET} not set for the gcs object store",
            fix=(
                f"Run jq -c . key.json | phlo secrets set {KEY_SECRET} --stdin, "
                "or set credentials: none for an emulator."
            ),
        )
    try:
        return parse_key(text)
    except ValueError as exc:
        raise ObjectStoreUnreachable(
            str(exc), fix=f"Set {KEY_SECRET} to the service account's JSON key."
        ) from None


def filesystem_options_for(bucket: GCSBucket, key: dict[str, Any] | None) -> dict[str, Any]:
    """gcsfs arguments for the bucket: the key's fields as its token, or none at all."""
    options: dict[str, Any] = {"token": key if key is not None else "anon"}
    project = bucket.project or (key or {}).get("project_id")
    if project:
        options["project"] = project
    if bucket.emulated:
        options["endpoint_url"] = bucket.endpoint
    return options


def filesystem_for(bucket: GCSBucket, key: dict[str, Any] | None) -> Any:
    """An fsspec filesystem for the bucket's ``gs://`` URLs."""
    import gcsfs

    return gcsfs.GCSFileSystem(**filesystem_options_for(bucket, key), skip_instance_cache=True)


class GCSObjectStore:
    """The project's bucket, for phlo code that reads or writes objects."""

    def addressing(self) -> ObjectStoreAddressing:
        """Where the data lives, from phlo.yaml."""
        return _project_bucket().addressing()

    def pyiceberg_properties(self) -> dict[str, Any]:
        """PyIceberg FileIO properties: fsspec's gcsfs, signed with the key (if any)."""
        bucket = _project_bucket()
        key = service_account_key(bucket)
        properties: dict[str, Any] = {
            "py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO",
            # gcsfs takes the key's fields as a token; "anon" sends no credentials.
            "gcs.oauth2.token": key if key is not None else "anon",
        }
        if bucket.emulated:
            properties["gcs.service.host"] = bucket.endpoint
        if bucket.project:
            properties["gcs.project-id"] = bucket.project
        return properties

    def delta_storage_options(self) -> dict[str, str]:
        """delta-rs storage options for the bucket."""
        bucket = _project_bucket()
        key = service_account_key(bucket)
        if key is None:
            if not bucket.emulated:
                return {"google_skip_signature": "true"}
            # delta-rs takes another endpoint only from a key's fields; an
            # emulator needs no signature.
            key = {
                "disable_oauth": True,
                "client_email": "",
                "private_key": "",
                "private_key_id": "",
            }
        if bucket.emulated:
            key = {**key, "gcs_base_url": bucket.endpoint}
        return {"google_service_account_key": json.dumps(key)}

    def filesystem_options(self) -> tuple[str, dict[str, Any]]:
        """The fsspec filesystem for the bucket, for DuckDB to read table files through."""
        bucket = _project_bucket()
        return "gcs", filesystem_options_for(bucket, service_account_key(bucket))

    def list_page(
        self, bucket: str, prefix: str, *, page_size: int, token: str | None
    ) -> ObjectListPage:
        """One page of the objects under ``prefix``, through the JSON API's own paging."""
        store = _project_bucket()
        fs = filesystem_for(store, service_account_key(store))
        params: dict[str, Any] = {"prefix": prefix, "maxResults": page_size}
        if token is not None:
            params["pageToken"] = token
        page = fs.call("GET", "b/{}/o", bucket, json_out=True, **params)
        return parse_list_page(page)

    def to_sling_connection(self) -> dict[str, Any]:
        """A Sling ``gs`` connection, where Sling can reach the bucket.

        Sling reads the key from a file and only talks to Google's endpoint, so
        this is empty for ``credentials: none``, an emulator, or a process
        without the key file (only the stack's services mount it).
        """
        bucket = _project_bucket()
        if bucket.auth == "none" or bucket.emulated or not Path(KEY_FILE).is_file():
            return {}
        return {"type": "gs", "bucket": bucket.addressing().bucket, "key_file": KEY_FILE}

    def check_access(self) -> str:
        """List the bucket's prefix with the project's credentials; say what failed."""
        bucket = _project_bucket()
        return check_bucket(bucket, service_account_key(bucket))


def parse_list_page(page: Any) -> ObjectListPage:
    """Read one ``objects.list`` response; ValueError for anything malformed."""
    if not isinstance(page, dict):
        raise ValueError("Cloud Storage objects.list returned a non-mapping page.")
    items = page.get("items", [])
    if not isinstance(items, list):
        raise ValueError("Cloud Storage objects.list returned non-list items.")
    objects = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise ValueError("Cloud Storage objects.list returned an object without a name.")
        try:
            size = int(item["size"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"Cloud Storage object {item['name']} has no size.") from None
        updated = item.get("updated")
        modified = None
        if updated is not None:
            try:
                modified = datetime.fromisoformat(str(updated).replace("Z", "+00:00"))
            except ValueError:
                raise ValueError(
                    f"Cloud Storage object {item['name']} has a malformed update time."
                ) from None
        generation = item.get("generation")
        objects.append(
            ListedObject(
                key=item["name"],
                size=size,
                modified_at=modified,
                version=str(generation) if generation is not None else None,
            )
        )
    token = page.get("nextPageToken")
    if token is not None and (not isinstance(token, str) or not token):
        raise ValueError("Cloud Storage objects.list returned a malformed page token.")
    return ObjectListPage(objects=tuple(objects), next_token=token)


def _require_route(bucket: GCSBucket) -> None:
    """Fail fast when nothing answers at a private endpoint (gcsfs retries for minutes).

    Google's own endpoint may sit behind a proxy, so it is left to the client.
    """
    if not bucket.emulated:
        return
    parsed = urlsplit(bucket.endpoint)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((parsed.hostname or "", port), timeout=5):
            return
    except OSError as exc:
        raise ObjectStoreUnreachable(
            f"Could not reach {bucket.endpoint} from this machine",
            fix=(
                "If the endpoint is a service on the stack's own network, this is "
                "expected here; otherwise check the endpoint and network."
            ),
            local=False,
        ) from exc


def check_bucket(bucket: GCSBucket, key: dict[str, Any] | None) -> str:
    """Raise ObjectStoreUnreachable unless the bucket can be listed with ``key``."""
    import aiohttp
    from gcsfs.retry import HttpError
    from google.auth.exceptions import RefreshError, TransportError

    _require_route(bucket)
    addressing = bucket.addressing()
    fs = filesystem_for(bucket, key)
    target = f"{addressing.bucket}/{addressing.prefix}".rstrip("/")
    try:
        if not fs.exists(addressing.bucket):
            raise FileNotFoundError(addressing.bucket)
        fs.ls(target, refresh=True)
    except FileNotFoundError as exc:
        if addressing.prefix and str(exc) != addressing.bucket:
            # An empty prefix is fine: phlo writes the first object under it.
            return f"{bucket.root} reachable at {bucket.endpoint} (empty)"
        raise ObjectStoreUnreachable(
            f"Bucket {addressing.bucket} does not exist at {bucket.endpoint}",
            fix="Create the bucket first; phlo never creates a bucket outside the stack.",
        ) from exc
    except (HttpError, PermissionError, RefreshError) as exc:
        if isinstance(exc, HttpError) and getattr(exc, "code", None) not in (401, 403):
            raise ObjectStoreUnreachable(
                f"{bucket.endpoint} answered {exc} for {bucket.root}",
                fix="Check the location and the endpoint.",
            ) from exc
        raise ObjectStoreUnreachable(
            f"{bucket.endpoint} refused the project's credentials for {bucket.root}",
            fix=(
                f"Check {KEY_SECRET}, and that the service account may list, read, "
                "write and delete objects under the location (Storage Object Admin)."
            ),
        ) from exc
    except TransportError as exc:
        # The key's token server, not the bucket endpoint, did not answer.
        raise ObjectStoreUnreachable(
            f"Could not reach the token server named in {KEY_SECRET} from this machine",
            fix=(
                "If the token server is a service on the stack's own network, this is "
                "expected here; otherwise check the key's token_uri and the network."
            ),
            local=False,
        ) from exc
    except (aiohttp.ClientError, OSError) as exc:
        raise ObjectStoreUnreachable(
            f"Could not reach {bucket.endpoint} from this machine",
            fix=(
                "If the endpoint is a service on the stack's own network, this is "
                "expected here; otherwise check the endpoint and network."
            ),
            local=False,
        ) from exc
    return f"{bucket.root} reachable at {bucket.endpoint}"


class GCSConnectEndpoint:
    """The project's bucket as a ``phlo connect`` endpoint, for Iceberg recipes.

    The bucket is outside the stack, so tools reach it at the endpoint phlo.yaml
    names, signing in with the project's service account key unless the person
    hands out a narrower one.
    """

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        """The bucket's endpoint, or None when phlo.yaml picks another object store."""
        if not selected(context.config):
            return None
        bucket = bucket_from_config(context.config)
        address = urlsplit(bucket.endpoint)
        tls = address.scheme == "https"
        keyed = bucket.auth == "key"
        return ConnectEndpoint(
            name=PROVIDER,
            protocol="gcs",
            title=f"Cloud Storage bucket {bucket.root}",
            url=bucket.endpoint,
            credential=ConnectCredential(
                sign_in="access_key" if keyed else "none",
                access="write",
                secret=KEY_SECRET if keyed else None,
            ),
            host=address.hostname,
            port=address.port or (443 if tls else 80),
            tls=tls,
            properties={
                "location": bucket.root,
                **({"project": bucket.project} if bucket.project else {}),
                "emulated": "true" if bucket.emulated else "false",
            },
            warnings=(
                (
                    "This is the project's own service account key: a tool holding it can "
                    "change and delete every table file.",
                )
                if keyed
                else ()
            ),
            hints=(
                (
                    "For read-only access, create a service account with Storage Object "
                    f"Viewer on {bucket.root} and give the tool its key instead.",
                )
                if keyed
                else ()
            ),
        )


class GCSResourceProvider(ResourceProviderPlugin):
    """Registers the project's bucket as the ``gcs`` object store capability."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for the GCS resource provider."""
        return PluginMetadata(
            name=PROVIDER,
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Google Cloud Storage as the object store",
            tags=["storage", "gcs", "cloud"],
        )

    def get_resources(self) -> list[ResourceSpec]:
        """No generic resources: the bucket is exposed as an object store."""
        return []

    def get_connect_endpoints(self) -> list[ConnectEndpointSpec]:
        """Offer the bucket to tools reading Iceberg tables from outside the stack."""
        return [ConnectEndpointSpec(name=PROVIDER, provider=GCSConnectEndpoint())]

    def get_object_stores(self) -> list[ObjectStoreSpec]:
        """Return the ``gcs`` object store; reading phlo.yaml waits until it is used."""
        return [
            ObjectStoreSpec(
                name=PROVIDER,
                provider=GCSObjectStore(),
                metadata={"storage_system": "gcs", "type": "gs", "external": True},
            )
        ]

"""Plugins that make an S3 bucket the project's object store.

``S3ServicePlugin`` fills the stack's ``object_store`` role from phlo.yaml, so
Nessie, Trino and Dagster read and write the bucket; it renders no container.
``S3ResourceProvider`` registers the same bucket as the ``object_store``
capability for phlo's own code (Iceberg and Delta file access, Sling), and as
the ``s3`` endpoint ``phlo connect`` hands to tools reading Iceberg tables.
Both are found through phlo's plugin entry points.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from phlo.capabilities import ConnectEndpointSpec, ObjectStoreSpec, ResourceSpec
from phlo.config.object_store import ObjectStoreAddressing, ObjectStoreUnreachable, S3Access
from phlo.config.secrets import require_secret
from phlo.connect.model import ConnectCredential, ConnectEndpoint, secret_ref
from phlo.plugins import PluginMetadata, ResourceProviderPlugin, service_plugin_class

from phlo_s3.settings import (
    ACCESS_KEY_SECRET,
    PROVIDER,
    SECRET_KEY_SECRET,
    S3Bucket,
    bucket_from_config,
    generate_provides,
    selected,
)

if TYPE_CHECKING:
    from phlo.connect.context import ConnectContext

S3ServicePlugin = service_plugin_class(
    "S3ServicePlugin",
    name=PROVIDER,
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Amazon S3 or an S3-compatible service as the object store, outside the stack",
    author="phlo Team",
    tags=["storage", "s3", "cloud"],
    provides_generator=generate_provides,
)


def _project_bucket() -> S3Bucket:
    from phlo.config.env import resolve_project_root
    from phlo.config.project import load_project_config

    return bucket_from_config(load_project_config(resolve_project_root()))


class S3ObjectStore:
    """The project's bucket, for phlo code that reads or writes objects."""

    def addressing(self) -> ObjectStoreAddressing:
        """Where the data lives, from phlo.yaml."""
        return _project_bucket().addressing()

    def s3_access(self) -> S3Access:
        """The bucket's address and the project's keys to it."""
        from phlo.config.env import load_project_env

        env = load_project_env()
        return S3Access(
            endpoint=_project_bucket().endpoint,
            access_key=env.get(ACCESS_KEY_SECRET) or "",
            secret_key=env.get(SECRET_KEY_SECRET) or "",
            secret_name=SECRET_KEY_SECRET,
        )

    def to_sling_connection(self) -> dict[str, Any]:
        """A Sling S3 connection to the bucket, with the project's credentials."""
        from phlo.config.env import load_project_env

        bucket = _project_bucket()
        env = load_project_env()
        return {
            "type": "s3",
            "bucket": bucket.addressing().bucket,
            "endpoint": bucket.endpoint,
            "access_key_id": require_secret(env.get(ACCESS_KEY_SECRET), ACCESS_KEY_SECRET),
            "secret_access_key": require_secret(env.get(SECRET_KEY_SECRET), SECRET_KEY_SECRET),
            "region": bucket.region,
        }

    def check_access(self) -> str:
        """List the bucket's prefix with the project's credentials; say what failed."""
        from phlo.config.env import load_project_env

        bucket = _project_bucket()
        env = load_project_env()
        missing = [name for name in (ACCESS_KEY_SECRET, SECRET_KEY_SECRET) if not env.get(name)]
        if missing:
            raise ObjectStoreUnreachable(
                f"{', '.join(missing)} not set for the s3 object store",
                fix=f"Run phlo secrets set {missing[0]}.",
            )
        return check_bucket(bucket, env[ACCESS_KEY_SECRET], env[SECRET_KEY_SECRET])


def check_bucket(bucket: S3Bucket, access_key: str, secret_key: str) -> str:
    """Raise ObjectStoreUnreachable unless the bucket can be listed with these keys."""
    import s3fs
    from botocore.exceptions import EndpointConnectionError

    addressing = bucket.addressing()
    fs = s3fs.S3FileSystem(
        key=access_key,
        secret=secret_key,
        endpoint_url=bucket.endpoint,
        client_kwargs={"region_name": bucket.region},
        config_kwargs={
            "s3": {"addressing_style": "path" if bucket.path_style else "virtual"},
            "connect_timeout": 5,
            "read_timeout": 10,
            "retries": {"max_attempts": 1},
        },
        skip_instance_cache=True,
    )
    target = f"{addressing.bucket}/{addressing.prefix}".rstrip("/")
    try:
        fs.ls(target, refresh=True)
    except FileNotFoundError as exc:
        if addressing.prefix and fs.exists(addressing.bucket):
            # An empty prefix is fine: phlo writes the first object under it.
            return f"{bucket.root} reachable at {bucket.endpoint} (empty)"
        raise ObjectStoreUnreachable(
            f"Bucket {addressing.bucket} does not exist at {bucket.endpoint}",
            fix="Create the bucket first; phlo never creates a bucket outside the stack.",
        ) from exc
    except PermissionError as exc:
        raise ObjectStoreUnreachable(
            f"{bucket.endpoint} refused the project's credentials for {bucket.root}",
            fix=(
                "Check S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY, and that the identity "
                "may list, read, write and delete under the location."
            ),
        ) from exc
    except (EndpointConnectionError, OSError) as exc:
        raise ObjectStoreUnreachable(
            f"Could not reach {bucket.endpoint} from this machine",
            fix=(
                "If the endpoint is a service on the stack's own network, this is "
                "expected here; otherwise check the endpoint and network."
            ),
            local=False,
        ) from exc
    return f"{bucket.root} reachable at {bucket.endpoint}"


def _on_aws(host: str | None) -> bool:
    return bool(host) and (host or "").endswith(".amazonaws.com")


class S3ConnectEndpoint:
    """The project's bucket as a ``phlo connect`` endpoint, for Iceberg recipes.

    The bucket is outside the stack, so tools reach it at the address phlo.yaml
    names. They sign in with the project's own key pair unless the person hands
    out a narrower one.
    """

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        """The bucket's endpoint, or None when phlo.yaml picks another object store."""
        if not selected(context.config):
            return None
        bucket = bucket_from_config(context.config)
        address = urlsplit(bucket.endpoint)
        tls = address.scheme == "https"
        return ConnectEndpoint(
            name=PROVIDER,
            protocol="s3",
            title=f"S3 bucket {bucket.root}",
            url=bucket.endpoint,
            credential=ConnectCredential(
                sign_in="access_key",
                access="write",
                user=secret_ref(ACCESS_KEY_SECRET),
                secret=SECRET_KEY_SECRET,
            ),
            host=address.hostname,
            port=address.port or (443 if tls else 80),
            tls=tls,
            properties={
                "region": bucket.region,
                "path_style": "true" if bucket.path_style else "false",
                **({"cloud": "aws"} if _on_aws(address.hostname) else {}),
            },
            warnings=(
                "These are the project's own bucket keys: a tool holding them can change "
                "and delete every table file.",
            ),
            hints=(
                "For read-only access, create an identity that may only list and read "
                f"under {bucket.root} and give the tool its keys instead.",
            ),
        )


class S3ResourceProvider(ResourceProviderPlugin):
    """Registers the project's S3 bucket as the ``s3`` object store capability."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for the S3 resource provider."""
        return PluginMetadata(
            name=PROVIDER,
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Amazon S3 or an S3-compatible service as the object store",
            tags=["storage", "s3", "cloud"],
        )

    def get_resources(self) -> list[ResourceSpec]:
        """No generic resources: the bucket is exposed as an object store."""
        return []

    def get_connect_endpoints(self) -> list[ConnectEndpointSpec]:
        """Offer the bucket to tools reading Iceberg tables from outside the stack."""
        return [ConnectEndpointSpec(name=PROVIDER, provider=S3ConnectEndpoint())]

    def get_object_stores(self) -> list[ObjectStoreSpec]:
        """Return the ``s3`` object store; reading phlo.yaml waits until it is used."""
        return [
            ObjectStoreSpec(
                name=PROVIDER,
                provider=S3ObjectStore(),
                metadata={"storage_system": "s3", "type": "s3", "external": True},
            )
        ]

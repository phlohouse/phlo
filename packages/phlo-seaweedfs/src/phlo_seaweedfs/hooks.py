"""SeaweedFS service lifecycle hooks (invoked via ``python -m phlo_seaweedfs.hooks``).

``expire-uploads`` gives the lakehouse bucket a lifecycle rule that aborts multipart
uploads nobody finished. A process killed while it writes a table leaves its
parts behind, and SeaweedFS keeps them until a bucket rule says otherwise. Its
own daily lifecycle job then applies the rule. The hook is idempotent and
leaves a project's own rules alone.
"""

from __future__ import annotations

import sys
import time
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger

from phlo_seaweedfs.plugin import LAKE_BUCKET, SeaweedfsObjectStoreProvider
from phlo_seaweedfs.settings import get_settings

if TYPE_CHECKING:
    from collections.abc import Callable

logger = get_logger(__name__)

RULE_ID = "phlo-abort-unfinished-uploads"
ABORT_AFTER_DAYS = 1
READY_TIMEOUT_SECONDS = 30.0
RETRY_SECONDS = 1.0


def _client() -> Any:
    import botocore.session
    from botocore.config import Config

    access = SeaweedfsObjectStoreProvider().s3_access()
    return botocore.session.get_session().create_client(
        "s3",
        endpoint_url=access.endpoint,
        aws_access_key_id=access.access_key,
        aws_secret_access_key=access.secret_key,
        region_name=get_settings().s3_region,
        config=Config(
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=10,
            retries={"max_attempts": 1},
        ),
    )


def _covers_whole_bucket(rule: dict[str, Any]) -> bool:
    """Whether ``rule`` already aborts unfinished uploads anywhere in the bucket."""
    if rule.get("Status") != "Enabled" or not rule.get("AbortIncompleteMultipartUpload"):
        return False
    return not rule.get("Prefix") and not any((rule.get("Filter") or {}).values())


def expire_uploads(client: Any) -> bool:
    """Add the abort rule to the lakehouse bucket; return whether it had to be added."""
    from botocore.exceptions import ClientError

    try:
        rules = client.get_bucket_lifecycle_configuration(Bucket=LAKE_BUCKET).get("Rules", [])
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "NoSuchLifecycleConfiguration":
            raise
        rules = []
    if any(_covers_whole_bucket(rule) for rule in rules):
        return False
    # The API replaces the whole configuration, so the project's rules go back in.
    kept = [rule for rule in rules if rule.get("ID") != RULE_ID]
    client.put_bucket_lifecycle_configuration(
        Bucket=LAKE_BUCKET,
        LifecycleConfiguration={
            "Rules": [
                *kept,
                {
                    "ID": RULE_ID,
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": ABORT_AFTER_DAYS},
                },
            ]
        },
    )
    logger.info("seaweedfs_upload_expiry_set", bucket=LAKE_BUCKET, days=ABORT_AFTER_DAYS)
    return True


def main(
    argv: list[str] | None = None,
    *,
    client_factory: Callable[[], Any] = _client,
    timeout_seconds: float = READY_TIMEOUT_SECONDS,
) -> int:
    """Run the named hook, waiting for a gateway that is still starting."""
    from botocore.exceptions import BotoCoreError, ClientError

    arguments = sys.argv[1:] if argv is None else argv
    if arguments != ["expire-uploads"]:
        print("usage: python -m phlo_seaweedfs.hooks expire-uploads", file=sys.stderr)
        return 2
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            expire_uploads(client_factory())
            return 0
        except (BotoCoreError, ClientError) as exc:
            if time.monotonic() >= deadline:
                print(
                    f"unfinished uploads in {LAKE_BUCKET} will not be cleaned up: {exc}",
                    file=sys.stderr,
                )
                return 1
            time.sleep(RETRY_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())

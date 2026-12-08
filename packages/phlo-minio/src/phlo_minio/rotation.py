"""Check a rotated MinIO root password (``phlo secrets rotate MINIO_ROOT_PASSWORD``).

MinIO reads its root credentials when it starts, so rotation only restarts it
and its clients. This checks the restarted server accepts the new password and
refuses the old one. The password reaches ``mc`` through its environment, read
from standard input, never a command line.
"""

from __future__ import annotations

# The check runs on the container's own loopback address, so --insecure only
# skips verifying a certificate issued for another host name when TLS is on.
_LIST = (
    "IFS= read -r password; "
    "for scheme in http https; do "
    'MC_HOST_phlo="$scheme://$MINIO_ROOT_USER:$password@127.0.0.1:9000" '
    "mc --config-dir /tmp/phlo-rotation-mc --insecure ls phlo >/dev/null 2>&1 && exit 0; "
    "done; exit 1"
)


def verify_root_password(context) -> None:
    """The restarted MinIO accepts the new root password and refuses the old one."""
    context.check(
        context.exec(["sh", "-c", _LIST], input=context.new + "\n"),
        "signing in to MinIO with the new root password",
    )
    if context.exec(["sh", "-c", _LIST], input=context.old + "\n").returncode == 0:
        raise RuntimeError("MinIO still accepts the old root password")

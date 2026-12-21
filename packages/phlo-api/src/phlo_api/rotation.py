"""Rotate the API's keys (``phlo secrets rotate``).

``PHLO_NOTEBOOK_SCHEDULE_KEY``: keep notebook schedules running.

Each schedule carries the API's HMAC over itself and the notebook's code, and
the scheduler runs only schedules whose signature matches (see
``notebook_signing``). A new key alone would pause every schedule, so ``apply``
re-signs, with the new key, exactly the schedules the old key had signed. A
schedule whose signature was already invalid (its notebook was edited since) is
left alone and stays paused, as before.

``PHLO_V1_PREVIEW_PASSWORD_KEY``: the generated preview Trino's passwords are
derived from it (``preview_bootstrap``). ``apply`` re-derives the API's password
files and the server's hashes from the new key in a one-off API container, so
both sides agree when the stack restarts; ``verify`` signs in to the restarted
preview server with each new password, and checks the old key's are refused.
"""

from __future__ import annotations

from dataclasses import replace

from phlo_api import notebook_files as files
from phlo_api import notebook_signing as signing


def resign_notebook_schedules(context) -> None:
    """Re-sign every validly signed notebook schedule from ``context.old`` to ``context.new``."""
    summaries, _ = files.list_notebooks(context.root)
    for summary in summaries:
        try:
            document = files.read_notebook(context.root, summary.path)
        except (OSError, ValueError):
            continue
        schedule = document.settings.schedule
        if schedule is None or not signing.verify(context.old, document):
            continue
        signed = signing.sign(
            context.new, document.path, replace(schedule, signature=None), document
        )
        files.write_notebook(
            context.root,
            document.path,
            list(document.cells),
            document.digest,
            replace(document.settings, schedule=signed),
        )


# The API image's entrypoint runs ``exec "$@"`` after its own start-up steps.
_PREVIEW_ROTATE = ["python", "-m", "phlo_api.preview_bootstrap", "--rotate"]

_PREVIEW_CHECK = """
import base64, json, ssl, sys, urllib.error, urllib.request
from phlo_api.preview_bootstrap import derive_password
from phlo_api.settings import get_process_settings

old, new = sys.stdin.read().split("\\n")[:2]
settings = get_process_settings()
if not settings.phlo_v1_preview_state_dir or not settings.phlo_v1_preview_catalogs:
    sys.exit(0)
files = json.loads(settings.phlo_v1_preview_trino_password_files or "{}")
if not files or set(files) != set(json.loads(settings.phlo_v1_preview_catalogs)):
    sys.exit("the API's preview password files do not cover every preview environment")
tls = ssl.create_default_context(cafile=settings.phlo_v1_preview_trino_ca_file or None)
url = settings.phlo_v1_preview_trino_url.rstrip("/") + "/v1/statement"


def status(user, password):
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    request = urllib.request.Request(
        url,
        data=b"SELECT 1",
        method="POST",
        headers={"X-Trino-User": user, "Authorization": "Basic " + token},
    )
    try:
        return urllib.request.urlopen(request, context=tls, timeout=30).status
    except urllib.error.HTTPError as error:
        error.close()
        return error.code


for env, path in files.items():
    user = f"phlo_api_preview_{env}"
    with open(path, encoding="utf-8") as stream:
        password = stream.read().strip()
    if password != derive_password(new, env):
        sys.exit(f"{env}: the API's preview password is not derived from the new key")
    if status(user, password) != 200:
        sys.exit(f"{env}: the preview Trino does not accept the new password")
    if status(user, derive_password(old, env)) != 401:
        sys.exit(f"{env}: the preview Trino still accepts the old key's password")
"""


def rederive_query_preview_passwords(context) -> None:
    """Re-derive the preview Trino passwords and hashes from ``context.new``."""
    context.check(
        context.run(_PREVIEW_ROTATE, input=f"{context.new}\n"),
        "re-deriving the query preview passwords",
    )


def verify_query_preview_passwords(context) -> None:
    """The restarted preview Trino accepts each new password and refuses the old ones."""
    context.check(
        context.run(["python", "-c", _PREVIEW_CHECK], input=f"{context.old}\n{context.new}\n"),
        "signing in to the query preview with the new passwords",
    )

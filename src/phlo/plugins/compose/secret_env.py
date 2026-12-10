"""Deliver generated credentials to images that read them only from their environment.

A value in a service's Compose ``environment`` is stored in the container
configuration, so anyone who can run ``docker inspect`` reads it. Images that
accept a ``*_FILE`` variable or a configuration file get their credentials
through Compose secrets and configs declared in the service manifest. For the
rest, a manifest declares ``secret_env``: Compose copies those variables into
the container as a file that only the service user can read, and a small
entrypoint wrapper exports them just before it runs the image's own
entrypoint. The values then live only in that process's environment.

Manifest shape::

    secret_env:
      user: "10000:10001"            # the image's user; compose.user wins when set; defaults to root
      variables:
        DATABASE_URL: postgresql://phlo:${POSTGRES_PASSWORD:?...}@postgres:5432/phlo
      conditional_variables:         # delivered only when the trigger is set (not empty or off/false/0/no)
        MY_FEATURE_URL:
          MY_FEATURE_SECRET: ${MY_FEATURE_SECRET:-}

The service must declare ``compose.entrypoint`` and ``compose.command``
explicitly, because wrapping replaces the image's entrypoint.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Mapping, Sequence
from typing import Any

from phlo.config.project_secrets import RUNTIME_SECRETS_PATH

SECRET_ENV_PATH = "/run/secrets/phlo-secret-env"
# The project's own secrets file, for services that run project code and so
# need any credential the project defines (such as a source API key).
PROJECT_SECRETS_PATH = RUNTIME_SECRETS_PATH.as_posix()
PROJECT_SECRETS_NAME = "phlo-project-secrets"
# The CLI exports the project's secrets as one dotenv-formatted variable when
# it runs Compose; Compose copies it into the container as PROJECT_SECRETS_PATH.
PROJECT_SECRETS_VARIABLE = "PHLO_PROJECT_SECRETS"
# Set by the CLI to a digest of the project's environment files; see
# phlo.infrastructure.container_backend._export_secrets_revision.
SECRETS_REVISION_VARIABLE = "PHLO_SECRETS_REVISION"
SECRETS_REVISION_LABEL = "phlo.secrets-revision"


# Reads NAME=value lines without evaluating them, so a value may contain any
# character except a newline. The project file follows dotenv rules: comments,
# an optional `export ` prefix and one pair of surrounding quotes. The service
# file wins over the project file, and as with a Compose env_file neither
# replaces a variable the container already sets. A name the shell cannot
# export, such as a Quarkus property name, is passed through `env`.
# Runs outside a function so `set --` can prepend those to the command.
def _script(service_file_required: bool) -> str:
    service_file = SECRET_ENV_PATH
    if service_file_required:
        # Compose creates the file as the image's user. A service that starts
        # as root and drops to the host user (PHLO_RUNTIME_UID) is also exec'd
        # into as that user, so the file is handed to it.
        check = (
            f"if [ ! -r {service_file} ]; then\n"
            f"  echo 'phlo-secret-env: cannot read {service_file}' >&2\n  exit 1\nfi\n"
            'if [ -n "${PHLO_RUNTIME_UID:-}" ] && [ "$(id -u)" = 0 ]; then\n'
            f"  for phlo_file in {service_file} {PROJECT_SECRETS_PATH}; do\n"
            '    [ -f "$phlo_file" ] || continue\n'
            '    chown "$PHLO_RUNTIME_UID:${PHLO_RUNTIME_GID:-$PHLO_RUNTIME_UID}" "$phlo_file"'
            ' || { echo "phlo-secret-env: cannot hand $phlo_file to the runtime user" >&2;'
            " exit 1; }\n"
            "  done\n"
            "fi\n"
        )
    else:
        check = ""
    return f"""{check}phlo_via_env=
phlo_dotted=
# The service file is read first and the first value of a name wins, so it
# overrides the project file. Like a Compose env_file, neither file overrides
# a variable the container already sets: a port, or an override layer's value.
for phlo_file in {service_file} {PROJECT_SECRETS_PATH}; do
  [ -f "$phlo_file" ] || continue
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ''|'#'*) continue ;; 'export '*) line=${{line#export }} ;; esac
    case "$line" in *=*) ;; *) continue ;; esac
    key=${{line%%=*}}
    value=${{line#*=}}
    if [ "$phlo_file" = {PROJECT_SECRETS_PATH} ]; then
      case "$value" in
        '"'*'"') value=${{value#'"'}}; value=${{value%'"'}} ;;
        "'"*"'") value=${{value#"'"}}; value=${{value%"'"}} ;;
      esac
    fi
    case "$key" in
      '') continue ;;
      [0-9]*|*[!A-Za-z0-9_]*)
        # Property-style names the shell cannot export go through `env`.
        case " $phlo_dotted " in *" $key "*) continue ;; esac
        env | cut -d= -f1 | grep -qxF -- "$key" && continue
        set -- "$key=$value" "$@"
        phlo_dotted="$phlo_dotted $key"
        phlo_via_env=1 ;;
      *)
        eval "phlo_set=\\${{$key+x}}"
        [ -n "$phlo_set" ] && continue
        export "$key=$value" ;;
    esac
  done < "$phlo_file"
done
unset line key value phlo_file phlo_set phlo_dotted
if [ -n "$phlo_via_env" ]; then unset phlo_via_env; exec env "$@"; fi
unset phlo_via_env
exec "$@"
"""


# The entrypoint requires its file; a command run later with `exec` loads it
# when present, so it also works in a service that has none.
_LOADER_SCRIPT = _script(service_file_required=True)
_EXEC_SCRIPT = _script(service_file_required=False)
# Compose interpolates entrypoint strings; `$$` yields a literal `$`.
_LOADER = _LOADER_SCRIPT.replace("$", "$$")
# Shell names, plus the dotted and dashed property names some images read.
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


_ENTRYPOINT_PREFIX = ["/bin/sh", "-c", _LOADER, "phlo-secret-env"]


def wrapped_entrypoint_target(entrypoint: Any) -> list[str] | None:
    """The image entrypoint a generated secret_env wrapper runs, or None when
    ``entrypoint`` (as written in a generated Compose file) is not wrapped."""
    if not isinstance(entrypoint, list) or len(entrypoint) < len(_ENTRYPOINT_PREFIX):
        return None
    if entrypoint[:2] != _ENTRYPOINT_PREFIX[:2] or entrypoint[3] != _ENTRYPOINT_PREFIX[3]:
        return None
    return [str(item) for item in entrypoint[len(_ENTRYPOINT_PREFIX) :]]


def wrap_entrypoint(entrypoint: Any) -> list[str]:
    """Run ``entrypoint`` (a list, a shell-style string, or an already wrapped
    entrypoint) through the current secret_env wrapper."""
    target = wrapped_entrypoint_target(entrypoint)
    if target is None:
        target = shlex.split(entrypoint) if isinstance(entrypoint, str) else list(entrypoint)
    return [*_ENTRYPOINT_PREFIX, *(str(item) for item in target)]


def with_secret_env(command: Sequence[str]) -> list[str]:
    """Wrap a command run with ``exec`` in a running container so it sees the
    same credentials as the service's main process.

    The container needs ``/bin/sh``. Without a secret_env file the command runs
    unchanged.
    """
    return ["/bin/sh", "-c", _EXEC_SCRIPT, "phlo-secret-env", *command]


def display_command(argv: Sequence[str]) -> str:
    """Render a command for people, showing the exec loader as one word."""
    wrapper = with_secret_env([])
    shown = list(argv)
    for index in range(len(shown) - len(wrapper) + 1):
        if shown[index : index + len(wrapper)] == wrapper:
            shown[index : index + len(wrapper)] = ["phlo-secret-env"]
            break
    return shlex.join(shown)


def declares_secret_env(service_config: Mapping[str, Any]) -> bool:
    """Whether a generated Compose service gets its credentials through secret_env."""
    return any(
        isinstance(item, Mapping) and item.get("target") == SECRET_ENV_PATH
        for item in service_config.get("configs") or []
    )


def label_secrets_revision(service_config: dict[str, Any]) -> None:
    """Recreate a service that receives files when a credential changes.

    Compose does not recreate a container whose secret or config content
    changed, so the service carries a digest of the project's environment files.
    """
    if not service_config.get("secrets") and not service_config.get("configs"):
        return
    value = f"${{{SECRETS_REVISION_VARIABLE}:-}}"
    labels = service_config.setdefault("labels", {})
    if isinstance(labels, dict):
        labels[SECRETS_REVISION_LABEL] = value
    elif isinstance(labels, list):
        labels.append(f"{SECRETS_REVISION_LABEL}={value}")


def secret_file_owner(declared: Any, config: Mapping[str, Any]) -> tuple[str, str]:
    """The ``uid, gid`` a file Compose copies into the service should belong to."""
    return _owner(declared, config)


def _owner(declared: Any, config: Mapping[str, Any]) -> tuple[str, str]:
    # The user Compose runs the service as wins: on Linux the generator runs
    # some services as the host user rather than the image's own user.
    owner = str(config.get("user") or declared or "0:0")
    uid, _, gid = owner.partition(":")
    if not uid.isdigit() or (gid and not gid.isdigit()):
        raise ValueError(f"secret_env user must be numeric uid[:gid], got {owner!r}")
    return uid, gid or uid


def _as_list(value: Any, field: str, service: str) -> list[str]:
    if isinstance(value, str):
        return shlex.split(value)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return [str(item) for item in value]
    raise ValueError(f"{service}: secret_env requires an explicit compose.{field}")


def apply_secret_env(
    service: str, declaration: dict[str, Any], config: dict[str, Any]
) -> tuple[str, dict[str, str]]:
    """Wrap ``config``'s entrypoint and return the top-level Compose config to declare."""
    variables = declaration.get("variables")
    if not isinstance(variables, dict) or not variables:
        raise ValueError(f"{service}: secret_env.variables must be a non-empty mapping")
    variables = dict(variables)
    environment = config.get("environment")
    if isinstance(environment, dict):
        # A dev or user override may set a declared variable; its value wins,
        # but it still travels in the file rather than the container config.
        for name in set(environment) & set(variables):
            value = environment.pop(name)
            if value is not None:
                variables[name] = str(value)
    for name, value in variables.items():
        if not _NAME.match(str(name)) or not isinstance(value, str) or "\n" in value:
            raise ValueError(f"{service}: secret_env.{name} must be a one-line string")

    entrypoint = _as_list(config.get("entrypoint"), "entrypoint", service)
    command = _as_list(config.get("command"), "command", service) if "command" in config else []
    config["entrypoint"] = wrap_entrypoint(entrypoint)
    config["command"] = command

    uid, gid = _owner(declaration.get("user"), config)
    name = f"{service}-secret-env"
    config.setdefault("configs", []).append(
        {"source": name, "target": SECRET_ENV_PATH, "uid": uid, "gid": gid, "mode": 0o400}
    )
    content = "".join(f"{key}={value}\n" for key, value in variables.items())
    return name, {"content": content}


def main(argv: Sequence[str] | None = None) -> None:
    """Run a command with the service's credentials loaded, for tools that exec
    into a container where phlo is installed but cannot build the wrapper:
    ``python -m phlo.plugins.compose.secret_env <command> [args...]``.
    """
    import os
    import sys

    command = list(sys.argv[1:] if argv is None else argv)
    if not command:
        raise SystemExit("usage: python -m phlo.plugins.compose.secret_env <command> [args...]")
    wrapped = with_secret_env(command)
    os.execv(wrapped[0], wrapped)


if __name__ == "__main__":
    main()

"""The list itself: made from the API's routes and from the jobs a page may ask for.

An action takes one flat set of arguments. Where each one goes, whether in the address,
the query, a header or the body, is written down here and is nobody else's business.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Literal
from urllib.parse import quote

from fastapi import FastAPI
from phlo.hostjobs.kinds import KINDS, HostJobKind, UnknownHostJob, checked

from phlo_api.actions.kept import Gives
from phlo_api.actions.words import (
    AREAS,
    CHANGES,
    ELSEWHERE,
    KIND_AREAS,
    KINDS_THAT_ALWAYS_ASK,
    KINDS_THAT_END,
    KINDS_THAT_SHOW,
    NOT_OFFERED,
    ONLY_LOOKS,
    OWN_WAY,
    About,
)
from phlo_api.errors import NotFoundError, UnprocessableInputError
from phlo_api.route_table import app_routes
from phlo_api.security_manifest import HTTP_ROUTE_KEY_MANIFEST, OperationSpec

COMMAND, FILE = "command_run", "project_file_write"
# The route that asks the lakehouse's computer for a job.
_ASKS_THE_HOST = "v1_host_job_ask"
#: What phlo fills in itself, because a person's yes is the confirmation.
FILLED = frozenset({"idempotency_key", "confirmed", "confirm", "dry_run"})
#: What a person gives when they approve.
SIGNED = "signature_id"
_FILE_BODY = {
    "filename": {"type": "string", "description": "What the file is called, ending in .csv."},
    "text": {"type": "string", "description": "The whole file, as CSV with a header."},
}
_FREE_BODY = {
    "body": {"type": "object", "description": "What to send, as phlo-catalog's own API takes it."}
}
# Routes that read their body themselves, so nothing else says what it looks like.
_RAW: dict[str, dict[str, Any]] = {
    "v1_csv_upload": _FILE_BODY,
    "v1_file_table_file": _FILE_BODY,
    "v1_catalog_patch_asset": _FREE_BODY,
    "v1_catalog_proxy_post": _FREE_BODY,
    "v1_catalog_proxy_patch": _FREE_BODY,
}
# Fixed where the same route also does something harmless.
_FIXED: dict[str, dict[str, Any]] = {"v1_query_submit": {"read_only": False}}
_REFERS = re.compile(r'"#/components/schemas/([^"]+)"')

Runs = Literal["route", "look", "job", "command", "file"]


@dataclass(frozen=True)
class Action:
    """One thing that can be done."""

    name: str
    title: str
    does: str
    area: str
    # Changes nothing, so it runs at once.
    looks: bool
    ends: bool
    always_asks: bool
    gives_secret: bool
    # A review, which nobody can approve ahead.
    reviews: bool
    # What it takes, as JSON Schema.
    schema: dict[str, Any]
    # Arguments that a person gives when they approve, because they are secrets.
    secrets: tuple[Gives, ...]
    runs: Runs
    # The right that it takes. An address of the API, or for a job the one that asks for it.
    spec: OperationSpec
    method: str = "GET"
    path: str = ""
    # The job of the lakehouse's computer.
    kind: str | None = None
    route: Any = field(default=None, repr=False, compare=False)

    @cached_property
    def takes(self) -> frozenset[str]:
        return frozenset(self.schema.get("properties", ())) | self.secret_names

    @cached_property
    def secret_names(self) -> frozenset[str]:
        return frozenset(one.name for one in self.secrets)

    @cached_property
    def body_fields(self) -> frozenset[str]:
        """Every field of the request's body, also those that phlo fills in."""
        body = getattr(self.route, "body_field", None)
        model = getattr(getattr(body, "field_info", None), "annotation", None)
        return frozenset(getattr(model, "model_fields", ()))

    @property
    def can_try(self) -> bool:
        """Whether the route can say what it would do without doing it."""
        return "dry_run" in self.body_fields


@dataclass(frozen=True)
class Call:
    """One request to the API, made of an action and its arguments."""

    method: str
    path: str
    path_params: dict[str, str]
    query: list[tuple[str, str]]
    headers: dict[str, str]
    # JSON, or the text of a file.
    body: Any = None
    text: bool = False


Catalogue = Mapping[str, Action]


def catalogue(app: FastAPI) -> Catalogue:
    """Every action of this API, by name. Made once, because the routes stay as they are."""
    known = getattr(app.state, "actions", None)
    if known is None:
        known = app.state.actions = {
            action.name: action for action in sorted(_all(app), key=lambda one: one.name)
        }
    return known


def the_action(app: FastAPI, name: str) -> Action:
    """The action called ``name``, or a refusal that says where to look."""
    found = catalogue(app).get(name)
    if found is not None:
        return found
    if why := NOT_OFFERED.get(name) or NOT_OFFERED.get(f"v1_{name}"):
        raise NotFoundError(f"{name} is not for an agent. {why}")
    raise NotFoundError(f"There is no action called {name}. Search the list for it.")


def plain_name(operation: str) -> str:
    """What the action of a route is called."""
    return operation.removeprefix("v1_")


# -- making the list -----------------------------------------------------------------------


def _all(app: FastAPI) -> Iterable[Action]:
    openapi = app.openapi()
    shapes = openapi.get("components", {}).get("schemas", {})
    asks: OperationSpec | None = None
    for entry in app_routes(app):
        for method in entry.methods - {"HEAD", "OPTIONS"}:
            spec = HTTP_ROUTE_KEY_MANIFEST.get((method, entry.path))
            if spec is not None and spec.operation_name == _ASKS_THE_HOST:
                asks = spec
            # Pages such as the API's own documentation are not described.
            path = re.sub(r":path}", "}", entry.path)
            said = openapi["paths"].get(path, {}).get(method.lower())
            if spec is None or said is None or spec.operation_name in NOT_OFFERED:
                continue
            yield _of_route(entry.route, entry.path, method, spec, said, shapes)
    if asks is None:
        return
    for kind in KINDS.values():
        if kind.name not in OWN_WAY and kind.name not in NOT_OFFERED:
            yield _of_kind(kind, asks)
    yield _command(asks)
    yield _file(asks)


def _of_route(
    route: Any,
    path: str,
    method: str,
    spec: OperationSpec,
    said: Mapping[str, Any],
    shapes: Mapping[str, Any],
) -> Action:
    operation = spec.operation_name
    does = " ".join(str(said.get("description") or said.get("summary") or "").split()).replace(
        "``", "`"
    )
    about = CHANGES.get(operation) or About(_first_sentence(does))
    return Action(
        name=plain_name(operation),
        title=about.title,
        does=does,
        area=AREAS.get(next(iter(said.get("tags", ())), ""), ELSEWHERE),
        looks=method == "GET" or operation in ONLY_LOOKS,
        ends=about.ends,
        always_asks=about.always_asks,
        gives_secret=about.gives_secret,
        reviews=about.reviews,
        schema=_schema(operation, said, shapes),
        secrets=(),
        runs="route",
        spec=spec,
        method=method,
        path=path,
        route=route,
    )


def _first_sentence(text: str) -> str:
    return text.split(". ")[0].rstrip(".")


def _schema(operation: str, said: Mapping[str, Any], shapes: Mapping[str, Any]) -> dict[str, Any]:
    """Address, query, headers and body as one flat object."""
    given: dict[str, Any] = {}
    needed: list[str] = []
    hidden = FILLED | {SIGNED} | set(_FIXED.get(operation, ()))

    def take(name: str, shape: Mapping[str, Any], required: bool) -> None:
        if name in hidden or name in given:
            return
        given[name] = {key: value for key, value in shape.items() if key != "title"}
        if required:
            needed.append(name)

    for one in said.get("parameters", ()):
        shape = dict(one["schema"])
        if one["in"] == "header":
            shape = {
                **shape,
                "description": "The version that this was read at. It is refused when newer.",
            }
        take(argument_of(one["name"]), shape, one.get("required", False))
    if operation in _RAW:
        for name, shape in _RAW[operation].items():
            take(name, shape, True)
    for content in said.get("requestBody", {}).get("content", {}).values():
        body = content["schema"]
        if "$ref" in body:
            body = shapes[body["$ref"].rsplit("/", 1)[-1]]
        for name, shape in body.get("properties", {}).items():
            take(name, shape, name in body.get("required", ()))
    return _whole({"type": "object", "properties": given, "required": needed}, shapes)


def argument_of(name: str) -> str:
    """What an argument is called that the API takes under a header's name."""
    if name == "If-Match":
        return "version"
    return name.lower().replace("-", "_")


def _whole(schema: dict[str, Any], shapes: Mapping[str, Any]) -> dict[str, Any]:
    """The schema with everything that it refers to."""
    needs: dict[str, Any] = {}
    waiting = _REFERS.findall(json.dumps(schema))
    while waiting:
        name = waiting.pop()
        if name not in needs:
            needs[name] = shapes[name]
            waiting += _REFERS.findall(json.dumps(shapes[name]))
    if needs:
        schema = {**schema, "$defs": needs}
    return json.loads(_REFERS.sub(r'"#/$defs/\1"', json.dumps(schema)))


def _of_kind(kind: HostJobKind, asks: OperationSpec) -> Action:
    shape = kind.details.model_json_schema()
    secrets = tuple(
        Gives(
            name=name,
            label=one["title"],
            kind="password",
            required=name in shape.get("required", ()),
            help=one.get("description"),
        )
        for name, one in shape.get("properties", {}).items()
        if '"password"' in json.dumps(one)
    )
    secret = {one.name for one in secrets}
    schema = {
        **shape,
        "properties": {
            name: {key: value for key, value in one.items() if key != "title"}
            for name, one in shape.get("properties", {}).items()
            if name not in secret
        },
        "required": [name for name in shape.get("required", ()) if name not in secret],
    }
    does = f"{kind.title}, on the lakehouse's computer."
    if kind.details.model_fields and (about := " ".join((kind.details.__doc__ or "").split())):
        does += f" It takes: {about[0].lower()}{about[1:]}"
    return Action(
        name=kind.name,
        title=kind.title,
        does=does,
        area=KIND_AREAS.get(kind.name.partition(".")[0], ELSEWHERE),
        looks=kind.looks or kind.name in KINDS_THAT_SHOW,
        ends=kind.name in KINDS_THAT_END,
        always_asks=bool(secrets) or kind.only_here or kind.name in KINDS_THAT_ALWAYS_ASK,
        gives_secret=False,
        reviews=False,
        schema={key: value for key, value in schema.items() if key not in {"title", "description"}},
        secrets=secrets,
        runs="look" if kind.looks else "job",
        spec=asks,
        method="POST",
        kind=kind.name,
    )


def _command(asks: OperationSpec) -> Action:
    return Action(
        name=COMMAND,
        title="Run a command",
        does=(
            "Run a command in the project's folder on the lakehouse's computer, as in a terminal: "
            "any `phlo` command, or git. It works only when the person approves it on that "
            "computer, and may take ten minutes."
        ),
        area="This computer",
        looks=False,
        ends=True,
        always_asks=True,
        gives_secret=False,
        reviews=False,
        schema={
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "maxLength": 4000,
                    "description": "Such as `phlo services logs trino`. Nobody can answer a prompt.",
                }
            },
            "required": ["command"],
        },
        secrets=(),
        runs="command",
        spec=asks,
        method="POST",
        kind="commands.run",
    )


def _file(asks: OperationSpec) -> Action:
    return Action(
        name=FILE,
        title="Change a file of the project",
        does=(
            "Write a file of the project's code, make a new one, or delete it. It is refused when "
            "the file changed after this was asked, and put back when the project no longer loads. "
            "`change_create` is for a model, because a person can try and review that first."
        ),
        area="Files and sources",
        looks=False,
        ends=False,
        always_asks=True,
        gives_secret=False,
        reviews=False,
        schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "From the project's folder."},
                "content": {
                    "anyOf": [{"type": "string", "maxLength": 128 * 1024}, {"type": "null"}],
                    "description": "The whole new text, or null to delete the file.",
                },
            },
            "required": ["path", "content"],
        },
        secrets=(),
        runs="file",
        spec=asks,
        method="POST",
        kind="files.write",
    )


# -- using it ------------------------------------------------------------------------------


def call_of(action: Action, given: Mapping[str, Any], *, key: str, dry_run: bool = False) -> Call:
    """The request that does ``action``. Refuses arguments that do not fit, by name."""
    _no_strangers(action, given)
    if action.kind is not None:
        return _job_call(action, given)
    problems: list[str] = []
    takes = action.route.dependant
    path_params: dict[str, str] = {}
    path = action.path
    for one in takes.path_params:
        value = _fits(one, given.get(one.alias), one.alias in given, problems)
        if value is None:
            continue
        path_params[one.alias] = str(value)
        whole = f"{{{one.alias}:path}}"
        path = path.replace(whole, quote(str(value).strip("/"), safe="/"))
        path = path.replace(f"{{{one.alias}}}", quote(str(value), safe=""))
    query: list[tuple[str, str]] = []
    for one in takes.query_params:
        if one.alias not in given:
            _fits(one, None, False, problems)
        elif given[one.alias] is not None:
            _fits(one, given[one.alias], True, problems)
            values = given[one.alias] if isinstance(given[one.alias], list) else [given[one.alias]]
            query += [(one.alias, _written(value)) for value in values]
    headers: dict[str, str] = {}
    for one in takes.header_params:
        name = argument_of(one.alias)
        if name == "idempotency_key":
            headers["Idempotency-Key"] = key
        elif given.get(name) is not None:
            headers[one.alias] = _written(given[name])
        else:
            _fits(one, None, False, problems)
    body, text = _body(action, given, key, dry_run, headers, problems)
    if problems:
        raise UnprocessableInputError(f"{action.name}: " + "; ".join(problems))
    return Call(action.method, path, path_params, query, headers, body, text)


def _no_strangers(action: Action, given: Mapping[str, Any]) -> None:
    if unknown := sorted(given.keys() - action.takes - {SIGNED}):
        takes = ", ".join(sorted(action.takes)) or "nothing"
        raise UnprocessableInputError(
            f"{action.name} takes no {', '.join(unknown)}. It takes {takes}."
        )


def _written(value: Any) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def _fits(one: Any, value: Any, there: bool, problems: list[str]) -> Any:
    """The value of one argument in the address, or None with the problem written down."""
    if not there:
        if one.field_info.is_required():
            problems.append(f"{argument_of(one.alias)}: it is needed")
        return None
    found, errors = one.validate(value, {}, loc=(one.alias,))
    problems += [f"{one.alias}: {error['msg']}" for error in errors or ()]
    return found


def _body(
    action: Action,
    given: Mapping[str, Any],
    key: str,
    dry_run: bool,
    headers: dict[str, str],
    problems: list[str],
) -> tuple[Any, bool]:
    operation = action.spec.operation_name
    if (raw := _RAW.get(operation)) is not None:
        problems += [f"{name}: it is needed" for name in raw if name not in given]
        if raw is _FREE_BODY:
            return given.get("body"), False
        headers["x-phlo-upload-name"] = quote(str(given.get("filename", "")))
        headers["Content-Type"] = "text/csv"
        return str(given.get("text", "")), True
    if (whole := action.route.body_field) is None:
        return None, False
    filled = {"idempotency_key": key, "confirmed": True, "confirm": True, "dry_run": dry_run}
    # Trying it out needs nobody's yes.
    if dry_run:
        filled |= {"confirmed": False}
    body = {
        **{name: value for name, value in filled.items() if name in action.body_fields},
        **{name: value for name, value in given.items() if name in action.body_fields},
        **_FIXED.get(operation, {}),
    }
    # The signature comes when a person approves. Everything else has to fit now.
    _, errors = whole.validate(body, {}, loc=())
    problems += [
        f"{'.'.join(str(part) for part in error['loc']) or 'it'}: {error['msg']}"
        for error in errors or ()
        if error["loc"][:1] != (SIGNED,)
    ]
    return body, False


def _job_call(action: Action, given: Mapping[str, Any]) -> Call:
    assert action.kind is not None
    if action.kind not in KINDS or action.runs == "file":
        if missing := [name for name in action.schema["required"] if name not in given]:
            raise UnprocessableInputError(f"{action.name}: {', '.join(missing)} is needed")
    else:
        # A secret comes later. Something stands in for it, so that the rest can be looked at.
        stand_ins = {
            one.name: "given later"
            for one in action.secrets
            if one.required and one.name not in given
        }
        try:
            checked(action.kind, {**stand_ins, **given})
        except UnknownHostJob as exc:
            raise UnprocessableInputError(f"{action.name}: {exc}") from exc
    details = {name: value for name, value in given.items() if name != SIGNED}
    return Call("POST", "/api/v1/host-jobs", {}, [], {}, {"kind": action.kind, "details": details})


def found_by(actions: Iterable[Action], words: str) -> list[Action]:
    """Those that the words fit, the best first."""
    wanted = [word for word in re.split(r"[^a-z0-9]+", words.casefold()) if len(word) > 1]
    if not wanted:
        return list(actions)

    def fits(action: Action) -> int:
        named = re.split(r"[^a-z0-9]+", f"{action.name} {action.title}".casefold())
        told = f"{action.does} {action.area}".casefold()
        score = 0
        for word in wanted:
            stem = word[:-1] if word.endswith("s") and len(word) > 3 else word
            if any(one.startswith(stem) for one in named):
                score += 3
            elif stem in told:
                score += 1
        return score

    scored = [(fits(action), action) for action in actions]
    return [action for score, action in sorted(scored, key=lambda one: -one[0]) if score]

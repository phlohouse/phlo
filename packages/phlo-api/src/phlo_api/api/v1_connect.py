"""How tools outside the stack connect to it, over ``/api/v1/connect``.

The same plan as ``phlo connect``: the endpoints the project's packages publish
and, for each known tool, the values and steps to connect it. Secret values
never leave the API: a recipe names the project secret that holds a password
or key (``<NAME>``), and the CLI fills it in on request. When the API runs in a
container, paths are relative to the project folder, because the API cannot see
where the project is on the reader's machine.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from phlo.config.network import inside_container
from phlo.connect import ClientEntry, ConnectEndpoint, connect_plan, fill_secrets

from phlo_api.api.operation_controls import project_root
from phlo_api.api.v1 import _target
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 connect"])


class ConnectCredentialView(WireModel):
    sign_in: Literal["none", "password", "token", "access_key", "file"]
    access: Literal["read", "write"]
    user: str | None = None
    secret: str | None = None


class ConnectEndpointView(WireModel):
    name: str
    protocol: str
    title: str
    url: str
    credential: ConnectCredentialView
    host: str | None = None
    port: int | None = None
    tls: bool
    properties: dict[str, str]
    ca_file: str | None = None
    warnings: list[str]
    hints: list[str]


class RecipeFieldView(WireModel):
    label: str
    value: str


class ClientRecipeView(WireModel):
    endpoint: str
    steps: list[str]
    fields: list[RecipeFieldView]
    snippet: str | None = None
    snippet_language: str | None = None
    notes: list[str]
    secrets: list[str]


class ConnectClientView(WireModel):
    name: str
    title: str
    category: Literal["bi", "sql", "engine"]
    protocols: list[str]
    description: str
    docs_url: str | None = None
    recipe: ClientRecipeView | None = None
    unavailable: str | None = None
    advice: str | None = None


class ConnectPlanView(WireModel):
    env: Environment
    endpoints: list[ConnectEndpointView]
    clients: list[ConnectClientView]
    reader: bool
    query_auth: bool
    problems: list[str]


def _endpoint(endpoint: ConnectEndpoint) -> ConnectEndpointView:
    credential = endpoint.credential
    return ConnectEndpointView(
        name=endpoint.name,
        protocol=endpoint.protocol,
        title=endpoint.title,
        url=fill_secrets(endpoint.url),
        credential=ConnectCredentialView(
            sign_in=credential.sign_in,
            access=credential.access,
            # A key ID kept as a project secret shows as <NAME>, never its value.
            user=fill_secrets(credential.user) if credential.user else None,
            secret=credential.secret,
        ),
        host=endpoint.host,
        port=endpoint.port,
        tls=endpoint.tls,
        properties=dict(endpoint.properties),
        ca_file=endpoint.ca_file,
        warnings=list(endpoint.warnings),
        hints=list(endpoint.hints),
    )


def _client(entry: ClientEntry) -> ConnectClientView:
    client = entry.client
    recipe = None
    if entry.recipe is not None:
        recipe = ClientRecipeView(
            endpoint=entry.recipe.endpoint,
            steps=[fill_secrets(step) for step in entry.recipe.steps],
            fields=[
                RecipeFieldView(label=item.label, value=fill_secrets(item.value))
                for item in entry.recipe.fields
            ],
            snippet=fill_secrets(entry.recipe.snippet) if entry.recipe.snippet else None,
            snippet_language=entry.recipe.snippet_language,
            notes=list(entry.recipe.notes),
            secrets=entry.recipe.secrets(),
        )
    return ConnectClientView(
        name=client.name,
        title=client.title,
        category=client.category,
        protocols=list(client.protocols),
        description=entry.description,
        docs_url=entry.docs_url,
        recipe=recipe,
        unavailable=entry.unavailable,
        advice=entry.advice,
    )


@router.get("/connect", response_model=ConnectPlanView)
async def v1_connect_plan(request: Request, env: Environment) -> ConnectPlanView:
    """The project's endpoints for outside tools, and each tool's way in (no secrets)."""
    _target(request, env)
    plan = connect_plan(project_root(), show_paths_relative=inside_container())
    return ConnectPlanView(
        env=env,
        endpoints=[_endpoint(endpoint) for endpoint in plan.endpoints],
        clients=[_client(entry) for entry in plan.clients],
        reader=plan.reader_requested,
        query_auth=plan.query_auth,
        problems=list(plan.problems),
    )

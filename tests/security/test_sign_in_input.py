"""Sign-in must refuse what it cannot read, and never repeat a secret.

Whoever sends a request chooses every character of it, before anyone knows who they are. So the
providers are called with anything at all: they answer, never raise, and let in only the one text
that is the secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import traceback

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from phlo.capabilities import AuthPrincipal, RequestContext, clear_all_capabilities
from phlo.capabilities.authentication import (
    JWTAuthenticationProvider,
    ProxyAuthenticationProvider,
    ServiceTokenAuthenticationProvider,
    StaticAuthenticationProvider,
    register_default_capability_providers,
)
from phlo.capabilities.registry import get_capability_registry
from phlo.infrastructure import clear_config_cache
from phlo.security.service_identity import validate_service_token

SECRET = "s3cret-token"
# A server hands a header on as latin-1.
HEADER = st.text(st.characters(max_codepoint=255), max_size=40)
PROVIDERS = {
    "static": StaticAuthenticationProvider({SECRET: {"subject": "ana"}}),
    "service": ServiceTokenAuthenticationProvider({SECRET: {"subject": "loader"}}),
    "jwt": JWTAuthenticationProvider(secret=SECRET),
}


def _request(**headers: str) -> RequestContext:
    named = {name.replace("_", "-"): value for name, value in headers.items()}
    return RequestContext(headers=named, cookies={}, query_params={}, remote_addr="127.0.0.1")


@pytest.mark.parametrize("name", PROVIDERS)
@given(token=HEADER | HEADER.map(lambda text: f"{text}.{text}.{text}"))
@example(token="é")
@example(token="a.b.é")
def test_only_the_secret_itself_lets_anyone_in(name, token):
    result = PROVIDERS[name].authenticate(_request(authorization=f"Bearer {token}"))
    assert result.authenticated is (token == SECRET and name != "jwt")
    assert (result.principal is not None) is result.authenticated


def _signature(secret: str, *parts: str) -> str:
    return hmac.new(secret.encode(), ":".join(parts).encode(), hashlib.sha256).hexdigest()


@given(signature=HEADER, moment=HEADER)
@example(signature="é", moment="now")
def test_only_a_signed_request_of_the_proxy_is_believed(signature, moment):
    provider = ProxyAuthenticationProvider(shared_secret=SECRET)
    now = str(int(time.time()))
    for stamp, signed in ((moment, signature), (now, signature)):
        request = _request(
            x_remote_user="ana", x_phlo_proxy_signature=signed, x_phlo_proxy_timestamp=stamp
        )
        assert not provider.authenticate(request).authenticated
    right = _signature(SECRET, now, "127.0.0.1", "", "ana", "", "")
    request = _request(
        x_remote_user="ana", x_phlo_proxy_signature=right, x_phlo_proxy_timestamp=now
    )
    assert provider.authenticate(request).authenticated


@given(signature=HEADER)
@example(signature="é")
def test_a_service_token_with_a_wrong_signature_is_refused(signature):
    monkey = pytest.MonkeyPatch()
    with monkey.context() as patch:
        patch.setenv("PHLO_SERVICE_SECRET", SECRET)
        assert validate_service_token(f"loader:{int(time.time())}:once:{signature}") is None


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Writes phlo.yaml, sets variables and registers the providers they ask for."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    def register(yaml: str = "", **variables: str) -> dict[str, object]:
        (tmp_path / "phlo.yaml").write_text(f"name: shop\n{yaml}", encoding="utf-8")
        for name, value in variables.items():
            monkeypatch.setenv(name, value)
        clear_config_cache()
        clear_all_capabilities()
        register_default_capability_providers()
        found = get_capability_registry().list("authentication_provider")
        return {spec.name: spec.provider for spec in found}

    yield register
    clear_all_capabilities()
    clear_config_cache()


@pytest.mark.parametrize(
    ("yaml", "variables"),
    [
        (f"authentication: {{static: {{users: {{{SECRET}: ana}}}}}}\n", {}),
        (f"authentication: {{service_token: {{tokens: {{{SECRET}: loader}}}}}}\n", {}),
        ("", {"PHLO_AUTH_SERVICE_TOKENS": json.dumps({SECRET: "loader"})}),
        ("", {"PHLO_AUTH_SERVICE_TOKENS": json.dumps({SECRET: {"subject": " "}})}),
        ("", {"PHLO_AUTH_STATIC_USERS": json.dumps({SECRET: "ana"})}),
        ("", {"PHLO_AUTH_STATIC_USERS": json.dumps({SECRET: {"email": "ana@shop"}})}),
        ("", {"PHLO_AUTH_STATIC_USERS": f'{{"{SECRET}": '}),
        ("", {"PHLO_AUTH_SERVICE_TOKENS": f'{{"{SECRET}": '}),
        ("", {"PHLO_AUTH_SERVICE_TOKENS": json.dumps([SECRET])}),
    ],
)
def test_wrong_settings_stop_phlo_without_showing_the_secret(settings, yaml, variables):
    with pytest.raises(ValueError) as refused:
        settings(yaml, **variables)
    assert SECRET not in str(refused.value)
    assert all(
        SECRET not in line for line in traceback.format_exception_only(refused.type, refused.value)
    )


def test_static_users_that_cannot_be_read_do_not_leave_the_old_ones_in(settings):
    old = f"authentication: {{static: {{users: {{{SECRET}: {{subject: ana}}}}}}}}\n"
    assert set(settings(old)) == {"static"}
    with pytest.raises(ValueError, match="PHLO_AUTH_STATIC_USERS must be valid JSON"):
        settings(old, PHLO_AUTH_STATIC_USERS="{")


@pytest.mark.parametrize(
    "yaml",
    [
        "authentication: {static: [ana]}\n",
        "authentication: {static: {users: [ana]}}\n",
        "authentication: {static: {users: {'': {subject: ana}}}}\n",
        "authentication: {static: {dev_mode: 'yes'}}\n",
        "authentication: {static: {enabled: 1}}\n",
        "authentication: {proxy: {trusted_proxies: 10.0.0.0/8}}\n",
        "authentication: {proxy: {trusted_proxies: [10]}}\n",
        "authentication: {proxy: {trusted_proxies: ['']}}\n",
        "authentication: {proxy: {header_subject: 1}}\n",
        "authentication: {proxy: {header_subject: ' '}}\n",
        "authentication: {jwt: {secret: x, leeway_seconds: soon}}\n",
    ],
)
def test_a_setting_of_the_wrong_kind_is_refused_and_named(settings, yaml):
    with pytest.raises(ValueError, match="authentication|PHLO_AUTH|service_token"):
        settings(yaml)


def test_each_provider_is_off_until_it_is_set_up_and_can_be_turned_off(settings):
    assert settings() == {}
    everything = (
        "authentication:\n"
        "  static: {users: {a: {subject: ana}}}\n"
        "  proxy: {trusted_proxies: [10.0.0.7], header_subject: X-Who}\n"
        "  service_token: {tokens: {b: {subject: loader}}}\n"
        "  jwt: {secret: c}\n"
    )
    assert set(settings(everything)) == {"static", "proxy", "service_token", "jwt"}
    off = {f"PHLO_AUTH_{name}_ENABLED": "false" for name in ("STATIC", "PROXY", "SERVICE", "JWT")}
    assert settings(everything, **off) == {}


def test_a_provider_that_phlo_yaml_turns_off_stays_off(settings):
    off = "authentication: {static: {enabled: false, users: {a: {subject: ana}}}}\n"
    assert settings(off) == {}


def test_jwt_without_a_way_to_check_tokens_is_not_registered(settings):
    assert settings("authentication: {jwt: {enabled: true}}\n") == {}


def test_the_proxy_can_be_one_host_and_name_the_user_in_its_own_header(settings):
    proxy = settings(
        "authentication: {proxy: {trusted_proxies: [10.0.0.7], header_subject: X-Who}}\n"
    )["proxy"]
    who = {"x-who": "ana"}

    def asked_from(address: str | None):
        return proxy.current_principal(
            RequestContext(headers=who, cookies={}, query_params={}, remote_addr=address)
        )

    assert asked_from("10.0.0.7") == AuthPrincipal(
        subject="ana", principal_type="user", email=None, attributes={"source": "proxy"}
    )
    for address in ("10.0.0.70", "10.0.0.8", "127.0.0.1", "somewhere", None):
        assert asked_from(address) is None


@pytest.mark.parametrize("provider", PROVIDERS.values(), ids=PROVIDERS)
def test_who_is_asking_is_nobody_without_a_token(provider):
    assert provider.current_principal(_request()) is None


@pytest.mark.parametrize(
    "arguments",
    [
        {"secret": "a", "jwks_url": "https://id/keys", "issuer": "i", "audience": "a"},
        {"jwks_url": "https://id/keys", "audience": "a"},
        {"jwks_url": "https://id/keys", "issuer": "i"},
        {},
    ],
)
def test_jwt_needs_one_way_to_check_and_who_a_public_key_speaks_for(arguments):
    with pytest.raises(ValueError):
        JWTAuthenticationProvider(**arguments)


@pytest.mark.parametrize(
    ("written", "groups"),
    [("admin", ("admin",)), ("a, b", ("a", "b")), (["a", " b "], ("a", "b")), (None, ()), (7, ())],
)
def test_groups_can_be_one_name_a_list_or_left_empty(written, groups):
    """One name used to become a group for each of its letters, and none an error on every request."""
    user = {SECRET: {"subject": "ana", "groups": written}}
    for provider in (StaticAuthenticationProvider(user), ServiceTokenAuthenticationProvider(user)):
        assert provider.validate_token(SECRET).principal.groups == groups


def _signed(payload: object) -> str:
    def part(value: object) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    text = f"{part({'alg': 'HS256'})}.{part(payload)}"
    digest = hmac.new(SECRET.encode(), text.encode(), hashlib.sha256).digest()
    return f"{text}.{base64.urlsafe_b64encode(digest).rstrip(b'=').decode()}"


@pytest.mark.parametrize("payload", ["ana", ["ana"], None, 7])
def test_a_signed_token_without_claims_is_refused(payload):
    assert PROVIDERS["jwt"].validate_token(_signed(payload)) is None


@pytest.mark.parametrize(("wait", "valid"), [(0, True), (30, True), (3600, False), ("soon", False)])
def test_a_token_does_not_count_before_its_time(wait, valid):
    now = time.time()
    start = now + wait if isinstance(wait, int) else wait
    claims = {"sub": "ana", "exp": now + 7200, "iat": now, "nbf": start}
    assert (PROVIDERS["jwt"].validate_token(_signed(claims)) is not None) is valid

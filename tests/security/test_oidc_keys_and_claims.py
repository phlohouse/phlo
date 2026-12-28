"""What the check of tokens from a sign-in service does with odd keys, odd claims and a service that is down."""

from __future__ import annotations

import base64
import json
import time
from types import SimpleNamespace
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from phlo.security.oidc_identity import OIDCIdentityValidator, OIDCVerificationUnavailable

KEYS = {name: rsa.generate_private_key(public_exponent=65537, key_size=2048) for name in "ab"}
WEAK = rsa.generate_private_key(public_exponent=65537, key_size=1024)
HTTPS = {"issuer": "https://id.test", "audience": "phlo", "jwks_url": "https://id.test/keys"}


def _b64(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def public(kid: Any, key: rsa.RSAPrivateKey | None = None, **more: Any) -> dict[str, Any]:
    numbers = (key or KEYS[kid]).public_key().public_numbers()
    entry = {"kty": "RSA", "kid": kid, "alg": "RS256", "use": "sig"}
    entry |= {"n": _b64(numbers.n), "e": _b64(numbers.e)}
    return {name: value for name, value in (entry | more).items() if value is not None}


class SignInService:
    """Its page of keys, and a clock that the test moves."""

    def __init__(self) -> None:
        self.now, self.asked, self.status = 1000.0, 0, 200
        self.body: bytes | None = None
        self.keys: list[Any] = [public("a")]
        self.down = False

    def stream(self, method: str, url: str, **options: Any) -> Any:
        self.asked += 1
        self.options = options
        if self.down:
            raise httpx.ConnectError("no route")
        body = self.body if self.body is not None else json.dumps({"keys": self.keys}).encode()

        def answer(_: httpx.Request) -> httpx.Response:
            return httpx.Response(self.status, content=body, headers={"location": "https://x.test"})

        client = httpx.Client(transport=httpx.MockTransport(answer))
        return client.stream(method, url)

    def validator(self, **more: Any) -> OIDCIdentityValidator:
        return OIDCIdentityValidator(**(HTTPS | {"stream": self.stream} | more))


@pytest.fixture
def service(monkeypatch):
    service = SignInService()
    clock = SimpleNamespace(monotonic=lambda: service.now)
    monkeypatch.setattr("phlo.security.oidc_identity.time", clock)
    return service


def token(kid: Any = "a", key: rsa.RSAPrivateKey | None = None, **claims: Any) -> str:
    now = int(time.time())
    said = {"iss": "https://id.test", "aud": "phlo", "sub": "ana", "iat": now, "exp": now + 60}
    said = {name: value for name, value in (said | claims).items() if value is not None}
    headers = {} if kid is None else {"kid": kid}
    return jwt.encode(said, key or KEYS.get(kid, KEYS["a"]), algorithm="RS256", headers=headers)


@pytest.mark.parametrize(
    "keys",
    [
        # Microsoft Entra names no algorithm.
        [public("a", alg=None)],
        [public("a", use=None)],
        [public("a", key_ops=["verify"])],
        [{"kty": "EC", "kid": "z", "crv": "P-256"}, public("a")],
        [public("b", use="enc"), public("a")],
        [public("b", alg="RSA-OAEP"), public("a")],
        [public("b", key_ops=["encrypt"]), public("b", key_ops="verify"), public("a")],
    ],
)
def test_a_signing_key_is_found_among_others(service, keys):
    service.keys = keys
    validator = service.validator()
    assert validator.validate(token()).subject == "ana"
    assert validator.validate(token("b")) is None


@pytest.mark.parametrize(
    "body",
    [
        {"keys": []},
        {"keys": {}},
        {"keys": ["a"]},
        {"keys": [public("a"), public("a")]},
        {"keys": [public("", KEYS["a"])]},
        {"keys": [public("a" * 129, KEYS["a"])]},
        {"keys": [public(7, KEYS["a"])]},
        {"keys": [public("a", kty="EC")]},
        {"keys": [public("a", WEAK)]},
        {"keys": [public("a", use="enc")]},
        {"keys": [public(f"k{n}", KEYS["a"]) for n in range(33)]},
        [public("a")],
        "nothing",
    ],
)
def test_keys_that_cannot_be_trusted_stop_the_start(service, body):
    service.body = json.dumps(body).encode()
    with pytest.raises(RuntimeError, match="preload failed"):
        service.validator()


def test_as_many_and_as_long_keys_as_allowed_are_taken(service):
    service.keys = [public(f"{n:0128}", KEYS["a"]) for n in range(32)]
    assert service.validator().validate(token(f"{31:0128}", KEYS["a"])).subject == "ana"


@pytest.mark.parametrize(
    ("status", "body"),
    [(302, None), (500, None), (404, None), (200, b"\xff"), (200, b" " * 1_048_577)],
)
def test_an_answer_that_is_no_page_of_keys_stops_the_start(service, status, body):
    service.status, service.body = status, body
    with pytest.raises(RuntimeError, match="preload failed"):
        service.validator()


def test_a_page_of_the_largest_allowed_size_is_read(service):
    page = json.dumps({"keys": [public("a")]}).encode()
    service.body = page + b" " * (1_048_576 - len(page))
    assert service.validator().validate(token()).subject == "ana"


def test_the_page_is_asked_for_with_its_certificate_and_no_redirects(service):
    service.validator()
    expected = {"verify": True, "timeout": 5.0, "follow_redirects": False}
    assert service.options == expected
    service.validator(ca_file="/ca.pem")
    assert service.options == expected | {"verify": "/ca.pem"}


LOCAL = {"allow_insecure_loopback_http": True}


@pytest.mark.parametrize(
    ("wrong", "allowed"),
    [
        ({}, True),
        ({"issuer": " "}, False),
        ({"issuer": "id.test"}, False),
        ({"audience": " "}, False),
        ({"issuer": "http://id.test"}, False),
        ({"issuer": "http://localhost:5556"}, False),
        ({"issuer": "http://id.test", **LOCAL}, False),
        ({"issuer": "http://localhost:5556", **LOCAL}, True),
        ({"issuer": "http://127.0.0.2:5556", **LOCAL}, True),
        ({"jwks_url": "http://id.test/keys"}, False),
        ({"jwks_url": "https:///keys"}, False),
        ({"jwks_url": "http://id.test/keys", **LOCAL}, False),
        ({"jwks_url": "http://[::1]/keys", **LOCAL}, True),
        ({"jwks_url": "ftp://localhost/keys", **LOCAL}, False),
        # A bare name is a service of the stack, and only the local sign-in may use one.
        ({"jwks_url": "http://dex:5556/keys", **LOCAL}, False),
        ({"issuer": "http://localhost", "jwks_url": "http://dex:5556/keys", **LOCAL}, True),
        ({"issuer": "http://localhost", "jwks_url": "http://dex.test/keys", **LOCAL}, False),
        ({"issuer": "http://localhost", "jwks_url": "http:///keys", **LOCAL}, False),
        ({"leeway_seconds": 0}, True),
        ({"leeway_seconds": 300}, True),
        ({"leeway_seconds": -1}, False),
        ({"leeway_seconds": 301}, False),
        ({"cache_ttl_seconds": 0}, False),
        ({"cache_ttl_seconds": 86_400}, True),
        ({"cache_ttl_seconds": 86_401}, False),
        ({"refresh_min_interval_seconds": 0}, False),
        ({"refresh_min_interval_seconds": 301}, False),
    ],
)
def test_which_sign_in_services_can_be_set_up(service, wrong, allowed):
    if allowed:
        assert service.validator(**wrong).readiness()
        return
    with pytest.raises(ValueError, match="must be between|incomplete or insecure"):
        service.validator(**wrong)
    assert service.asked == 0


@pytest.mark.parametrize(
    "claims",
    [
        {"sub": ""},
        {"sub": None},
        {"sub": "a" * 513},
        {"iat": None},
        {"exp": None},
        {"iss": "https://other.test"},
        {"aud": "other"},
        {"exp": int(time.time()) - 3600},
        {"nbf": int(time.time()) + 3600},
        {"groups": 7},
        {"groups": ["a", 7]},
        {"groups": [""]},
        {"groups": ["a" * 257]},
        {"groups": ["a"] * 101},
        {"scope": 7},
        {"scope": ["a", 7]},
        {"scope": ["a" * 129]},
        {"scope": " ".join(["a"] * 65)},
    ],
)
def test_a_token_with_an_odd_claim_is_refused(service, claims):
    assert service.validator().validate(token(**claims)) is None


@pytest.mark.parametrize(
    ("claims", "groups", "scopes"),
    [
        ({}, (), []),
        ({"groups": " a, ,b "}, ("a", "b"), []),
        ({"groups": ["a", "b"], "scope": "read write"}, ("a", "b"), ["read", "write"]),
        ({"scp": ["read"]}, (), ["read"]),
        (
            {"groups": ["a" * 256] * 100, "scope": ["b" * 128] * 64},
            ("a" * 256,) * 100,
            ["b" * 128] * 64,
        ),
        ({"sub": "a" * 512}, (), []),
    ],
)
def test_groups_and_scopes_are_read_from_the_token(service, claims, groups, scopes):
    who = service.validator().validate(token(**claims))
    assert (who.groups, who.claims["scopes"]) == (groups, scopes)
    assert who.claims["groups"] == list(groups)


def test_who_a_token_speaks_for(service):
    who = service.validator(groups_claim=" teams ").validate(
        token(teams=["a"], groups=["other"], email="ana@shop", amr=["otp"], secret="x")
    )
    assert (who.subject, who.principal_type, who.email) == ("ana", "user", "ana@shop")
    assert who.issuer == "https://id.test"
    assert who.claims == {"sub": "ana", "groups": ["a"], "scopes": [], "amr": ["otp"]}
    assert who.attributes == {"authentication_source": "oidc", "oidc_audience": "phlo"}
    assert service.validator().validate(token(email=7)).email is None


@pytest.mark.parametrize("text", ["", "a.b.c", token(None), token("a", KEYS["b"]), "é"])
def test_text_that_is_no_token_of_the_service_is_refused(service, text):
    assert service.validator().validate(text) is None


def test_keys_are_kept_for_as_long_as_they_may_be(service):
    validator = service.validator(cache_ttl_seconds=300)
    service.now += 299
    assert validator.validate(token()) and validator.readiness()
    assert service.asked == 1
    service.now += 1
    assert validator.validate(token())
    assert service.asked == 2


def test_a_new_key_is_fetched_when_a_token_names_it(service):
    validator = service.validator()
    service.keys = [public("b")]
    assert validator.validate(token("b")).subject == "ana"
    assert service.asked == 2
    assert validator.validate(token("a")) is None, "a key that was withdrawn no longer counts"


def test_unknown_keys_do_not_make_phlo_ask_again_and_again(service):
    validator = service.validator(refresh_min_interval_seconds=5)
    for kid in ("x", "x", "y", "z" * 129):
        assert validator.validate(token(kid)) is None
    assert service.asked == 2
    service.now += 5
    assert validator.validate(token("z" * 129)) is None
    assert service.asked == 2, "a name that no key can have is not looked for"
    assert validator.validate(token("x")) is None
    assert service.asked == 3


def test_a_service_that_is_down_is_told_apart_from_a_bad_token(service):
    validator = service.validator(cache_ttl_seconds=60, refresh_min_interval_seconds=5)
    service.down = True
    assert validator.validate(token("b")) is None, "the keys at hand still count"
    assert validator.validate(token()).subject == "ana"
    service.now += 60
    for _ in range(3):
        with pytest.raises(OIDCVerificationUnavailable):
            validator.validate(token())
        assert not validator.readiness()
    assert service.asked == 3, "it is not asked again within the interval"
    service.down = False
    service.now += 5
    assert validator.readiness()
    assert validator.validate(token()).subject == "ana"
    assert service.asked == 4


def test_keys_are_fetched_again_once_they_are_old_and_not_before(service):
    validator = service.validator(cache_ttl_seconds=300)
    asked = service.asked
    service.now += 299
    assert validator.readiness()
    assert service.asked == asked
    service.now += 1
    assert validator.readiness()
    assert service.asked == asked + 1
    # A service that went away is not ready once the keys are too old to trust.
    service.down = True
    service.now += 299
    assert validator.readiness()
    service.now += 1
    assert not validator.readiness()

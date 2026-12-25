"""Kafka settings resolved from the project environment."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.env import resolve_project_root
from phlo.config.network import resolve_host
from phlo.exceptions import PhloConfigError
from pydantic import Field, SecretStr


def _contradiction(message: str, suggestion: str) -> PhloConfigError:
    return PhloConfigError(message=message, suggestions=[suggestion])


def _project_file(setting: str, value: str) -> str:
    """The file that a setting names; a relative path starts at the project."""
    path = resolve_project_root() / Path(value).expanduser()
    if not path.is_file():
        raise _contradiction(
            f"{setting} names {value}, and there is no such file.",
            "Name a file in the project, so that containers can read it too.",
        )
    return str(path)


class KafkaSettings(BaseConfig):
    """Settings for the Phlo Kafka service and consumer assets."""

    kafka_host: str = Field(default="kafka", description="Kafka broker host")
    # KAFKA_PORT is the host-published port, which the generated env file sets
    # for every process, including the Dagster containers. Reading it here
    # would point in-network clients at kafka:<host port>, so the broker's
    # in-network port has its own variable; KAFKA_PORT only applies when the
    # broker hostname does not resolve and the client falls back to localhost.
    kafka_port: int = Field(
        default=9092,
        validation_alias="KAFKA_BROKER_PORT",
        description="Kafka broker port on the service network",
    )
    kafka_bootstrap_servers: str = Field(
        default="",
        description=(
            "Brokers outside the stack, as host:port with commas between them. "
            "Takes the place of KAFKA_HOST."
        ),
    )
    kafka_security_protocol: Literal["PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL"] = Field(
        default="PLAINTEXT",
        description="How to talk to the broker: SSL encrypts, and SASL signs in with a name",
    )
    kafka_sasl_mechanism: Literal["PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512"] = Field(
        default="PLAIN", description="How the broker checks the name and password"
    )
    kafka_sasl_username: str = Field(default="", description="Name, or API key, to sign in with")
    kafka_sasl_password: SecretStr = Field(
        default=SecretStr(""), description="Password, or API secret, to sign in with"
    )
    kafka_ssl_ca_location: str = Field(
        default="",
        description="File with the certificate authority of a broker that has its own",
    )
    kafka_ssl_certificate_location: str = Field(
        default="", description="File with the certificate that Phlo shows the broker"
    )
    kafka_ssl_key_location: str = Field(
        default="", description="File with the private key of that certificate"
    )
    kafka_ssl_key_password: SecretStr = Field(
        default=SecretStr(""), description="Password of the private key"
    )
    kafka_consumer_group_prefix: str = Field(
        default="phlo", description="Prefix applied to consumer group ids"
    )
    kafka_dead_letter_suffix: str = Field(
        default=".dlq", description="Suffix for dead-letter topics"
    )
    kafka_checkpoint_topic: str = Field(
        default="phlo-ingestion-checkpoints",
        description="Compacted topic mirroring durable ingestion checkpoints",
    )
    kafka_retention_ms: int = Field(
        default=604800000, description="Source topic retention in milliseconds (default 7d)"
    )
    kafka_dead_letter_retention_ms: int = Field(
        default=2592000000,
        description="Dead-letter topic retention in milliseconds (default 30d)",
    )
    kafka_schema_policy: str = Field(
        default="additive",
        description="Default schema policy: additive compatible changes auto-register",
    )

    def model_post_init(self, __context: Any) -> None:
        host, port = resolve_host(self.kafka_host, self.kafka_port, port_env_var="KAFKA_PORT")
        object.__setattr__(self, "kafka_host", host)
        object.__setattr__(self, "kafka_port", port)

    def bootstrap_servers(self) -> str:
        """Return the bootstrap server list."""
        return self.kafka_bootstrap_servers or f"{self.kafka_host}:{self.kafka_port}"

    def client_config(self) -> dict[str, str]:
        """How every client reaches the broker and signs in.

        Raises: PhloConfigError when the settings contradict each other, so that a
        name, password or certificate is never left out without a word.
        """
        protocol = self.kafka_security_protocol
        sasl, ssl = protocol.startswith("SASL"), protocol.endswith("SSL")
        password = self.kafka_sasl_password.get_secret_value()
        if sasl and not (self.kafka_sasl_username and password):
            raise _contradiction(
                f"KAFKA_SECURITY_PROTOCOL is {protocol}, which signs in, but "
                "KAFKA_SASL_USERNAME or KAFKA_SASL_PASSWORD is not set.",
                "Set both; keep the password with `phlo secrets set KAFKA_SASL_PASSWORD`.",
            )
        if not sasl and (self.kafka_sasl_username or password):
            raise _contradiction(
                f"A Kafka name or password is set, but KAFKA_SECURITY_PROTOCOL is {protocol}, "
                "which does not sign in.",
                "Set KAFKA_SECURITY_PROTOCOL to SASL_SSL.",
            )
        files = {
            "KAFKA_SSL_CA_LOCATION": self.kafka_ssl_ca_location,
            "KAFKA_SSL_CERTIFICATE_LOCATION": self.kafka_ssl_certificate_location,
            "KAFKA_SSL_KEY_LOCATION": self.kafka_ssl_key_location,
        }
        if not ssl and any(files.values()):
            raise _contradiction(
                f"A Kafka certificate is set, but KAFKA_SECURITY_PROTOCOL is {protocol}, "
                "which does not encrypt.",
                "Set KAFKA_SECURITY_PROTOCOL to SSL or SASL_SSL.",
            )
        if bool(self.kafka_ssl_certificate_location) != bool(self.kafka_ssl_key_location):
            raise _contradiction(
                "Only one of KAFKA_SSL_CERTIFICATE_LOCATION and KAFKA_SSL_KEY_LOCATION is set.",
                "Set both, or neither.",
            )
        config = {
            "bootstrap.servers": self.bootstrap_servers(),
            "security.protocol": protocol,
        }
        if sasl:
            config["sasl.mechanism"] = self.kafka_sasl_mechanism
            config["sasl.username"] = self.kafka_sasl_username
            config["sasl.password"] = password
        for name, value in files.items():
            if value:
                config[name.removeprefix("KAFKA_").lower().replace("_", ".")] = _project_file(
                    name, value
                )
        if key_password := self.kafka_ssl_key_password.get_secret_value():
            config["ssl.key.password"] = key_password
        return config

    def dead_letter_topic(self, source_topic: str) -> str:
        """Return the dead-letter topic name for a source topic."""
        return f"{source_topic}{self.kafka_dead_letter_suffix}"


@project_root_cached
def get_settings(project_root: Path) -> KafkaSettings:
    """Return cached Kafka settings for the selected project root."""
    return KafkaSettings()

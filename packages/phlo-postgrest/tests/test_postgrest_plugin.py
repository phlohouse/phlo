"""PostgREST generated service contracts.

Locks the service definition to a pinned upstream image, project Postgres
credentials in PGRST_DB_URI (never a template fallback password), the bundled
config mount, and a healthcheck the shell-less image can run.
"""

from phlo_postgrest.plugin import PostgrestServicePlugin


def test_postgrest_uses_pinned_upstream_image() -> None:
    definition = PostgrestServicePlugin().service_definition

    assert definition["image"] == (
        "postgrest/postgrest:v14.15@"
        "sha256:2f8e7b656f09db697a8875177694b417b35cb76c21370de07fc54e711e902326"
    )
    assert "build" not in definition


def test_postgrest_uses_the_project_postgres_credentials() -> None:
    """Generated projects use a random database password, not the template fallback."""
    definition = PostgrestServicePlugin().service_definition

    # PostgREST reads the URI from a file, so the password is not in its environment.
    assert definition["compose"]["environment"]["PGRST_DB_URI"] == "@/run/secrets/postgrest-db-uri"
    assert definition["configs"]["postgrest-db-uri"]["content"] == (
        "postgresql://${POSTGRES_USER:-phlo}:"
        "${POSTGRES_PASSWORD:?Run phlo services init to generate POSTGRES_PASSWORD}@postgres:5432/"
        "${POSTGRES_DB:-phlo}"
    )
    assert "POSTGREST_VERSION" not in definition["env_vars"]
    assert {"source": "conf", "dest": "postgrest/conf"} in definition["files"]
    # The image has no shell or pgrep; PostgREST checks its own admin server.
    assert definition["compose"]["healthcheck"]["test"] == [
        "CMD",
        "/bin/postgrest",
        "--ready",
        "/etc/postgrest/postgrest.conf",
    ]
    assert definition["compose"]["environment"]["PGRST_ADMIN_SERVER_PORT"] == "3001"

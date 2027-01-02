import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from mealie.core.config import get_app_settings
from mealie.core.settings.settings import AppSettings, determine_secrets


def test_non_default_settings(monkeypatch):
    monkeypatch.setenv("DEFAULT_GROUP", "Test Group")
    monkeypatch.setenv("DEFAULT_HOUSEHOLD", "Test Household")
    monkeypatch.setenv("API_PORT", "8000")
    monkeypatch.setenv("API_DOCS", "False")

    get_app_settings.cache_clear()
    app_settings = get_app_settings()

    assert app_settings.DEFAULT_GROUP == "Test Group"
    assert app_settings.DEFAULT_HOUSEHOLD == "Test Household"
    assert app_settings.API_PORT == 8000
    assert app_settings.API_DOCS is False

    assert app_settings.DOCS_URL is None


def test_api_host_defaults_to_automatic_binding(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("API_HOST", raising=False)
    get_app_settings.cache_clear()
    try:
        assert get_app_settings().API_HOST == ""
    finally:
        get_app_settings.cache_clear()


@pytest.mark.parametrize("host", ["0.0.0.0", "127.0.0.1", "::", "::1"])
def test_api_host_explicit_values_survive_parsing(host: str, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("API_HOST", host)
    get_app_settings.cache_clear()
    try:
        assert get_app_settings().API_HOST == host
    finally:
        get_app_settings.cache_clear()


def test_allowed_iframe_hosts_defaults(monkeypatch):
    monkeypatch.delenv("ALLOWED_IFRAME_HOSTS", raising=False)
    get_app_settings.cache_clear()
    app_settings = get_app_settings()

    # Secure defaults are always present and never empty (empty would disable iframe embeds).
    assert "youtube.com" in app_settings.allowed_iframe_hosts
    assert "vimeo.com" in app_settings.allowed_iframe_hosts


def test_allowed_iframe_hosts_extends_defaults(monkeypatch):
    monkeypatch.setenv("ALLOWED_IFRAME_HOSTS", " Example.com , trusted.tld ,, ")
    get_app_settings.cache_clear()
    app_settings = get_app_settings()

    hosts = app_settings.allowed_iframe_hosts
    # Configured hosts are normalized, blanks dropped, and defaults retained.
    assert "example.com" in hosts
    assert "trusted.tld" in hosts
    assert "youtube.com" in hosts
    assert "" not in hosts
    # No duplicates.
    assert len(hosts) == len(set(hosts))


@pytest.mark.parametrize(
    ("allowed", "url", "expected"),
    [
        ("", "json://10.0.0.1/hook", True),
        ("ntfys, Discord", "ntfys://ntfy.sh/topic", True),
        ("ntfys, Discord", "DISCORD://id/token", True),
        ("ntfys, Discord", "ntfy://ntfy.sh/topic", False),
        ("ntfys, Discord", "json://10.0.0.1/hook", False),
        ("ntfys", "not-a-url", False),
    ],
)
def test_is_apprise_url_allowed(allowed: str, url: str, expected: bool, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APPRISE_ALLOWED_SCHEMAS", allowed)
    get_app_settings.cache_clear()

    assert get_app_settings().is_apprise_url_allowed(url) is expected


def test_default_connection_args(monkeypatch):
    monkeypatch.setenv("DB_ENGINE", "sqlite")
    get_app_settings.cache_clear()
    app_settings = get_app_settings()
    assert re.match(r"sqlite:////.*mealie*.db", app_settings.DB_URL)


def test_pg_connection_args(monkeypatch):
    monkeypatch.setenv("DB_ENGINE", "postgres")
    monkeypatch.setenv("POSTGRES_SERVER", "postgres")
    monkeypatch.setenv("POSTGRES_DB", "mealie")
    get_app_settings.cache_clear()
    app_settings = get_app_settings()
    assert app_settings.DB_URL == "postgresql+psycopg2://mealie:mealie@postgres:5432/mealie"


def test_unknown_db_engine_is_rejected(monkeypatch):
    monkeypatch.setenv("DB_ENGINE", "postgress")
    get_app_settings.cache_clear()
    with pytest.raises(ValueError, match="DB_ENGINE"):
        get_app_settings()


psql_validation_cases = [
    (
        "unencoded_to_encoded_password",
        [
            "POSTGRES_PASSWORD",
            "P@ssword!@#$%%^^&&**()+;'\"'<>?{}[]",
            "P%40ssword%21%40%23%24%25%25%5E%5E%26%26%2A%2A%28%29%2B%3B%27%22%27%3C%3E%3F%7B%7D%5B%5D",
        ],
    ),
    (
        "unencoded_to_encoded_url",
        [
            "POSTGRES_URL_OVERRIDE",
            "postgresql://mealie:P@ssword!@#$%%^^&&**()+;'\"'<>?{}[]@postgres:5432/mealie",
            "postgresql+psycopg2://mealie:P%40ssword%21%40%23%24%25%25%5E%5E%26%26%2A%2A%28%29%2B%3B%27%22%27%3C%3E%3F%7B%7D%5B%5D@postgres:5432/mealie",
        ],
    ),
    (
        "unencoded_to_encoded_no_port_url",
        [
            "POSTGRES_URL_OVERRIDE",
            "postgresql://mealie:P@ssword!@#$%%^^&&**()+;'\"'<>?{}[]@postgres/mealie",
            "postgresql+psycopg2://mealie:P%40ssword%21%40%23%24%25%25%5E%5E%26%26%2A%2A%28%29%2B%3B%27%22%27%3C%3E%3F%7B%7D%5B%5D@postgres/mealie",
        ],
    ),
    (
        "slash_in_password",
        [
            "POSTGRES_PASSWORD",
            "My/Password",
            "My%2FPassword",
        ],
    ),
    (
        "no_encode_needed_password",
        [
            "POSTGRES_PASSWORD",
            "MyPassword",
            "MyPassword",
        ],
    ),
    (
        "no_encode_needed_url",
        [
            "POSTGRES_URL_OVERRIDE",
            "postgresql://mealie:MyPassword@postgres:5432/mealie",
            "postgresql+psycopg2://mealie:MyPassword@postgres:5432/mealie",
        ],
    ),
    (
        "no_password_url",
        [
            "POSTGRES_URL_OVERRIDE",
            "postgresql://mealie@postgres:5432/mealie",
            "postgresql+psycopg2://mealie@postgres:5432/mealie",
        ],
    ),
    (
        "no_password_no_port_url",
        [
            "POSTGRES_URL_OVERRIDE",
            "postgresql://mealie@postgres/mealie",
            "postgresql+psycopg2://mealie@postgres/mealie",
        ],
    ),
    (
        "unix_socket_with_empty_password",
        [
            "POSTGRES_URL_OVERRIDE",
            "postgresql://mealie:@/mealie?host=/run/postgresql",
            "postgresql+psycopg2://mealie:@/mealie?host=/run/postgresql",
        ],
    ),
    (
        "unix_socket_no_password",
        [
            "POSTGRES_URL_OVERRIDE",
            "postgresql://mealie@/mealie?host=/run/postgresql",
            "postgresql+psycopg2://mealie@/mealie?host=/run/postgresql",
        ],
    ),
    (
        "no_credentials_at_all",
        [
            "POSTGRES_URL_OVERRIDE",
            "postgresql:///mealie?host=/run/postgresql",
            "postgresql+psycopg2:///mealie?host=/run/postgresql",
        ],
    ),
    (
        "query_params_with_colon",
        [
            "POSTGRES_URL_OVERRIDE",
            "postgresql://user@host/db?sslmode=require&connect_timeout=10",
            "postgresql+psycopg2://user@host/db?sslmode=require&connect_timeout=10",
        ],
    ),
]

psql_cases = [x[1] for x in psql_validation_cases]
psql_cases_ids = [x[0] for x in psql_validation_cases]


@pytest.mark.parametrize("data", psql_cases, ids=psql_cases_ids)
def test_pg_connection_url_encode_password(data, monkeypatch):
    env, value, expected = data
    monkeypatch.setenv("DB_ENGINE", "postgres")
    monkeypatch.setenv(env, value)

    get_app_settings.cache_clear()
    app_settings = get_app_settings()

    pg_provider = app_settings.DB_PROVIDER
    expected = (
        expected
        if expected.startswith("postgresql+psycopg2://")
        else f"postgresql+psycopg2://{pg_provider.POSTGRES_USER}:{expected}@{pg_provider.POSTGRES_SERVER}:5432/{pg_provider.POSTGRES_DB}"
    )

    assert app_settings.DB_URL == expected


@dataclass(slots=True)
class SMTPValidationCase:
    host: str
    port: str
    auth_strategy: str
    from_name: str
    from_email: str
    user: str | None
    password: str | None
    is_valid: bool


smtp_validation_cases = [
    (
        "bad_data_tls",
        SMTPValidationCase("", "", "tls", "", "", "", "", False),
    ),
    (
        "bad_data_ssl",
        SMTPValidationCase("", "", "ssl", "", "", "", "", False),
    ),
    (
        "no_auth",
        SMTPValidationCase("email.mealie.io", "25", "none", "Mealie", "mealie@mealie.io", "", "", True),
    ),
    (
        "tls_without_credentials",
        SMTPValidationCase("email.mealie.io", "587", "tls", "Mealie", "mealie@mealie.io", None, None, True),
    ),
    (
        "ssl_without_credentials",
        SMTPValidationCase("email.mealie.io", "465", "ssl", "Mealie", "mealie@mealie.io", "", "", True),
    ),
    (
        "tls_with_username_only",
        SMTPValidationCase(
            "email.mealie.io", "587", "tls", "Mealie", "mealie@mealie.io", "mealie@mealie.io", "", False
        ),
    ),
    (
        "ssl_with_password_only",
        SMTPValidationCase("email.mealie.io", "465", "ssl", "Mealie", "mealie@mealie.io", "", "mealie-password", False),
    ),
    (
        "good_data_tls",
        SMTPValidationCase(
            "email.mealie.io",
            "587",
            "tls",
            "Mealie",
            "mealie@mealie.io",
            "mealie@mealie.io",
            "mealie-password",
            True,
        ),
    ),
    (
        "good_data_ssl",
        SMTPValidationCase(
            "email.mealie.io",
            "465",
            "ssl",
            "Mealie",
            "mealie@mealie.io",
            "mealie@mealie.io",
            "mealie-password",
            True,
        ),
    ),
]

smtp_cases = [x[1] for x in smtp_validation_cases]
smtp_cases_ids = [x[0] for x in smtp_validation_cases]


@pytest.mark.parametrize("data", smtp_cases, ids=smtp_cases_ids)
def test_smtp_enable_with_bad_data_tls(data: SMTPValidationCase):
    is_valid = AppSettings.validate_smtp(
        data.host,
        data.port,
        data.from_name,
        data.from_email,
        data.auth_strategy,
        data.user,
        data.password,
    ).enabled

    assert is_valid is data.is_valid


@dataclass(slots=True)
class EnvVar:
    name: str
    value: Any


class LDAPValidationCase:
    settings: list[EnvVar]
    is_valid: bool

    def __init__(
        self,
        enabled: bool,
        server_url: str | None,
        base_dn: str | None,
        is_valid: bool,
    ):
        self.settings = [
            EnvVar("LDAP_AUTH_ENABLED", enabled),
            EnvVar("LDAP_SERVER_URL", server_url),
            EnvVar("LDAP_BASE_DN", base_dn),
        ]
        self.is_valid = is_valid


ldap_validation_cases = [
    ("not enabled", LDAPValidationCase(False, None, None, False)),
    ("missing url", LDAPValidationCase(True, None, "dn", False)),
    ("missing base dn", LDAPValidationCase(True, "url", None, False)),
    ("all good", LDAPValidationCase(True, "url", "dn", True)),
]

ldap_cases = [x[1] for x in ldap_validation_cases]
ldap_cases_ids = [x[0] for x in ldap_validation_cases]


@pytest.mark.parametrize("data", ldap_cases, ids=ldap_cases_ids)
def test_ldap_settings_validation(data: LDAPValidationCase, monkeypatch: pytest.MonkeyPatch):
    for setting in data.settings:
        if setting.value is not None:
            monkeypatch.setenv(setting.name, str(setting.value))
        else:
            monkeypatch.delenv(setting.name, raising=False)

    get_app_settings.cache_clear()
    app_settings = get_app_settings()

    assert app_settings.LDAP_ENABLED is data.is_valid


class OIDCValidationCase:
    settings: list[EnvVar]
    is_valid: bool

    def __init__(
        self,
        enabled: bool,
        client_id: str | None,
        client_secret: str | None,
        configuration_url: str | None,
        groups_claim: str | None,
        user_group: str | None,
        admin_group: str | None,
        is_valid: bool,
    ):
        self.settings = [
            EnvVar("OIDC_AUTH_ENABLED", enabled),
            EnvVar("OIDC_CLIENT_ID", client_id),
            EnvVar("OIDC_CLIENT_SECRET", client_secret),
            EnvVar("OIDC_CONFIGURATION_URL", configuration_url),
            EnvVar("OIDC_GROUPS_CLAIM", groups_claim),
            EnvVar("OIDC_USER_GROUP", user_group),
            EnvVar("OIDC_ADMIN_GROUP", admin_group),
        ]
        self.is_valid = is_valid


oidc_validation_cases = [
    (
        "not enabled",
        OIDCValidationCase(False, None, None, None, None, None, None, False),
    ),
    (
        "missing client id",
        OIDCValidationCase(True, None, "secret", "url", "groups", "user", "admin", False),
    ),
    (
        "missing client secret",
        OIDCValidationCase(True, "id", None, "url", "groups", "user", "admin", False),
    ),
    (
        "missing url",
        OIDCValidationCase(True, "id", "secret", None, "groups", "user", "admin", False),
    ),
    (
        "all good no groups",
        OIDCValidationCase(True, "id", "secret", "url", None, None, None, True),
    ),
    (
        "all good with groups",
        OIDCValidationCase(True, "id", "secret", "url", "groups", "user", "admin", True),
    ),
]

oidc_cases = [x[1] for x in oidc_validation_cases]
oidc_cases_ids = [x[0] for x in oidc_validation_cases]


@pytest.mark.parametrize("data", oidc_cases, ids=oidc_cases_ids)
def test_oidc_settings_validation(data: OIDCValidationCase, monkeypatch: pytest.MonkeyPatch):
    for setting in data.settings:
        if setting.value is not None:
            monkeypatch.setenv(setting.name, str(setting.value))
        else:
            monkeypatch.delenv(setting.name, raising=False)

    get_app_settings.cache_clear()
    app_settings = get_app_settings()

    assert app_settings.OIDC_READY is data.is_valid


VALID_OIDC_ENV = {
    "OIDC_AUTH_ENABLED": "true",
    "OIDC_CLIENT_ID": "id",
    "OIDC_CLIENT_SECRET": "secret",
    "OIDC_CONFIGURATION_URL": "url",
}

native_oidc_cases = [
    pytest.param({}, None, True, False, id="defaults"),
    pytest.param({"OIDC_NATIVE_CLIENT_ID": "native-app"}, "native-app", True, False, id="native id set"),
    pytest.param({"OIDC_NATIVE_CONFIDENTIAL": "false"}, None, False, False, id="public native client"),
    pytest.param(
        {**VALID_OIDC_ENV, "OIDC_NATIVE_CONFIDENTIAL": "false"},
        None,
        False,
        True,
        id="native settings optional for OIDC_READY",
    ),
]


@pytest.mark.parametrize(("env", "native_id", "confidential", "oidc_ready"), native_oidc_cases)
def test_oidc_native_settings(
    env: dict[str, str],
    native_id: str | None,
    confidential: bool,
    oidc_ready: bool,
    monkeypatch: pytest.MonkeyPatch,
):
    for name in ("OIDC_AUTH_ENABLED", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_CONFIGURATION_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("OIDC_NATIVE_CLIENT_ID", raising=False)
    monkeypatch.delenv("OIDC_NATIVE_CONFIDENTIAL", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    get_app_settings.cache_clear()
    app_settings = get_app_settings()

    assert app_settings.OIDC_NATIVE_CLIENT_ID == native_id
    assert app_settings.OIDC_NATIVE_CONFIDENTIAL is confidential
    assert app_settings.OIDC_READY is oidc_ready


oidc_provides_admin_cases = [
    pytest.param({**VALID_OIDC_ENV, "OIDC_ADMIN_GROUP": "admins"}, True, id="admin group and signup"),
    pytest.param(
        {**VALID_OIDC_ENV, "OIDC_ADMIN_GROUP": "admins", "OIDC_SIGNUP_ENABLED": "false"},
        False,
        id="signup disabled creates no admin",
    ),
    pytest.param(VALID_OIDC_ENV, False, id="no admin group"),
    pytest.param({"OIDC_ADMIN_GROUP": "admins"}, False, id="oidc not ready"),
]


@pytest.mark.parametrize(("env", "expected"), oidc_provides_admin_cases)
def test_oidc_provides_admin(env: dict[str, str], expected: bool, monkeypatch: pytest.MonkeyPatch):
    for name in (
        "OIDC_AUTH_ENABLED",
        "OIDC_CLIENT_ID",
        "OIDC_CLIENT_SECRET",
        "OIDC_CONFIGURATION_URL",
        "OIDC_ADMIN_GROUP",
        "OIDC_SIGNUP_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    get_app_settings.cache_clear()
    try:
        assert get_app_settings().OIDC_PROVIDES_ADMIN is expected
    finally:
        get_app_settings.cache_clear()


def test_sensitive_settings_mask(monkeypatch: pytest.MonkeyPatch):
    sensitive_settings = [
        "LDAP_QUERY_PASSWORD",
        "SMTP_USER",
        "SMTP_PASSWORD",
        "OIDC_CLIENT_SECRET",
    ]
    for setting in sensitive_settings:
        monkeypatch.setenv(setting, "super_secret")

    get_app_settings.cache_clear()
    app_settings = get_app_settings()
    settings = app_settings.model_dump()
    settings_json = json.loads(app_settings.model_dump_json())

    for setting in sensitive_settings:
        assert settings[setting] == "*****"
        assert settings_json[setting] == "*****"


_SCRAPER_URL_FIELDS = ["SCRAPER_PROXY_URL", "SCRAPER_FLARESOLVERR_URL"]


@pytest.mark.parametrize("field", _SCRAPER_URL_FIELDS)
@pytest.mark.parametrize(
    "value",
    [
        "flaresolverr:8191",  # missing scheme
        "192.168.1.5:8191",  # bare host:port
        "just-a-hostname",  # no scheme, no port
    ],
)
def test_scraper_url_rejects_missing_scheme(field: str, value: str, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(field, value)
    get_app_settings.cache_clear()

    with pytest.raises(ValidationError):
        get_app_settings()


@pytest.mark.parametrize("field", _SCRAPER_URL_FIELDS)
@pytest.mark.parametrize(
    "value",
    [
        "http://flaresolverr:8191",
        "https://fs.example.com:8191/",
        "http://user:pass@host:8080",  # userinfo is allowed
        "socks5://host:1080",  # non-http schemes (valid for proxies) are not rejected
    ],
)
def test_scraper_url_accepts_valid(field: str, value: str, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(field, value)
    get_app_settings.cache_clear()

    assert getattr(get_app_settings(), field) == value


@pytest.mark.parametrize("field", _SCRAPER_URL_FIELDS)
def test_scraper_url_allows_unset(field: str, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv(field, raising=False)
    get_app_settings.cache_clear()

    assert getattr(get_app_settings(), field) is None


class DetermineSecretsTests:
    def test_non_production_returns_fixed_key(self, tmp_path: Path):
        result = determine_secrets(tmp_path, ".secret", production=False)
        assert result == "shh-secret-test-key"

    def test_generates_secret_when_file_missing(self, tmp_path: Path):
        result = determine_secrets(tmp_path, ".secret", production=True)
        assert result
        assert (tmp_path / ".secret").read_text() == result

    def test_reuses_existing_secret(self, tmp_path: Path):
        (tmp_path / ".secret").write_text("existing-secret")
        result = determine_secrets(tmp_path, ".secret", production=True)
        assert result == "existing-secret"

    def test_regenerates_when_file_is_empty(self, tmp_path: Path):
        (tmp_path / ".secret").write_text("")
        result = determine_secrets(tmp_path, ".secret", production=True)
        assert result
        assert (tmp_path / ".secret").read_text() == result

    def test_regenerates_when_file_is_whitespace_only(self, tmp_path: Path):
        (tmp_path / ".secret").write_text("   \n  ")
        result = determine_secrets(tmp_path, ".secret", production=True)
        assert result
        assert (tmp_path / ".secret").read_text() == result

    def test_generates_unique_secrets(self, tmp_path: Path):
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        result_a = determine_secrets(dir_a, ".secret", production=True)
        result_b = determine_secrets(dir_b, ".secret", production=True)
        assert result_a != result_b

    def test_no_tmp_file_left_after_write(self, tmp_path: Path):
        determine_secrets(tmp_path, ".secret", production=True)
        assert not (tmp_path / ".tmp").exists()

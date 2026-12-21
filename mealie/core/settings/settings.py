import logging
import os
import secrets
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, NamedTuple
from urllib.parse import urlparse

from dateutil.tz import tzlocal
from pydantic import PlainSerializer, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from mealie.core.settings.branding import Branding
from mealie.core.settings.themes import Theme

from .db_providers import AbstractDBProvider, db_provider_factory
from .static import PACKAGE_DIR


class ScraperProxyMode(StrEnum):
    """How the scraper uses a configured proxy."""

    always = "always"
    """Route every request through the proxy (IP-based blocks trigger on the first request)."""
    fallback = "fallback"
    """Try direct first; only retry through the proxy when a block is detected."""

    @classmethod
    def _missing_(cls, value: object) -> ScraperProxyMode:
        # Default any unrecognized configuration value to the safest, most useful mode.
        return cls.always


class ScheduleTime(NamedTuple):
    hour: int
    minute: int


class FeatureDetails(NamedTuple):
    enabled: bool
    """Indicates if the feature is enabled or not"""
    description: str | None
    """Short description describing why the feature is not ready"""

    def __str__(self):
        s = f"Enabled: {self.enabled}"
        if not self.enabled and self.description:
            s += f"\nReason: {self.description}"
        return s


DEFAULT_ALLOWED_IFRAME_HOSTS = [
    "youtube.com",
    "youtube-nocookie.com",
    "vimeo.com",
    "player.vimeo.com",
]
"""Secure-by-default hostnames permitted as `<iframe>` sources in user content. Limited to
well-known video providers. Subdomains of these hosts are also allowed (e.g. `www.youtube.com`)."""


MaskedNoneString = Annotated[
    str | None,
    PlainSerializer(lambda x: None if x is None else "*****", return_type=str | None),
]
"""
Custom serializer for sensitive settings. If the setting is None, then will serialize as null, otherwise,
the secret will be serialized as '*****'
"""


def determine_secrets(data_dir: Path, secret: str, production: bool) -> str:
    if not production:
        return "shh-secret-test-key"

    secrets_file = data_dir.joinpath(secret)
    if secrets_file.is_file():
        with open(secrets_file) as f:
            existing_secret = f.read().strip()
        if existing_secret:
            return existing_secret

    data_dir.mkdir(parents=True, exist_ok=True)
    new_secret = secrets.token_hex(32)
    tmp_file = secrets_file.with_suffix(".tmp")
    with open(tmp_file, "w") as f:
        f.write(new_secret)
        f.flush()
        os.fsync(f.fileno())
    tmp_file.replace(secrets_file)
    return new_secret


def get_secrets_dir() -> str | None:
    """
    Returns a directory to load secret settings from, or `None` if the secrets
    directory does not exist or cannot be accessed.
    """
    # Avoid a circular import by importing here instead of at the file's top-level.
    # get_logger -> AppSettings -> get_logger
    from mealie.core.root_logger import get_logger

    logger = get_logger()

    secrets_dir = "/run/secrets"

    # Check that the secrets directory exists.
    if not os.path.exists(secrets_dir):
        logger.warning(f"Secrets directory '{secrets_dir}' does not exist")
        return None

    # Likewise, check we have permission to read from the secrets directory.
    if not os.access(secrets_dir, os.R_OK):
        logger.warning(f"Secrets directory '{secrets_dir}' cannot be read from. Check permissions")
        return None

    # The secrets directory exists and can be accessed.
    return secrets_dir


class AppLoggingSettings(BaseSettings):
    """
    Subset of AppSettings to only access logging-related settings.

    This is separated out from AppSettings to allow logging during construction
    of AppSettings.
    """

    TESTING: bool = False
    PRODUCTION: bool

    LOG_CONFIG_OVERRIDE: Path | None = None
    """path to custom logging configuration file"""

    LOG_LEVEL: str = "info"
    """corresponds to standard Python log levels"""


class AppSettings(AppLoggingSettings):
    theme: Theme = Theme()
    branding: Branding = Branding()

    BASE_URL: str = "http://localhost:8080"
    """trailing slashes are trimmed (ex. `http://localhost:8080/` becomes ``http://localhost:8080`)"""

    @property
    def is_default_base_url(self) -> bool:
        """Returns True if BASE_URL has not been changed from the default."""
        return self.BASE_URL == "http://localhost:8080"

    STATIC_FILES: str = str(PACKAGE_DIR / "frontend")
    """path to static files directory (ex. `mealie/dist`)"""

    IS_DEMO: bool = False

    HOST_IP: str = "*"

    API_HOST: str = ""
    """Listening address. Empty binds IPv4 and IPv6 when dual-stack is available, else IPv4."""

    API_PORT: int = 9000
    API_DOCS: bool = True
    TOKEN_TIME: int = 48
    """time in hours"""

    @field_validator("TOKEN_TIME")
    @classmethod
    def validate_token_time(cls, v: int) -> int:
        if v < 1:
            raise ValueError("TOKEN_TIME must be at least 1 hour")
        # Certain browsers (webkit) have issues with very long-lived cookies, so we limit to 400 days
        return min(v, 400 * 24)

    PASSWORD_RESET_TOKEN_TIME: int = 1
    """time in hours"""

    @field_validator("PASSWORD_RESET_TOKEN_TIME")
    @classmethod
    def validate_password_reset_token_time(cls, v: int) -> int:
        if v < 1:
            raise ValueError("PASSWORD_RESET_TOKEN_TIME must be at least 1 hour")
        return v

    SECRET: str
    SESSION_SECRET: str

    GIT_COMMIT_HASH: str = "unknown"

    ALLOW_SIGNUP: bool = False
    ALLOW_PASSWORD_LOGIN: bool = True

    MAX_UPLOAD_SIZE_MB: int = 1024
    """Largest request body, in MiB, the API accepts. Larger uploads (migrations, backups, images) get a 413."""

    @field_validator("MAX_UPLOAD_SIZE_MB")
    @classmethod
    def validate_max_upload_size_mb(cls, v: int) -> int:
        if v < 1:
            raise ValueError("MAX_UPLOAD_SIZE_MB must be at least 1")
        return v

    ALLOWED_IFRAME_HOSTS: str = ""
    """Comma-separated list of additional hostnames allowed as `<iframe>` sources in user content
    (recipe instructions, notes, descriptions). Extends `DEFAULT_ALLOWED_IFRAME_HOSTS`. Subdomains of
    a listed host are also allowed. Adding hosts is opt-in to riskier behavior; the defaults are
    limited to well-known video providers."""

    @property
    def allowed_iframe_hosts(self) -> list[str]:
        """The full set of hostnames permitted as `<iframe>` sources, secure defaults plus any
        admin-configured additions via `ALLOWED_IFRAME_HOSTS`."""
        extra = [host.strip().lower() for host in self.ALLOWED_IFRAME_HOSTS.split(",") if host.strip()]
        return list(dict.fromkeys(DEFAULT_ALLOWED_IFRAME_HOSTS + extra))

    HTTP_ALLOW_LIST: str = ""
    """Comma-separated hosts or CIDRs that server-initiated requests (recipe scraping, webhooks,
    recipe actions) may reach even if they resolve to an otherwise-blocked private/internal address.
    Use this to allow a known internal server."""

    HTTP_DISALLOW_LIST: str = ""
    """Comma-separated hosts or CIDRs that server-initiated requests may never reach, even if public.
    Takes precedence over `HTTP_ALLOW_LIST`."""

    @property
    def http_allow_list(self) -> list[str]:
        return [host.strip() for host in self.HTTP_ALLOW_LIST.split(",") if host.strip()]

    @property
    def http_disallow_list(self) -> list[str]:
        return [host.strip() for host in self.HTTP_DISALLOW_LIST.split(",") if host.strip()]

    APPRISE_ALLOWED_SCHEMAS: str = ""
    """Comma-separated Apprise URL schemas (e.g. `ntfys,discord,mailtos`) that notifiers may use.
    Empty allows every schema Apprise supports. Notifiers send through Apprise, which is not covered
    by `HTTP_ALLOW_LIST`/`HTTP_DISALLOW_LIST`, so this is how to limit where they can send."""

    @property
    def apprise_allowed_schemas(self) -> set[str]:
        return {schema.strip().lower() for schema in self.APPRISE_ALLOWED_SCHEMAS.split(",") if schema.strip()}

    def is_apprise_url_allowed(self, url: str) -> bool:
        allowed = self.apprise_allowed_schemas
        if not allowed:
            return True
        schema, sep, _ = url.partition("://")
        return bool(sep) and schema.strip().lower() in allowed

    DAILY_SCHEDULE_TIME: str = "23:45"
    """Local server time, in HH:MM format. See `DAILY_SCHEDULE_TIME_UTC` for the parsed UTC equivalent"""

    @property
    def logger(self) -> logging.Logger:
        # Avoid a circular import by importing here instead of at the file's top-level.
        # get_logger -> AppSettings -> get_logger
        from mealie.core.root_logger import get_logger

        return get_logger()

    @property
    def DAILY_SCHEDULE_TIME_UTC(self) -> ScheduleTime:
        """The DAILY_SCHEDULE_TIME in UTC, parsed into hours and minutes"""

        # parse DAILY_SCHEDULE_TIME into hours and minutes
        try:
            hour_str, minute_str = self.DAILY_SCHEDULE_TIME.split(":")
            local_hour = int(hour_str)
            local_minute = int(minute_str)
        except ValueError:
            local_hour = 23
            local_minute = 45
            self.logger.exception(
                f"Unable to parse {self.DAILY_SCHEDULE_TIME=} as HH:MM; defaulting to {local_hour}:{local_minute}"
            )

        # DAILY_SCHEDULE_TIME is in local time, so we convert it to UTC
        local_tz = tzlocal()
        now = datetime.now(local_tz)
        local_time = now.replace(hour=local_hour, minute=local_minute)
        utc_time = local_time.astimezone(UTC)

        self.logger.debug(f"Local time: {local_hour}:{local_minute} | UTC time: {utc_time.hour}:{utc_time.minute}")
        return ScheduleTime(utc_time.hour, utc_time.minute)

    # ===============================================
    # Security Configuration

    SECURITY_MAX_LOGIN_ATTEMPTS: int = 5
    SECURITY_USER_LOCKOUT_TIME: int = 24
    "time in hours"

    @field_validator("BASE_URL")
    @classmethod
    def remove_trailing_slash(cls, v: str) -> str:
        if v and v[-1] == "/":
            return v[:-1]

        return v

    @property
    def DOCS_URL(self) -> str | None:
        return "/docs" if self.API_DOCS else None

    # ===============================================
    # Database Configuration

    DB_ENGINE: str = "sqlite"  # Options: 'sqlite', 'postgres'
    DB_PROVIDER: AbstractDBProvider | None = None

    SQLITE_MIGRATE_JOURNAL_WAL: bool = False

    @property
    def DB_URL(self) -> str | None:
        return self.DB_PROVIDER.db_url if self.DB_PROVIDER else None

    @property
    def DB_URL_PUBLIC(self) -> str | None:
        return self.DB_PROVIDER.db_url_public if self.DB_PROVIDER else None

    DEFAULT_GROUP: str = "Home"
    DEFAULT_HOUSEHOLD: str = "Family"

    _DEFAULT_EMAIL: str = "changeme@example.com"
    """
    This is the default email used for the first user created in the database. This is only used if no users
    exist in the database. it should no longer be set by end users.
    """
    _DEFAULT_PASSWORD: str = "MyPassword"
    """
    This is the default password used for the first user created in the database. This is only used if no users
    exist in the database. it should no longer be set by end users.
    """

    # ===============================================
    # Email Configuration

    SMTP_HOST: str | None = None
    SMTP_PORT: str | None = "587"
    SMTP_FROM_NAME: str | None = "Mealie"
    SMTP_FROM_EMAIL: str | None = None
    SMTP_USER: MaskedNoneString = None
    SMTP_PASSWORD: MaskedNoneString = None
    SMTP_AUTH_STRATEGY: str | None = "TLS"  # Options: 'TLS', 'SSL', 'NONE'

    @property
    def SMTP_ENABLE(self) -> bool:
        return self.SMTP_FEATURE.enabled

    @property
    def SMTP_FEATURE(self) -> FeatureDetails:
        return AppSettings.validate_smtp(
            self.SMTP_HOST,
            self.SMTP_PORT,
            self.SMTP_FROM_NAME,
            self.SMTP_FROM_EMAIL,
            self.SMTP_AUTH_STRATEGY,
            self.SMTP_USER,
            self.SMTP_PASSWORD,
        )

    @staticmethod
    def validate_smtp(
        host: str | None = None,
        port: str | None = None,
        from_name: str | None = None,
        from_email: str | None = None,
        strategy: str | None = None,
        user: str | None = None,
        password: str | None = None,
    ) -> FeatureDetails:
        """Validates all SMTP variables are set"""
        description = None
        required = {
            "SMTP_HOST": host,
            "SMTP_PORT": port,
            "SMTP_FROM_NAME": from_name,
            "SMTP_FROM_EMAIL": from_email,
            "SMTP_AUTH_STRATEGY": strategy,
        }
        if user or password:
            required["SMTP_USER"] = user
            required["SMTP_PASSWORD"] = password

        missing_values = [key for (key, value) in required.items() if value is None or value == ""]
        if missing_values:
            description = f"Missing required values for {missing_values}"

        return FeatureDetails(enabled=not missing_values, description=description)

    # ===============================================
    # LDAP Configuration

    LDAP_AUTH_ENABLED: bool = False
    LDAP_SERVER_URL: str | None = None
    LDAP_TLS_INSECURE: bool = False
    LDAP_TLS_CACERTFILE: str | None = None
    LDAP_ENABLE_STARTTLS: bool = False
    LDAP_BASE_DN: str | None = None
    LDAP_QUERY_BIND: str | None = None
    LDAP_QUERY_PASSWORD: MaskedNoneString = None
    LDAP_USER_FILTER: str | None = None
    LDAP_ADMIN_FILTER: str | None = None
    LDAP_ID_ATTRIBUTE: str = "uid"
    LDAP_MAIL_ATTRIBUTE: str = "mail"
    LDAP_NAME_ATTRIBUTE: str = "name"

    @property
    def LDAP_FEATURE(self) -> FeatureDetails:
        description = None if self.LDAP_AUTH_ENABLED else "LDAP_AUTH_ENABLED is false"
        required = {
            "LDAP_SERVER_URL": self.LDAP_SERVER_URL,
            "LDAP_BASE_DN": self.LDAP_BASE_DN,
            "LDAP_ID_ATTRIBUTE": self.LDAP_ID_ATTRIBUTE,
            "LDAP_MAIL_ATTRIBUTE": self.LDAP_MAIL_ATTRIBUTE,
            "LDAP_NAME_ATTRIBUTE": self.LDAP_NAME_ATTRIBUTE,
        }
        not_none = None not in required.values()
        if not not_none and not description:
            missing_values = [key for (key, value) in required.items() if value is None]
            description = f"Missing required values for {missing_values}"

        return FeatureDetails(
            enabled=self.LDAP_AUTH_ENABLED and not_none,
            description=description,
        )

    @property
    def LDAP_ENABLED(self) -> bool:
        """Validates LDAP settings are all set"""
        return self.LDAP_FEATURE.enabled

    # ===============================================
    # OIDC Configuration
    OIDC_AUTH_ENABLED: bool = False
    OIDC_CLIENT_ID: str | None = None
    OIDC_CLIENT_SECRET: MaskedNoneString = None
    OIDC_CONFIGURATION_URL: str | None = None
    OIDC_SIGNUP_ENABLED: bool = True
    OIDC_REQUIRES_EMAIL_VERIFICATION: bool = True
    OIDC_USER_GROUP: str | None = None
    OIDC_ADMIN_GROUP: str | None = None
    OIDC_AUTO_REDIRECT: bool = False
    OIDC_PROVIDER_NAME: str = "OAuth"
    OIDC_REMEMBER_ME: bool = False
    OIDC_USER_CLAIM: str = "email"
    OIDC_NAME_CLAIM: str = "name"
    OIDC_GROUPS_CLAIM: str | None = "groups"
    OIDC_SCOPES_OVERRIDE: str | None = None
    OIDC_TLS_CACERTFILE: str | None = None
    OIDC_VERIFY_X509_STRICT: bool = True
    OIDC_CLIENT_TIMEOUT: float | Literal["None", "default"] = "default"

    OIDC_SIGNOUT_ENABLED: bool = False
    """When true, logging out of Mealie also ends the session with the IdP (RP-Initiated Logout)."""

    OIDC_NATIVE_CLIENT_ID: str | None = None
    """Client ID used by the native (mobile/desktop) OIDC endpoints. Falls back to OIDC_CLIENT_ID when unset."""

    OIDC_NATIVE_CONFIDENTIAL: bool = True
    """When false, the native client is treated as a public client: the client secret is omitted from the token
    exchange and PKCE alone is relied on. Required for Google and Microsoft, which do not allow custom-scheme
    redirects on confidential clients."""

    @property
    def OIDC_REQUIRES_GROUP_CLAIM(self) -> bool:
        return self.OIDC_USER_GROUP is not None or self.OIDC_ADMIN_GROUP is not None

    @property
    def OIDC_FEATURE(self) -> FeatureDetails:
        description = None if self.OIDC_AUTH_ENABLED else "OIDC_AUTH_ENABLED is false"
        required = {
            "OIDC_CLIENT_ID": self.OIDC_CLIENT_ID,
            "OIDC_CLIENT_SECRET": self.OIDC_CLIENT_SECRET,
            "OIDC_CONFIGURATION_URL": self.OIDC_CONFIGURATION_URL,
            "OIDC_USER_CLAIM": self.OIDC_USER_CLAIM,
        }
        not_none = None not in required.values()
        if not not_none and not description:
            missing_values = [key for (key, value) in required.items() if value is None]
            description = f"Missing required values for {missing_values}"

        valid_group_claim = True
        if self.OIDC_REQUIRES_GROUP_CLAIM and self.OIDC_GROUPS_CLAIM is None:
            if not description:
                description = "OIDC_GROUPS_CLAIM is required when OIDC_USER_GROUP or OIDC_ADMIN_GROUP are provided"
            valid_group_claim = False

        return FeatureDetails(
            enabled=self.OIDC_AUTH_ENABLED and not_none and valid_group_claim,
            description=description,
        )

    @property
    def OIDC_READY(self) -> bool:
        """Validates OIDC settings are all set"""
        return self.OIDC_FEATURE.enabled

    @property
    def OIDC_PROVIDES_ADMIN(self) -> bool:
        """True when an OIDC login can create the first admin user.

        Requires a ready OIDC setup, an admin group, and signup: with signup
        disabled a new OIDC user is never created, so no admin would exist.
        """
        return self.OIDC_READY and bool(self.OIDC_ADMIN_GROUP) and self.OIDC_SIGNUP_ENABLED

    # ===============================================
    # Reverse Proxy Auth Configuration
    REVERSE_PROXY_AUTH_ENABLED: bool = False
    REVERSE_PROXY_AUTH_HEADER: str = "X-Forwarded-User"
    REVERSE_PROXY_AUTH_SIGNUP_ENABLED: bool = False

    REVERSE_PROXY_AUTH_SECRET: str | None = None
    """Shared secret the proxy must send in REVERSE_PROXY_AUTH_SECRET_HEADER on every request. Checking
    the connecting IP instead doesn't work: with the default HOST_IP="*", uvicorn trusts every peer and
    will happily replace request.client with whatever X-Forwarded-For a direct request supplies, letting
    an attacker impersonate the proxy's address; narrowing HOST_IP to the proxy instead makes
    request.client the *end user's* IP, which isn't a fixed value to allowlist. A shared secret isn't
    forgeable either way. Strongly recommended in production; left unset for backwards compatibility
    with simple setups that trust their whole network."""

    REVERSE_PROXY_AUTH_SECRET_HEADER: str = "X-Mealie-Reverse-Proxy-Secret"
    """The header REVERSE_PROXY_AUTH_SECRET is expected in."""

    @property
    def REVERSE_PROXY_AUTH_FEATURE(self) -> FeatureDetails:
        description = None if self.REVERSE_PROXY_AUTH_ENABLED else "REVERSE_PROXY_AUTH_ENABLED is false"
        has_header = bool(self.REVERSE_PROXY_AUTH_HEADER)
        if not has_header and not description:
            description = "REVERSE_PROXY_AUTH_HEADER is not set"

        return FeatureDetails(
            enabled=self.REVERSE_PROXY_AUTH_ENABLED and has_header,
            description=description,
        )

    @property
    def REVERSE_PROXY_AUTH_READY(self) -> bool:
        """Validates reverse proxy auth settings are all set"""
        return self.REVERSE_PROXY_AUTH_FEATURE.enabled

    # ===============================================
    # Scraper Configuration

    SCRAPER_PROXY_URL: str | None = None
    """Optional proxy for all outbound recipe/image scraping requests (e.g. ``http://user:pass@host:port``).
    Routing through a proxy with a better IP reputation helps bypass IP-based bot blocks. Unset disables it."""

    SCRAPER_PROXY_MODE: ScraperProxyMode = ScraperProxyMode.always
    """How the scraper uses ``SCRAPER_PROXY_URL`` (when set): ``always`` routes every request through the
    proxy (recommended, since IP-based blocks trigger on the first request); ``fallback`` tries a direct
    request first and only retries through the proxy when a block is detected (useful for metered proxies).
    Any unrecognized value falls back to ``always``."""

    SCRAPER_FLARESOLVERR_URL: str | None = None
    """Optional base URL of a self-hosted FlareSolverr instance (e.g. ``http://flaresolverr:8191``). When
    set, HTML scrapes that remain blocked after the direct/proxy attempts are retried through FlareSolverr,
    which drives a real browser to solve JS/Cloudflare challenges. Mealie neither ships nor manages it.
    Image downloads never use it, since FlareSolverr returns HTML rather than binary content."""

    SCRAPER_FLARESOLVERR_TIMEOUT: int = 60
    """Maximum seconds FlareSolverr may spend solving a single challenge before giving up."""

    @field_validator("SCRAPER_PROXY_URL", "SCRAPER_FLARESOLVERR_URL")
    @classmethod
    def validate_scraper_url(cls, v: str | None, info) -> str | None:
        """Fail fast at startup if a scraper URL is set but malformed (e.g. missing the scheme)."""
        if not v:
            return v

        parsed = urlparse(v)
        if not parsed.scheme or not parsed.netloc:
            raise ValueError(
                f"{info.field_name} must be a full URL including scheme and host, e.g. 'http://host:port' (got '{v}')"
            )
        return v

    # ===============================================
    # Web Concurrency

    WORKER_PER_CORE: int = 1
    """Old gunicorn env for workers per core."""

    UVICORN_WORKERS: int = 1
    """Number of Uvicorn workers to run."""

    @property
    def WORKERS(self) -> int:
        return max(1, self.WORKER_PER_CORE * self.UVICORN_WORKERS)

    model_config = SettingsConfigDict(arbitrary_types_allowed=True, extra="allow", env_nested_delimiter="__")

    # ===============================================
    # TLS

    TLS_CERTIFICATE_PATH: str | os.PathLike[str] | None = None
    """Path where the certificate resides."""

    TLS_PRIVATE_KEY_PATH: str | os.PathLike[str] | None = None
    """Path where the private key resides."""

    # ===============================================
    # YtDLP Configuration
    YTDLP_COOKIEFILE: str | None = None
    """Path to a cookies file for yt_dlp (used for video transcription scraping)"""


def app_settings_constructor(data_dir: Path, production: bool, env_file: Path, env_encoding="utf-8") -> AppSettings:
    """
    app_settings_constructor is a factory function that returns an AppSettings object. It is used to inject the
    required dependencies into the AppSettings object and nested child objects. AppSettings should not be instantiated
    directly, but rather through this factory function.
    """
    secret_settings = {
        "SECRET": determine_secrets(data_dir, ".secret", production),
        "SESSION_SECRET": determine_secrets(data_dir, ".session_secret", production),
    }
    app_settings = AppSettings(
        _env_file=env_file,  # type: ignore
        _env_file_encoding=env_encoding,  # type: ignore
        # `get_secrets_dir` must be called here rather than within `AppSettings`
        # to avoid a circular import.
        _secrets_dir=get_secrets_dir(),  # type: ignore
        **secret_settings,
    )

    app_settings.DB_PROVIDER = db_provider_factory(
        app_settings.DB_ENGINE or "sqlite",
        data_dir,
        env_file=env_file,
        env_encoding=env_encoding,
    )

    return app_settings

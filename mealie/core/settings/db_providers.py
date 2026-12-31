from abc import ABC, abstractmethod
from pathlib import Path
from urllib import parse as urlparse

from pydantic import BaseModel, Field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class AbstractDBProvider(ABC):
    @property
    @abstractmethod
    def db_url(self) -> str: ...

    @property
    @abstractmethod
    def db_url_public(self) -> str: ...


class SQLiteProvider(AbstractDBProvider, BaseModel):
    data_dir: Path
    prefix: str = ""

    @property
    def db_path(self):
        return self.data_dir / f"{self.prefix}mealie.db"

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.db_path.absolute()!s}"

    @property
    def db_url_public(self) -> str:
        return self.db_url


class PostgresProvider(AbstractDBProvider, BaseSettings):
    POSTGRES_USER: str = "mealie"
    POSTGRES_PASSWORD: str = "mealie"
    POSTGRES_SERVER: str = "postgres"
    POSTGRES_PORT: str = "5432"
    POSTGRES_DB: str = "mealie"
    POSTGRES_URL_OVERRIDE: str | None = None
    POSTGRES_POOL_SIZE: int = Field(default=5, ge=1)
    POSTGRES_MAX_OVERFLOW: int = Field(default=10, ge=0)
    POSTGRES_POOL_TIMEOUT: float = Field(default=30, ge=0, allow_inf_nan=False)

    model_config = SettingsConfigDict(arbitrary_types_allowed=True, extra="allow")

    def _parse_override_url(self, url: str) -> str:
        if not url.startswith("postgresql://"):
            raise ValueError("POSTGRES_URL_OVERRIDE scheme must be postgresql")

        # SQLAlchemy resolves a bare postgresql:// to psycopg 3, so the installed driver is named explicitly
        url = "postgresql+psycopg2://" + url.removeprefix("postgresql://")
        scheme, remainder = url.split("://", 1)
        if "@" in remainder and ":" in remainder.split("@")[0]:
            credentials, host_part = remainder.rsplit("@", 1)
            user, password = credentials.split(":", 1)
            return f"{scheme}://{user}:{urlparse.quote(password, safe='')}@{host_part}"

        return url

    @property
    def db_url(self) -> str:
        if self.POSTGRES_URL_OVERRIDE:
            return self._parse_override_url(self.POSTGRES_URL_OVERRIDE)

        return str(
            PostgresDsn.build(
                scheme="postgresql+psycopg2",
                username=self.POSTGRES_USER,
                password=urlparse.quote(self.POSTGRES_PASSWORD, safe=""),
                host=f"{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}",
                path=f"{self.POSTGRES_DB or ''}",
            )
        )

    @property
    def db_url_public(self) -> str:
        if self.POSTGRES_URL_OVERRIDE:
            return "Postgres Url Overridden"

        return f"postgresql://******:******@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB or ''}"


def db_provider_factory(provider_name: str, data_dir: Path, env_file: Path, env_encoding="utf-8") -> AbstractDBProvider:
    # Documented engines are only sqlite and postgres. Anything else used to
    # fall through to SQLite, so a typo such as "postgress" started a Postgres
    # deployment on a local file and reported success.
    if provider_name == "postgres":
        return PostgresProvider(_env_file=env_file, _env_file_encoding=env_encoding)
    if provider_name == "sqlite":
        return SQLiteProvider(data_dir=data_dir)
    raise ValueError(f"DB_ENGINE must be 'sqlite' or 'postgres', got {provider_name!r}")

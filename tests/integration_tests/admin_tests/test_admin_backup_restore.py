import errno
import json
import shutil
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from mealie.core.config import get_app_dirs, get_app_settings
from mealie.services.backups_v2.alchemy_exporter import AlchemyExporter
from mealie.services.backups_v2.backup_v2 import BackupV2
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser

POSTGRES_FILES = ["PG_VERSION", "base/1/PG_VERSION", "base/1/1234", "global/pg_control"]


@pytest.fixture()
def data_dir() -> Path:
    return get_app_dirs().DATA_DIR


@pytest.fixture()
def database_dump() -> dict[str, Any]:
    exporter = AlchemyExporter(get_app_settings().DB_URL)
    try:
        return exporter.dump()
    finally:
        exporter.engine.dispose()


@pytest.fixture(autouse=True)
def restore_original_state(database_dump: dict[str, Any], data_dir: Path) -> Generator[None]:
    """Put back the database and data directory because other tests share them."""
    backup_dir = get_app_dirs().BACKUP_DIR
    temp_dir = data_dir / ".temp"
    temp_dir.mkdir(exist_ok=True)
    original_paths = {*data_dir.iterdir(), *backup_dir.iterdir(), *temp_dir.iterdir()}
    original_dump = json.loads(json.dumps(database_dump))

    yield

    exporter = AlchemyExporter(get_app_settings().DB_URL)
    try:
        with exporter.engine.connect() as connection:
            has_tables = inspect(connection).has_table("alembic_version")

        if not has_tables or exporter.dump() != original_dump:
            exporter.drop_all()
            exporter.convert_types(original_dump)
            exporter.restore(original_dump)
    finally:
        exporter.engine.dispose()

    get_app_dirs().ensure_directories()
    for path in {*data_dir.iterdir(), *backup_dir.iterdir(), *temp_dir.iterdir()} - original_paths:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()


def create_backup(database: Any, files: dict[str, str] | None = None) -> str:
    path = get_app_dirs().BACKUP_DIR / f"{random_string()}.zip"
    with ZipFile(path, "w") as zip_file:
        zip_file.writestr("database.json", json.dumps(database))
        zip_file.writestr("data/test.txt", "test")
        for name, content in (files or {}).items():
            zip_file.writestr(f"data/{name}", content)

    return path.name


def write_files(directory: Path, names: list[str], content: str) -> None:
    for name in names:
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


def restore(api_client: TestClient, user: TestUser, file_name: str) -> int:
    return api_client.post(f"/api/admin/backups/{file_name}/restore", headers=user.token).status_code


def assert_app_works(api_client: TestClient, user: TestUser) -> None:
    form_data = {"username": user.email, "password": user.password}
    assert api_client.post("/api/auth/token", data=form_data).status_code == 200
    assert api_client.get("/api/users/self", headers=user.token).status_code == 200


@pytest.mark.parametrize(
    "alembic_version",
    [None, [], [{}], [{"version_num": "not-a-revision"}], [{"version_num": "head"}]],
    ids=["missing", "empty", "no_version_num", "unknown", "alias"],
)
def test_restore_rejects_unknown_schema_version(
    api_client: TestClient, admin_user: TestUser, database_dump: dict[str, Any], alembic_version: list | None
):
    if alembic_version is None:
        del database_dump["alembic_version"]
    else:
        database_dump["alembic_version"] = alembic_version

    assert restore(api_client, admin_user, create_backup(database_dump)) == 400
    assert_app_works(api_client, admin_user)


def _not_a_dict(_: dict[str, Any]) -> Any:
    return ["users"]


def _rows_not_a_list(dump: dict[str, Any]) -> Any:
    return dump | {"users": {"id": "1"}}


def _row_not_a_dict(dump: dict[str, Any]) -> Any:
    return dump | {"users": ["not-a-row"]}


def _unparsable_datetime(dump: dict[str, Any]) -> Any:
    return dump | {"users": [user | {"created_at": "not-a-date"} for user in dump["users"]]}


def _numeric_datetime(dump: dict[str, Any]) -> Any:
    return dump | {"users": [user | {"created_at": 1} for user in dump["users"]]}


def _empty_rows_not_a_list(dump: dict[str, Any]) -> Any:
    return dump | {"users": {}}


def _nested_value(dump: dict[str, Any]) -> Any:
    return dump | {"users": [user | {"full_name": {}} for user in dump["users"]]}


def _unknown_table(dump: dict[str, Any]) -> Any:
    return dump | {"not_a_table": [{"id": 1}]}


def _missing_id(dump: dict[str, Any]) -> Any:
    return dump | {"users": [{k: v for k, v in user.items() if k != "id"} for user in dump["users"]]}


@pytest.mark.parametrize(
    "malform",
    [
        _not_a_dict,
        _rows_not_a_list,
        _empty_rows_not_a_list,
        _row_not_a_dict,
        _nested_value,
        _unparsable_datetime,
        _numeric_datetime,
        _unknown_table,
        _missing_id,
    ],
)
def test_restore_malformed_tables_keeps_app_working(
    api_client: TestClient, admin_user: TestUser, database_dump: dict[str, Any], malform: Callable
):
    assert restore(api_client, admin_user, create_backup(malform(database_dump))) == 500
    assert_app_works(api_client, admin_user)


def test_restore_table_with_only_orphaned_rows(
    api_client: TestClient, admin_user: TestUser, database_dump: dict[str, Any]
):
    """Rows with invalid foreign keys are removed, which may leave nothing to insert."""
    orphan = {"id": 1, "recipee_id": str(uuid4()), "key_name": "key", "value": "value"}
    backup = create_backup(database_dump | {"api_extras": [orphan]})

    assert restore(api_client, admin_user, backup) == 200
    assert_app_works(api_client, admin_user)

    exporter = AlchemyExporter(get_app_settings().DB_URL)
    try:
        assert exporter.dump()["api_extras"] == []
    finally:
        exporter.engine.dispose()


def test_restore_rejects_directory_conflicting_with_file(
    api_client: TestClient, admin_user: TestUser, database_dump: dict[str, Any], data_dir: Path
):
    conflict = data_dir / f"{random_string()}.txt"
    conflict.write_text("live")
    # The name shows whether the backup was rejected before or after replacing the database.
    users = [user | {"full_name": "From Backup"} for user in database_dump["users"]]
    backup = create_backup(database_dump | {"users": users}, {f"{conflict.name}/test.txt": "backup"})

    assert restore(api_client, admin_user, backup) == 500
    assert conflict.read_text() == "live"
    assert_app_works(api_client, admin_user)
    assert api_client.get("/api/users/self", headers=admin_user.token).json()["fullName"] != "From Backup"


def test_restore_replaces_directory_contents(
    api_client: TestClient,
    admin_user: TestUser,
    database_dump: dict[str, Any],
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    mount = data_dir / random_string()
    write_files(mount, ["stale.txt", "stale/nested.txt", "kept/image.webp"], "live")
    backup = create_backup(database_dump, {f"{mount.name}/kept/image.webp": "backup"})

    original_rmtree = shutil.rmtree
    removed_paths: list[Path] = []

    def rmtree(path, *args, **kwargs):
        if Path(path) == mount:
            raise OSError(errno.EBUSY, "Device or resource busy", str(path))
        removed_paths.append(Path(path))
        original_rmtree(path, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(shutil, "rmtree", rmtree)
        assert restore(api_client, admin_user, backup) == 200

    assert mount not in removed_paths
    assert [path.name for path in mount.iterdir()] == ["kept"]
    assert (mount / "kept/image.webp").read_text() == "backup"
    assert_app_works(api_client, admin_user)


def test_restore_creates_missing_directory(
    api_client: TestClient, admin_user: TestUser, database_dump: dict[str, Any], data_dir: Path
):
    missing = data_dir / random_string()
    backup = create_backup(database_dump, {f"{missing.name}/nested/test.txt": "backup"})

    assert restore(api_client, admin_user, backup) == 200
    assert (missing / "nested/test.txt").read_text() == "backup"
    assert_app_works(api_client, admin_user)


@pytest.mark.parametrize("postgres_path", ["mealie-pgdata", "postgres/18/docker"])
def test_restore_leaves_live_postgres_directory_alone(
    api_client: TestClient, admin_user: TestUser, database_dump: dict[str, Any], data_dir: Path, postgres_path: str
):
    """A backup from issue #5524 contained the live Postgres data directory."""
    write_files(data_dir / postgres_path, POSTGRES_FILES, "live")
    backup = create_backup(database_dump, {f"{postgres_path}/{name}": "backup" for name in POSTGRES_FILES})

    assert restore(api_client, admin_user, backup) == 200
    for name in POSTGRES_FILES:
        assert (data_dir / postgres_path / name).read_text() == "live"
    assert_app_works(api_client, admin_user)


def test_restore_leaves_existing_backups_alone(
    api_client: TestClient, admin_user: TestUser, database_dump: dict[str, Any], data_dir: Path
):
    """Old backups can contain files from the backups directory."""
    backup = create_backup(database_dump, {"backups/nested/test.txt": "backup"})

    assert restore(api_client, admin_user, backup) == 200
    assert (data_dir / "backups" / backup).is_file()
    assert not (data_dir / "backups" / "nested").exists()
    assert_app_works(api_client, admin_user)


def test_backup_excludes_nested_directories(data_dir: Path):
    kept_dir = random_string()
    write_files(data_dir / "backups", ["nested/deep/test.txt"], "test")
    write_files(data_dir / ".temp", ["nested/deep/test.txt"], "test")
    write_files(data_dir / "mealie-pgdata", ["base/1/1234"], "test")
    write_files(data_dir / "postgres/18/docker", POSTGRES_FILES, "test")
    write_files(data_dir / kept_dir, ["nested/deep/test.txt"], "test")

    backup_v2 = BackupV2()
    try:
        backup = backup_v2.backup()
    finally:
        backup_v2.db_exporter.engine.dispose()

    with ZipFile(backup) as zip_file:
        names = zip_file.namelist()

    excluded = ("data/backups/", "data/.temp/", "data/mealie-pgdata/", "data/postgres/")
    assert not [name for name in names if name.startswith(excluded)]
    assert f"data/{kept_dir}/nested/deep/test.txt" in names

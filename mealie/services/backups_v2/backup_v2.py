import datetime
import json
import re
import shutil
from pathlib import Path
from zipfile import ZipFile

from mealie.core.config import get_app_settings
from mealie.core.settings.static import APP_VERSION
from mealie.services._base_service import BaseService
from mealie.services.backups_v2.alchemy_exporter import AlchemyExporter
from mealie.services.backups_v2.backup_file import BackupFile


class BackupSchemaMismatch(Exception): ...


class BackupV2(BaseService):
    EXCLUDE_DIRS = {"backups", ".temp", "mealie-pgdata"}
    EXCLUDE_FILES = {"mealie.db"}
    EXCLUDE_FILES_REGEX = {re.compile(r"^mealie\.log(?:\.\d+)?$")}
    EXCLUDE_EXTENTIONS = {".zip"}

    RESTORE_FILES = {".secret"}

    def __init__(self, db_url: str | None = None) -> None:
        super().__init__()

        # type - one of these has to be a string
        self.db_url: str = db_url or self.settings.DB_URL  # type: ignore

        self.db_exporter = AlchemyExporter(self.db_url)

    def _sqlite(self) -> None:
        db_file = self.settings.DB_URL.removeprefix("sqlite:///")  # type: ignore

        # Create a backup of the SQLite database
        timestamp = datetime.datetime.now(datetime.UTC).strftime("%Y.%m.%d")
        shutil.copy(db_file, self.directories.DATA_DIR.joinpath(f"mealie_{timestamp}.bak.db"))

    def _postgres(self) -> None:
        pass

    @staticmethod
    def _find_postgres_dirs(root: Path) -> set[Path]:
        """Return the Postgres data directories under root.

        A Postgres data directory contains a PG_VERSION file and a base or global directory.
        The directory name can be anything.
        """
        return {
            version_file.parent
            for version_file in root.rglob("PG_VERSION")
            if any(version_file.with_name(name).is_dir() for name in ("base", "global"))
        }

    def backup(self) -> Path:
        # sourcery skip: merge-nested-ifs, reintroduce-else, remove-redundant-continue
        timestamp = datetime.datetime.now(datetime.UTC).strftime("%Y.%m.%d.%H.%M.%S")
        short_hash = self.settings.GIT_COMMIT_HASH[:7]

        if APP_VERSION == "develop":
            backup_name = f"mealie_dev-{short_hash}_{timestamp}.zip"
        elif APP_VERSION == "nightly":
            backup_name = f"mealie_nightly-{short_hash}_{timestamp}.zip"
        else:
            backup_name = f"mealie_{APP_VERSION}_{timestamp}.zip"

        backup_file = self.directories.BACKUP_DIR / backup_name

        database_json = self.db_exporter.dump()

        postgres_dirs = self._find_postgres_dirs(self.directories.DATA_DIR) - {self.directories.DATA_DIR}

        with ZipFile(backup_file, "w") as zip_file:
            zip_file.writestr("database.json", json.dumps(database_json))

            for data_file in self.directories.DATA_DIR.glob("**/*"):
                if data_file.name in self.EXCLUDE_FILES:
                    continue

                if any(pattern.search(data_file.name) for pattern in self.EXCLUDE_FILES_REGEX):
                    continue

                if data_file.is_file() and data_file.suffix not in self.EXCLUDE_EXTENTIONS:
                    relative_path = data_file.relative_to(self.directories.DATA_DIR)

                    if not self.EXCLUDE_DIRS.isdisjoint(relative_path.parent.parts):
                        continue

                    if not postgres_dirs.isdisjoint(data_file.parents):
                        continue

                    zip_file.write(data_file, f"data/{relative_path}")

        return backup_file

    def _find_dirs_to_restore(self, data_path: Path) -> list[Path]:
        """Return the backup data directories that can replace the live directories.

        The restore skips excluded directories and directories with Postgres data. The live
        directories with Postgres data must stay intact.
        """
        dirs = []
        for f in data_path.iterdir():
            if not f.is_dir() or f.name in self.EXCLUDE_DIRS:
                continue

            destination = self.directories.DATA_DIR / f.name
            if self._find_postgres_dirs(f) or self._find_postgres_dirs(destination):
                self.logger.warning(f"Skipped data directory '{f.name}': it contains Postgres data")
                continue

            if destination.exists() and not destination.is_dir():
                raise ValueError(
                    f"Invalid backup file. The backup has a directory named '{f.name}', "
                    "but the data directory has a file with that name"
                )

            dirs.append(f)

        return dirs

    def _copy_data(self, data_path: Path, dirs: list[Path]) -> None:
        for file_name in self.RESTORE_FILES:
            if data_path.joinpath(file_name).is_file():
                shutil.copyfile(data_path / file_name, self.directories.DATA_DIR / file_name)

        for f in dirs:
            destination = self.directories.DATA_DIR / f.name

            # The destination can be a mount point. Remove its contents but keep the directory.
            if destination.is_dir():
                for child in destination.iterdir():
                    if child.is_dir() and not child.is_symlink():
                        shutil.rmtree(child)
                    else:
                        child.unlink()

            shutil.copytree(f, destination, dirs_exist_ok=True)

        # since we copied a new .secret, AppSettings has the wrong secret info
        self.logger.info("invalidating appsettings cache")
        get_app_settings.cache_clear()
        self.settings = get_app_settings()

    def restore(self, backup_path: Path) -> None:
        self.logger.info("initializing backup restore")

        backup = BackupFile(backup_path)

        if self.settings.DB_ENGINE == "sqlite":
            self._sqlite()
        elif self.settings.DB_ENGINE == "postgres":
            self._postgres()

        with backup as contents:
            # ================================
            # Validation
            if not contents.validate():
                self.logger.error(
                    "Invalid backup file. file does not contain required elements (data directory and database.json)"
                )
                raise ValueError("Invalid backup file")

            if not contents.validate_tables():
                self.logger.error("Invalid backup file. database.json does not map table names to lists of rows")
                raise ValueError("Invalid backup file")

            schema_version = contents.schema_version()
            if schema_version not in self.db_exporter.known_revisions():
                self.logger.error(f"Invalid backup file. Unknown database schema version '{schema_version}'")
                raise BackupSchemaMismatch(f"Unknown database schema version '{schema_version}'")

            database_json = self.db_exporter.convert_types(contents.read_tables())
            self.db_exporter.validate_schema(database_json)
            dirs_to_restore = self._find_dirs_to_restore(contents.data_directory)

            # ================================
            # Purge Database

            self.logger.info("dropping all database tables")
            self.db_exporter.drop_all()

            # ================================
            # Restore Database

            self.logger.info("importing database tables")
            self.db_exporter.restore(database_json)

            self.logger.info("database tables imported successfully")

            self.logger.info("restoring data directory")
            self._copy_data(contents.data_directory, dirs_to_restore)
            self.logger.info("data directory restored successfully")
        self.logger.info("backup restore complete")

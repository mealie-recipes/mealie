import tempfile
from dataclasses import dataclass
from pathlib import Path

from slugify import slugify

from mealie.schema.reports.reports import ReportEntryCreate

from ._migration_base import BaseMigrator
from .utils.migration_alias import MigrationAlias
from .utils.migration_helpers import MigrationReaders, extract_zip, glob_walker, servings_to_yield, split_by_comma


@dataclass
class NextcloudDir:
    name: str
    recipe: dict
    image: Path | None = None

    @property
    def slug(self):
        return slugify(self.recipe.get("name"))

    @classmethod
    def from_dir(cls, dir: Path):
        try:
            json_file = next(dir.glob("*.json"))
        except StopIteration:
            return None

        try:  # TODO: There's got to be a better way to do this.
            image_file = next(dir.glob("full.*"))
        except StopIteration:
            image_file = None

        return cls(name=dir.name, recipe=MigrationReaders.json(json_file), image=image_file)


class NextcloudMigrator(BaseMigrator):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.name = "nextcloud"

        self.key_aliases = [
            MigrationAlias(key="tags", alias="keywords", func=split_by_comma),
            MigrationAlias(key="orgURL", alias="url", func=None),
            MigrationAlias(key="totalTime", alias="totalTime", func=None),
            MigrationAlias(key="prepTime", alias="prepTime", func=None),
            MigrationAlias(key="performTime", alias="cookTime", func=None),
            MigrationAlias(key="recipeYield", alias="recipeYield", func=servings_to_yield),
        ]

    @classmethod
    def get_zip_base_path(cls, path: Path) -> Path:
        potential_path = super().get_zip_base_path(path)
        if path == potential_path:
            return path

        # make sure we didn't accidentally open a recipe dir
        if (potential_path / "recipe.json").exists():
            return path
        else:
            return potential_path

    def _migrate(self) -> None:
        # Unzip File into temp directory

        # get potential recipe dirs
        with tempfile.TemporaryDirectory() as tmpdir:
            extract_zip(self.archive, tmpdir)

            base_dir = self.get_zip_base_path(Path(tmpdir))
            potential_recipe_dirs = glob_walker(base_dir, glob_str="**/[!.]*.json", return_parent=True)
            nextcloud_dirs = {y.slug: y for x in potential_recipe_dirs if (y := NextcloudDir.from_dir(x))}

            # kept in step with `all_recipes`, so each result can be paired with its source directory
            imported_dirs: list[NextcloudDir] = []
            all_recipes = []
            for _, nc_dir in nextcloud_dirs.items():
                try:
                    recipe = self.clean_recipe_dictionary(nc_dir.recipe)
                    all_recipes.append(recipe)
                    imported_dirs.append(nc_dir)
                except Exception as e:
                    self.logger.exception(e)
                    self.report_entries.append(
                        ReportEntryCreate(
                            report_id=self.report_id,
                            success=False,
                            message=f"Failed to import {nc_dir.name}",
                            exception=f"{e.__class__.__name__}: {e}",
                        )
                    )

            all_statuses = self.import_recipes_to_database(all_recipes)

            # the saved slug differs from the source's when a recipe with the same name already exists
            for (slug, recipe_id, status), nc_dir in zip(all_statuses, imported_dirs, strict=True):
                if status and recipe_id and nc_dir.image:
                    self.import_image(slug, nc_dir.image, recipe_id, extraction_root=base_dir)

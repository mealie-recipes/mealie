import re as re
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import ClassVar, Self
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from humps import decamelize
from pydantic import UUID4, BaseModel
from slugify import slugify
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.util import identity_key
from sqlalchemy.sql import operators

from mealie.core.exceptions import NoEntryFound
from mealie.db.models._model_utils.datetime import NaiveDateTime
from mealie.db.models.household import Household, HouseholdToRecipe
from mealie.db.models.recipe.category import Category
from mealie.db.models.recipe.ingredient import (
    IngredientFoodModel,
    RecipeIngredientModel,
    RecipeIngredientSubstitutionModel,
)
from mealie.db.models.recipe.recipe import RecipeModel
from mealie.db.models.recipe.tag import Tag
from mealie.db.models.recipe.tool import Tool
from mealie.db.models.users.user_to_recipe import UserToRecipe
from mealie.db.models.users.users import User
from mealie.pkgs import cache
from mealie.schema.cookbook.cookbook import CookBookOut
from mealie.schema.recipe import RecipeOut
from mealie.schema.recipe.recipe import RecipeDraft, RecipePagination, RecipeSummary, create_recipe_slug
from mealie.schema.recipe.recipe_suggestion import RecipeSuggestionQuery
from mealie.schema.response.pagination import PaginationQuery
from mealie.services.query_filter.builder import QueryFilterBuilder

from ..db.models._model_base import SqlAlchemyBase
from ._recipe_suggestions import RecipeSuggestionMixin
from .repository_generic import HouseholdRepositoryGeneric


class LastMadeType(NaiveDateTime):
    """Null checks on a coalesced last_made look at the value beneath the fallback date"""

    cache_ok = True

    class comparator_factory(sa.types.TypeDecorator.Comparator):
        def operate(self, op, *other, **kwargs):
            if op in (operators.is_, operators.is_not):
                value, _fallback = self.expr.clauses
                return op(value, *other, **kwargs)
            return super().operate(op, *other, **kwargs)


class RepositoryRecipes(RecipeSuggestionMixin, HouseholdRepositoryGeneric[RecipeOut, RecipeModel]):
    _order_by_aliases: ClassVar[dict[str, str]] = {"name": "name_normalized"}
    user_id: UUID4 | None = None
    _last_made_household_id: UUID4 | None = None

    @property
    def column_aliases(self) -> dict[str, sa.ColumnElement]:
        if not self.user_id:
            if self._last_made_household_id:
                return {"last_made": self._get_last_made_col_alias()}
            return {}

        return {
            "last_made": self._get_last_made_col_alias(),
            "rating": self._get_rating_col_alias(),
        }

    def by_user(self: Self, user_id: UUID4) -> Self:
        """Add a user_id to the repo, which will be used to handle recipe ratings and other user-specific data"""
        self.user_id = user_id
        return self

    def _get_last_made_col_alias(self) -> sa.ColumnElement:
        """
        Computed last_made which uses `HouseholdToRecipe.last_made` for the user's household (without a user,
        for the household of the public cookbook being read), otherwise an arbitrarily low date
        """

        household_id = (
            sa.select(User.household_id).where(User.id == self.user_id).scalar_subquery()
            if self.user_id
            else self._last_made_household_id
        )
        last_made_subquery = (
            sa.select(HouseholdToRecipe.last_made)
            .where(
                HouseholdToRecipe.recipe_id == self.model.id,
                HouseholdToRecipe.household_id == household_id,
            )
            .correlate(self.model)
            .scalar_subquery()
        )
        return sa.func.coalesce(
            last_made_subquery, datetime(year=1900, month=1, day=1, tzinfo=UTC), type_=LastMadeType()
        )

    def _get_rating_col_alias(self) -> sa.ColumnElement:
        """Computed rating which uses the user's rating if it exists, otherwise falling back to the recipe's rating"""

        effective_rating = sa.case(
            (
                sa.exists().where(
                    UserToRecipe.recipe_id == self.model.id,
                    UserToRecipe.user_id == self.user_id,
                    UserToRecipe.rating != None,  # noqa E711
                    UserToRecipe.rating > 0,
                ),
                sa.select(sa.func.max(UserToRecipe.rating))
                .where(UserToRecipe.recipe_id == self.model.id, UserToRecipe.user_id == self.user_id)
                .correlate(self.model)
                .scalar_subquery(),
            ),
            else_=sa.case(
                (self.model.rating == 0, None),
                else_=self.model.rating,
            ),
        )
        return sa.cast(effective_rating, sa.Float)

    def _validate_last_made_query(self, query: PaginationQuery | RecipeSuggestionQuery) -> None:
        if self.user_id:
            return

        if query.order_by and any(
            decamelize(value.split(":", 1)[0].strip()) == "last_made" for value in query.order_by.split(",")
        ):
            raise HTTPException(400, "last_made is only available for authenticated household queries")

        if query.query_filter:
            try:
                builder = QueryFilterBuilder(query.query_filter)
            except ValueError:
                # Let the existing query filter handling return the API's normal 400 response.
                return

            if any(
                getattr(component, "attribute_name", None) == "last_made" for component in builder.filter_components
            ):
                raise HTTPException(400, "last_made is only available for authenticated household queries")

    def create(self, document: RecipeDraft) -> RecipeOut:  # type: ignore[override]
        if not document.name:
            raise ValueError("A recipe needs a name before it is saved")

        max_retries = 10
        original_name = document.name
        name_suffix = 0

        for i in range(1, max_retries + 1):
            try:
                return super().create(document)
            except IntegrityError:
                self.session.rollback()
                if i >= max_retries:
                    raise

                # Existing names must not consume retries reserved for failed writes.
                # Slugs are unique across the group, including other households.
                while True:
                    name_suffix += 1
                    suffix = f"-{name_suffix}"
                    base_slug = create_recipe_slug(original_name, max_length=250 - len(suffix)).rstrip("-")
                    document.name = f"{original_name} ({name_suffix})"
                    document.slug = f"{base_slug}{suffix}"
                    exists = self.session.scalar(
                        sa.select(
                            sa.exists().where(
                                self.model.group_id == document.group_id,
                                self.model.slug == document.slug,
                            )
                        )
                    )
                    if not exists:
                        break

        raise RuntimeError(f"Failed to create recipe '{original_name}' after {max_retries} attempts")

    def _delete_recipe(self, recipe: RecipeModel) -> RecipeOut:
        recipe_as_model = self.schema.model_validate(recipe)

        # first remove UserToRecipe entries so we don't run into stale data errors
        try:
            user_to_recipe_delete_query = sa.delete(UserToRecipe).where(UserToRecipe.recipe_id == recipe.id)
            self.session.execute(user_to_recipe_delete_query)
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

        # remove the recipe
        try:
            self.session.delete(recipe)
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

        return recipe_as_model

    def delete(self, value, match_key: str | None = None) -> RecipeOut:
        match_key = match_key or self.primary_key
        recipe_in_db = self._query_one(value, match_key)
        return self._delete_recipe(recipe_in_db)

    def delete_many(self, values: Iterable) -> list[RecipeOut]:
        query = self._query().filter(self.model.slug.in_(values)).filter_by(**self._filter_builder())
        recipes_in_db = self.session.execute(query).unique().scalars().all()
        results: list[RecipeOut] = []

        # we create a delete statement for each row
        # we don't delete the whole query in one statement because postgres doesn't cascade correctly
        for recipe_in_db in recipes_in_db:
            results.append(self._delete_recipe(recipe_in_db))

        try:
            self.session.commit()
        except Exception as e:
            self.session.rollback()
            raise e

        return results

    def update_image(self, slug: str, _: str | None = None) -> str:
        entry: RecipeModel = self._query_one(match_value=slug)
        entry.image = cache.new_key()
        self.session.commit()

        return entry.image

    def delete_image(self, slug: str, _: str | None = None):
        entry: RecipeModel = self._query_one(match_value=slug)
        entry.image = None
        self.session.commit()

    def count_uncategorized(self, count=True, override_schema=None):
        return self._count_attribute(
            attribute_name=RecipeModel.recipe_category,
            attr_match=None,
            count=count,
            override_schema=override_schema,
        )

    def count_untagged(self, count=True, override_schema=None):
        return self._count_attribute(
            attribute_name=RecipeModel.tags,
            attr_match=None,
            count=count,
            override_schema=override_schema,
        )

    def _uuids_for_items(self, items: list[UUID | str] | None, model: type[SqlAlchemyBase]) -> list[UUID] | None:
        if not items:
            return None
        ids: list[UUID] = []
        slugs: list[str] = []

        for i in items:
            if isinstance(i, UUID):
                ids.append(i)
            else:
                try:
                    i_as_uuid = UUID(i)
                    ids.append(i_as_uuid)
                except ValueError:
                    slugs.append(i)

        if not slugs:
            return ids
        additional_ids = self.session.execute(sa.select(model.id).filter(model.slug.in_(slugs))).scalars().all()
        return ids + additional_ids

    def _resolve_organizer(self, model: type[Tag] | type[Category] | type[Tool], name: str) -> dict:
        """Look up an organizer (tag/category/tool) by name in this group, creating it if absent.

        Matching is by name first, then by slug. Names are not unique per group, but the slug is
        (`tags_slug_group_id_key` and friends), so a name that only differs by characters the slug
        drops -- "Veggie!" against an existing "Veggie" -- must resolve to the existing row. Without
        the slug lookup the insert violates that constraint and the request fails with a misleading
        "Recipe already exists".

        A name that slugifies to nothing is left to the insert, so it still fails the constraint
        rather than matching some other organizer. Emoji and punctuation-only names all share the
        empty slug, so matching on it would let "🔥" silently resolve to an existing "🍕".

        The two lookups are separate queries rather than one `or_` because a name and a slug can
        point at different rows: on a database whose `lower()` only folds ASCII, "Ξηροί καρποί" and
        "ξηροί καρποί" are distinct names with distinct slugs, yet the first name-matches the
        second and slug-matches itself. Combining them matches both rows and
        `scalar_one_or_none()` raises `MultipleResultsFound`. Name wins when both match, as above.

        Race-safe under concurrent updates: if two requests create the same organizer name
        at once, the loser's IntegrityError is caught and it re-selects the winner's row
        instead of erroring or creating a duplicate.
        """
        normalized_name = name.strip()
        max_attempts = 10
        slug = slugify(normalized_name)
        in_group = model.group_id == self.group_id
        name_matches = sa.func.lower(model.name) == normalized_name.lower()

        for attempt in range(1, max_attempts + 1):
            existing = self.session.execute(sa.select(model).where(in_group, name_matches)).scalar_one_or_none()
            if existing is None and slug:
                existing = self.session.execute(
                    sa.select(model).where(in_group, model.slug == slug)
                ).scalar_one_or_none()
            if existing:
                return {
                    "id": str(existing.id),
                    "group_id": str(existing.group_id),
                    "name": existing.name,
                    "slug": existing.slug,
                }

            try:
                # A concurrent insert must only roll back this organizer, retaining the recipe lock
                # and any organizers already created in the outer transaction.
                with self.session.begin_nested():
                    new_obj = model(session=self.session, name=normalized_name, group_id=self.group_id)
                    self.session.add(new_obj)
                    self.session.flush()
            except IntegrityError:
                if attempt >= max_attempts:
                    raise
                continue

            return {
                "id": str(new_obj.id),
                "group_id": str(new_obj.group_id),
                "name": new_obj.name,
                "slug": new_obj.slug,
            }

        raise RuntimeError(f"Failed to resolve organizer '{name}' after {max_attempts} attempts")

    def _lock_and_load(self, match_value: str | int | UUID4, match_key: str | None = None) -> RecipeModel:
        """Lock one recipe row and load its committed state.

        An update deletes the child rows in the session and inserts new rows. Two concurrent updates load
        the same child rows, so the second update deletes zero rows and inserts duplicates. A lock forces
        the second update to wait until the first update commits. A reload with populate_existing then
        refreshes the recipe row and its relations from committed state.
        """
        key = match_key or self.primary_key
        fltr = self._filter_builder(**{key: match_value})
        recipe_id = self.session.execute(sa.select(RecipeModel.id).filter_by(**fltr)).scalar_one_or_none()
        if recipe_id is None:
            raise NoEntryFound("Recipe not found.")

        if self.session.get_bind().dialect.name == "sqlite":
            # SQLite has no row locks; a no-op write acquires the database write lock until commit.
            update_stmt = (
                sa.update(RecipeModel)
                .where(RecipeModel.id == recipe_id)
                .values(update_at=RecipeModel.update_at)
                .execution_options(synchronize_session=False)
            )
            matched = self.session.execute(update_stmt).rowcount > 0
        else:
            select_stmt = sa.select(RecipeModel.id).where(RecipeModel.id == recipe_id).with_for_update()
            matched = self.session.execute(select_stmt).scalar_one_or_none() is not None

        if not matched:
            raise NoEntryFound("Recipe not found.")

        existing = self.session.identity_map.get(identity_key(RecipeModel, (recipe_id,)))
        if existing is not None:
            self.session.expire(existing)

        entry = (
            self.session.execute(
                self._query().filter_by(**self._filter_builder(id=recipe_id)).execution_options(populate_existing=True)
            )
            .unique()
            .scalars()
            .one_or_none()
        )
        if entry is None:
            raise NoEntryFound("Recipe not found.")
        return entry

    def _update_locked(self, entry: RecipeModel, new_data: dict) -> RecipeOut:
        if new_name := new_data.get("name"):
            new_data["slug"] = entry.slug if new_name == entry.name else create_recipe_slug(new_name)

        # Never let a payload move the row onto another recipe, or out of this group.
        new_data["id"] = entry.id
        new_data["group_id"] = entry.group_id

        # Ownership may be reassigned by the payload (validated by RecipeService);
        # a missing or null owner/household keeps the stored one, so payloads that
        # omit them can't cause integrity errors.
        for field in ("user_id", "household_id"):
            if new_data.get(field) is None:
                new_data[field] = getattr(entry, field)

        # If slug is still missing after name-based recalculation, fall back to existing slug.
        if not new_data.get("slug"):
            new_data["slug"] = entry.slug

        # Resolve organizers by id (validated to belong to this group) or by name, creating them
        # in the group if needed. A client-supplied id from another group is never trusted as-is.
        organizer_models = {"tags": Tag, "recipe_category": Category, "tools": Tool}
        for field, model in organizer_models.items():
            resolved = []
            for organizer in new_data.get(field) or []:
                existing = None
                organizer_id = organizer.get("id")
                if organizer_id:
                    try:
                        organizer_uuid = organizer_id if isinstance(organizer_id, UUID) else UUID(str(organizer_id))
                    except ValueError:
                        organizer_uuid = None

                    if organizer_uuid:
                        existing = self.session.execute(
                            sa.select(model).where(model.id == organizer_uuid, model.group_id == self.group_id)
                        ).scalar_one_or_none()

                if existing:
                    resolved.append(
                        {
                            "id": str(existing.id),
                            "group_id": str(existing.group_id),
                            "name": existing.name,
                            "slug": existing.slug,
                        }
                    )
                elif organizer.get("name"):
                    resolved.append(self._resolve_organizer(model, organizer["name"]))
            new_data[field] = resolved

        entry.update(session=self.session, **new_data)
        self.session.commit()
        return self.schema.model_validate(entry)

    def patch(
        self, match_value: str | int | UUID4, new_data: dict | BaseModel, match_key: str | None = None
    ) -> RecipeOut:
        new_data = new_data if isinstance(new_data, dict) else new_data.model_dump()
        entry = self._lock_and_load(match_value, match_key=match_key)
        entry_as_dict = self.schema.model_validate(entry).model_dump()
        entry_as_dict.update(new_data)
        return self._update_locked(entry, entry_as_dict)

    def update(  # type: ignore[override]
        self, match_value: str | int | UUID4, new_data: dict | RecipeOut | RecipeDraft, match_key: str | None = None
    ) -> RecipeOut:
        new_data = new_data if isinstance(new_data, dict) else new_data.model_dump()
        entry = self._lock_and_load(match_value, match_key=match_key)
        return self._update_locked(entry, new_data)

    def page_all(  # type: ignore
        self,
        pagination: PaginationQuery,
        override=None,
        cookbook: CookBookOut | None = None,
        categories: list[UUID4 | str] | None = None,
        tags: list[UUID4 | str] | None = None,
        tools: list[UUID4 | str] | None = None,
        foods: list[UUID4 | str] | None = None,
        households: list[UUID4 | str] | None = None,
        require_all_categories=True,
        require_all_tags=True,
        require_all_tools=True,
        require_all_foods=True,
        expand_foods=True,
        search: str | None = None,
        extra_filter: sa.ColumnElement[bool] | None = None,
    ) -> RecipePagination:
        # Copy this, because calling methods (e.g. tests) might rely on it not getting mutated
        pagination_result = pagination.model_copy()
        q = sa.select(self.model).filter(self.model.household_id.is_not(None))

        fltr = self._filter_builder()
        q = q.filter_by(**fltr)
        if extra_filter is not None:
            q = q.filter(extra_filter)

        # Checked before the cookbook's own filter is added: only that one may use last_made without a user
        self._validate_last_made_query(pagination_result)

        if cookbook:
            pagination_result.query_filter = QueryFilterBuilder.combine_filters(
                pagination_result.query_filter, cookbook.query_filter_string
            )
        else:
            category_ids = self._uuids_for_items(categories, Category)
            tag_ids = self._uuids_for_items(tags, Tag)
            tool_ids = self._uuids_for_items(tools, Tool)
            household_ids = self._uuids_for_items(households, Household)
            filters = self._build_recipe_filter(
                categories=category_ids,
                tags=tag_ids,
                tools=tool_ids,
                foods=foods,
                households=household_ids,
                require_all_categories=require_all_categories,
                require_all_tags=require_all_tags,
                require_all_tools=require_all_tools,
                require_all_foods=require_all_foods,
                expand_foods=expand_foods,
            )
            q = q.filter(*filters)
        if search:
            q = self.add_search_to_query(q, self.schema, search)

        if not pagination_result.order_by and not search:
            # default ordering if not searching
            pagination_result.order_by = "created_at"

        # Without a user, a public cookbook's filter resolves last_made against the cookbook's household
        if cookbook and not self.user_id:
            self._last_made_household_id = cookbook.household_id
        try:
            q, count, total_pages = self.add_pagination_to_query(q, pagination_result)
        finally:
            self._last_made_household_id = None

        # Apply options late, so they do not get used for counting
        q = q.options(*RecipeSummary.loader_options())
        try:
            self.logger.debug(f"Recipe Pagination Query: {pagination_result}")
            data = self.session.execute(q).scalars().unique().all()
        except Exception as e:
            self._log_exception(e)
            self.session.rollback()
            raise e

        items = [RecipeSummary.model_validate(item) for item in data]
        return RecipePagination(
            page=pagination_result.page,
            per_page=pagination_result.per_page,
            total=count,
            total_pages=total_pages,
            items=items,
        )

    @staticmethod
    def _recipes_using_foods(foods: Sequence[UUID4 | str], expand_foods: bool = True) -> sa.ColumnElement:
        """
        Recipes with an ingredient that uses any of `foods` (or their children if expand_foods is True):
        it calls for the food, or offers it as a substitute.

        The two are the same thing as far as the recipe is concerned: both are lost if the food
        goes away, which is what makes this the right question for the food delete warning.

        Built as a UNION of the two lookups rather than an OR inside `recipe_ingredient.any()`: the
        OR can't use the food_id indexes, so it checked every ingredient of every recipe.
        """

        if expand_foods:
            food_ids_expr: sa.Select | Sequence[UUID4 | str] = sa.select(IngredientFoodModel.id).where(
                sa.or_(
                    IngredientFoodModel.id.in_(foods),
                    IngredientFoodModel.parent_id.in_(foods),
                )
            )
        else:
            food_ids_expr = foods

        return RecipeModel.id.in_(
            sa.union(
                sa.select(RecipeIngredientModel.recipe_id).where(RecipeIngredientModel.food_id.in_(food_ids_expr)),
                sa.select(RecipeIngredientModel.recipe_id)
                .join(
                    RecipeIngredientSubstitutionModel,
                    RecipeIngredientSubstitutionModel.ingredient_id == RecipeIngredientModel.id,
                )
                .where(RecipeIngredientSubstitutionModel.substitute_food_id.in_(food_ids_expr)),
            )
        )

    def _build_recipe_filter(
        self,
        categories: list[UUID4] | None = None,
        tags: list[UUID4] | None = None,
        tools: list[UUID4] | None = None,
        foods: Sequence[UUID4 | str] | None = None,
        households: list[UUID4] | None = None,
        require_all_categories: bool = True,
        require_all_tags: bool = True,
        require_all_tools: bool = True,
        require_all_foods: bool = True,
        expand_foods: bool = True,
    ) -> list:
        fltr: list[sa.ColumnElement] = []
        if self.group_id:
            fltr.append(RecipeModel.group_id == self.group_id)
        if self.household_id:
            fltr.append(RecipeModel.household_id == self.household_id)

        if categories:
            if require_all_categories:
                fltr.extend(RecipeModel.recipe_category.any(Category.id == cat_id) for cat_id in categories)
            else:
                fltr.append(RecipeModel.recipe_category.any(Category.id.in_(categories)))

        if tags:
            if require_all_tags:
                fltr.extend(RecipeModel.tags.any(Tag.id == tag_id) for tag_id in tags)
            else:
                fltr.append(RecipeModel.tags.any(Tag.id.in_(tags)))

        if tools:
            if require_all_tools:
                fltr.extend(RecipeModel.tools.any(Tool.id == tool_id) for tool_id in tools)
            else:
                fltr.append(RecipeModel.tools.any(Tool.id.in_(tools)))
        if foods:
            if require_all_foods:
                fltr.extend(self._recipes_using_foods([food], expand_foods=expand_foods) for food in foods)
            else:
                fltr.append(self._recipes_using_foods(foods, expand_foods=expand_foods))
        if households:
            fltr.append(RecipeModel.household_id.in_(households))
        return fltr

    def get_random(self, limit=1) -> list[RecipeOut]:
        stmt = (
            sa.select(RecipeModel).filter(RecipeModel.household_id.is_not(None)).order_by(sa.func.random()).limit(limit)
        )  # Postgres and SQLite specific
        if self.group_id:
            stmt = stmt.filter(RecipeModel.group_id == self.group_id)
        if self.household_id:
            stmt = stmt.filter(RecipeModel.household_id == self.household_id)

        return [self.schema.model_validate(x) for x in self.session.execute(stmt).scalars().all()]

    def get_by_slug(self, group_id: UUID4, slug: str) -> RecipeOut | None:
        stmt = sa.select(RecipeModel).filter(RecipeModel.group_id == group_id, RecipeModel.slug == slug)
        dbrecipe = self.session.execute(stmt).scalars().one_or_none()
        if dbrecipe is None:
            return None
        return self.schema.model_validate(dbrecipe)

    def all_ids(self, group_id: UUID4) -> Sequence[UUID4]:
        stmt = sa.select(RecipeModel.id).filter(RecipeModel.group_id == group_id)
        return self.session.execute(stmt).scalars().all()

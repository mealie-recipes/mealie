from collections.abc import Sequence
from uuid import UUID

from pydantic import UUID4, BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import joinedload, with_expression

from mealie.db.models.household.shopping_list import ShoppingListItem
from mealie.db.models.recipe.ingredient import (
    IngredientFoodModel,
    RecipeIngredientModel,
    RecipeIngredientSubstitutionModel,
)
from mealie.schema.recipe.recipe_ingredient import IngredientFoodCreate, IngredientFoodOut

from .repository_generic import GroupRepositoryGeneric


class RepositoryFood(GroupRepositoryGeneric[IngredientFoodOut, IngredientFoodModel]):
    def _validate_parent(self, food_id: UUID4 | None, parent_id: UUID4 | None) -> None:
        if not parent_id:
            return

        if food_id and parent_id == food_id:
            raise ValueError("A food cannot be its own parent")

        parent = (
            self.session.execute(
                select(IngredientFoodModel).where(
                    IngredientFoodModel.id == parent_id,
                    IngredientFoodModel.group_id == self.group_id,
                )
            )
            .scalars()
            .one_or_none()
        )
        if not parent:
            raise ValueError("Parent food does not exist in the same group")

        if parent.parent_id is not None:
            raise ValueError("A food that has a parent cannot be a parent (maximum 2 levels allowed)")

        if food_id:
            has_children = (
                self.session.execute(
                    select(IngredientFoodModel.id).where(IngredientFoodModel.parent_id == food_id).limit(1)
                ).scalar_one_or_none()
                is not None
            )
            if has_children:
                raise ValueError("A food that has children cannot have a parent (maximum 2 levels allowed)")

    def create(self, data: IngredientFoodCreate | BaseModel | dict) -> IngredientFoodOut:
        data_dict = data if isinstance(data, dict) else data.model_dump()
        self._validate_parent(data_dict.get("id"), data_dict.get("parent_id"))
        return super().create(data)

    def update(self, match_value: str | int | UUID4, new_data: dict | BaseModel) -> IngredientFoodOut:
        data_dict = new_data if isinstance(new_data, dict) else new_data.model_dump()
        food_id = match_value if isinstance(match_value, UUID) else UUID(str(match_value))
        self._validate_parent(food_id, data_dict.get("parent_id"))
        return super().update(match_value, new_data)

    def delete(self, value, match_key: str | None = None) -> IngredientFoodOut:
        match_key = match_key or self.primary_key
        result = self._query_one(value, match_key)
        self.session.execute(
            update(IngredientFoodModel).where(IngredientFoodModel.parent_id == result.id).values(parent_id=None)
        )
        return super().delete(value, match_key)

    def _query(self, override_schema=None, with_options=True):
        q = super()._query(override_schema=override_schema, with_options=with_options)
        count_sq = (
            select(func.count(func.distinct(RecipeIngredientModel.recipe_id)))
            .where(RecipeIngredientModel.food_id == IngredientFoodModel.id)
            .correlate(IngredientFoodModel)
            .scalar_subquery()
        )
        return q.options(with_expression(IngredientFoodModel.recipe_count, count_sq))

    def _get_food(self, id: UUID4) -> IngredientFoodModel:
        stmt = select(self.model).filter_by(**self._filter_builder(**{"id": id}))
        return self.session.execute(stmt).scalars().one()

    def get_empty(self) -> Sequence[IngredientFoodModel]:
        # a food is only "unused" if it's absent from recipe ingredients,
        # shopping list items, and has no child foods (it is not a food family parent);
        # IngredientFoodModel has no ORM relationship to ShoppingListItem, so we
        # check the latter via an EXISTS subquery
        used_in_shopping_lists = (
            select(ShoppingListItem.id)
            .where(ShoppingListItem.food_id == IngredientFoodModel.id)
            .correlate(IngredientFoodModel)
            .exists()
        )
        stmt = (
            select(IngredientFoodModel)
            .filter(
                ~IngredientFoodModel.ingredients.any(),
                ~IngredientFoodModel.children.any(),
                ~used_in_shopping_lists,
            )
            .filter_by(**self._filter_builder())
        )
        return self.session.execute(stmt).scalars().all()

    def _merge_substitutions(self, from_model: IngredientFoodModel, to_model: IngredientFoodModel) -> None:
        """
        Moves both directions of the merged-away food's substitutions onto the target.

        Left alone these are cascade-deleted with the food, silently dropping substitutions
        the user never touched. Substitutions that would become self-referential or duplicate once
        the two foods are one are deliberately left behind to go with it.
        """

        to_food = to_model.id

        # both sides are read up front, so the sets aren't invalidated as rows are moved
        existing_substitute_ids = {row.substitute_food_id for row in to_model.substitutions if row.substitute_food_id}
        existing_source_ids = {row.food_id for row in to_model.substitution_references}
        outbound = list(from_model.substitutions)
        inbound = list(from_model.substitution_references)

        for row in outbound:
            if row.substitute_food_id is not None:
                # `from -> to` becomes a self-substitution once the foods are one, and
                # `from -> S` duplicates an existing `to -> S`
                if row.substitute_food_id == to_food or row.substitute_food_id in existing_substitute_ids:
                    continue

                existing_substitute_ids.add(row.substitute_food_id)

            # note-only substitutions carry no food reference and always survive the merge
            to_model.substitutions.append(row)

        for row in inbound:
            # `to -> from` is the mirror self-substitution, and `X -> from` duplicates an `X -> to`
            if row.food_id == to_food or row.food_id in existing_source_ids:
                continue

            existing_source_ids.add(row.food_id)
            to_model.substitution_references.append(row)

    def _merge_recipe_substitutions(self, from_food: UUID4, to_food: UUID4) -> None:
        """
        Repoints the recipe-tier substitutions aimed at the merged-away food.

        These rows hang off ingredient lines rather than off the food, so moving the ingredients
        does not carry them along; left alone they are cascade-deleted with the food, dropping
        substitutions the recipes still want. Rows that would become self-referential or
        duplicate once the two foods are one are deleted instead, since that is what they say.
        """

        # both ids are matched, so this reads the same whether or not the ingredient move has
        # been flushed yet: either way those ingredients end up calling for the target
        merged_food_ids = [from_food, to_food]
        stmt = (
            select(RecipeIngredientSubstitutionModel)
            .filter(RecipeIngredientSubstitutionModel.substitute_food_id.in_(merged_food_ids))
            .options(joinedload(RecipeIngredientSubstitutionModel.ingredient))
            .order_by(
                RecipeIngredientSubstitutionModel.ingredient_id,
                RecipeIngredientSubstitutionModel.position,
            )
        )

        # the recipe tier has no unique constraint to lean on, so duplicates are collapsed here,
        # keeping the first the same way the schema does when it prunes a payload
        repointed_ingredient_ids: set[int] = set()
        repointed_ids: list[UUID4] = []
        for row in self.session.execute(stmt).unique().scalars().all():
            if row.ingredient.food_id in merged_food_ids or row.ingredient_id in repointed_ingredient_ids:
                self.session.delete(row)
                continue

            repointed_ingredient_ids.add(row.ingredient_id)
            repointed_ids.append(row.id)

        # the session doesn't autoflush, and deleting the food actively loads its substitution rows
        # to cascade over them, so the repoint is written straight to the database rather than left
        # pending on the rows, where it would be read back still pointing at the old food
        if repointed_ids:
            self.session.execute(
                update(RecipeIngredientSubstitutionModel)
                .where(RecipeIngredientSubstitutionModel.id.in_(repointed_ids))
                .values(substitute_food_id=to_food)
            )

    def _merge_aliases(self, from_model: IngredientFoodModel, to_model: IngredientFoodModel) -> None:
        """
        Moves the aliases of the merged-away food to the target, so the parser still matches them.

        The merge deletes an alias that is equal to a name or an alias of the target.
        """

        known_names = {to_model.name_normalized, to_model.plural_name_normalized}
        known_names.update(alias.name_normalized for alias in to_model.aliases)

        for alias in list(from_model.aliases):
            if alias.name_normalized in known_names:
                continue

            known_names.add(alias.name_normalized)
            to_model.aliases.append(alias)

    def _merge_households_with_ingredient_food(
        self, from_model: IngredientFoodModel, to_model: IngredientFoodModel
    ) -> None:
        """Sets the target on hand in each household that has the merged-away food on hand."""

        for household in from_model.households_with_ingredient_food:
            if household not in to_model.households_with_ingredient_food:
                to_model.households_with_ingredient_food.append(household)

    def merge(self, from_food: UUID4, to_food: UUID4) -> IngredientFoodOut | None:
        from_model = self._get_food(from_food)
        to_model = self._get_food(to_food)

        to_model.ingredients += from_model.ingredients
        self._merge_aliases(from_model, to_model)
        self._merge_households_with_ingredient_food(from_model, to_model)
        self._merge_substitutions(from_model, to_model)
        self._merge_recipe_substitutions(from_food, to_food)

        # Repoint parent/child relationships
        if to_model.parent_id == from_food:
            to_model.parent_id = None
            target_parent_for_children = to_model.id
        elif to_model.parent_id is not None:
            target_parent_for_children = to_model.parent_id
        else:
            target_parent_for_children = to_model.id

        self.session.execute(
            update(IngredientFoodModel)
            .where(IngredientFoodModel.parent_id == from_food, IngredientFoodModel.id != to_food)
            .values(parent_id=target_parent_for_children)
        )

        if to_model.parent_id is None and from_model.parent_id is not None and from_model.parent_id != to_food:
            to_has_children = (
                self.session.execute(
                    select(IngredientFoodModel.id)
                    .where(IngredientFoodModel.parent_id == to_food, IngredientFoodModel.id != from_food)
                    .limit(1)
                ).scalar_one_or_none()
                is not None
            )
            from_had_children = (
                self.session.execute(
                    select(IngredientFoodModel.id)
                    .where(IngredientFoodModel.parent_id == from_food, IngredientFoodModel.id != to_food)
                    .limit(1)
                ).scalar_one_or_none()
                is not None
            )
            if not to_has_children and not from_had_children:
                to_model.parent_id = from_model.parent_id

        # Shopping list items reference the food directly rather than through the ingredients
        # relationship, so they have to be repointed explicitly. Without this the delete below
        # either violates a foreign key constraint or leaves the item pointing at a missing food.
        self.session.execute(
            update(ShoppingListItem).where(ShoppingListItem.food_id == from_food).values(food_id=to_food)
        )

        try:
            self.session.delete(from_model)
            self.session.commit()
        except Exception as e:
            self.session.rollback()
            raise e

        return self.get_one(to_food)

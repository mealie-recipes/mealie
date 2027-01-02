from collections.abc import Iterable
from typing import cast

from pydantic import UUID4
from sqlalchemy import select

from mealie.core.exceptions import UnexpectedNone
from mealie.db.models.recipe.ingredient import RecipeIngredientModel
from mealie.repos.all_repositories import get_repositories
from mealie.repos.repository_factory import AllRepositories
from mealie.routes._base.permissions import not_found
from mealie.schema.household.group_shopping_list import (
    ShoppingListAddRecipeParamsBulk,
    ShoppingListCreate,
    ShoppingListItemBase,
    ShoppingListItemCreate,
    ShoppingListItemOut,
    ShoppingListItemRecipeRefCreate,
    ShoppingListItemRecipeRefOut,
    ShoppingListItemRecipeRefUpdate,
    ShoppingListItemsCollectionOut,
    ShoppingListItemUpdate,
    ShoppingListItemUpdateBulk,
    ShoppingListMultiPurposeLabelCreate,
    ShoppingListOut,
    ShoppingListSave,
)
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodOut,
    IngredientUnitCreate,
    IngredientUnitOut,
    RecipeIngredient,
)
from mealie.schema.response.pagination import OrderDirection, PaginationQuery
from mealie.services.parser_services._base import DataMatcher
from mealie.services.parser_services.parser_utils import UnitConverter, merge_quantity_and_unit


class ShoppingListService:
    DEFAULT_FOOD_FUZZY_MATCH_THRESHOLD = 80

    def __init__(self, repos: AllRepositories):
        self.repos = repos
        self.shopping_lists = repos.group_shopping_lists
        self.list_items = repos.group_shopping_list_item
        self.list_item_refs = repos.group_shopping_list_item_references
        self.list_refs = repos.group_shopping_list_recipe_refs
        self.data_matcher = DataMatcher(self.repos, food_fuzzy_match_threshold=self.DEFAULT_FOOD_FUZZY_MATCH_THRESHOLD)

    def _unit_of(self, item: ShoppingListItemBase) -> IngredientUnitOut | IngredientUnitCreate | None:
        """The item's unit, looked up by id when only the id is set."""
        if item.unit:
            return item.unit
        return self.data_matcher.units_by_id.get(item.unit_id) if item.unit_id else None

    def can_merge(self, item1: ShoppingListItemBase, item2: ShoppingListItemBase) -> bool:
        """Check to see if this item can be merged with another item"""

        if any(
            [
                item1.checked,
                item2.checked,
                item1.food_id != item2.food_id,
            ]
        ):
            return False

        # check if units match or if they're compatable
        if item1.unit_id != item2.unit_id:
            item1_unit = self._unit_of(item1)
            item2_unit = self._unit_of(item2)
            if not (item1_unit and item1_unit.standard_unit):
                return False
            if not (item2_unit and item2_unit.standard_unit):
                return False

            uc = UnitConverter()
            if not uc.can_convert(item1_unit.standard_unit, item2_unit.standard_unit):
                return False

        # if foods match, we can merge, otherwise compare the notes
        return bool(item1.food_id) or item1.note == item2.note

    @staticmethod
    def _convert_recipe_quantities(
        item: ShoppingListItemCreate | ShoppingListItemUpdateBulk | ShoppingListItemOut,
        from_unit: IngredientUnitOut | IngredientUnitCreate,
        to_unit: IngredientUnitOut | IngredientUnitCreate,
    ) -> None:
        """Express the item's recipe quantities in `to_unit`, so they use the same unit as the merged item"""
        if from_unit is to_unit:
            return

        # both units have standard data, since the item quantities are already merged
        factor, _ = UnitConverter().convert(
            cast(float, from_unit.standard_quantity),
            cast(str, from_unit.standard_unit),
            cast(str, to_unit.standard_unit),
        )
        for ref in item.recipe_references:
            ref.recipe_quantity *= factor / cast(float, to_unit.standard_quantity)

    def merge_items(
        self,
        from_item: ShoppingListItemCreate | ShoppingListItemUpdateBulk,
        to_item: ShoppingListItemCreate | ShoppingListItemUpdateBulk | ShoppingListItemOut,
    ) -> ShoppingListItemUpdate:
        """
        Takes an item and merges it into an already-existing item, then returns a copy

        Attributes of the `to_item` take priority over the `from_item`, except extras with overlapping keys
        """

        to_item_unit = self._unit_of(to_item)
        from_item_unit = self._unit_of(from_item)
        if to_item_unit and to_item_unit.standard_unit and from_item_unit and from_item_unit.standard_unit:
            merged_qty, merged_unit = merge_quantity_and_unit(
                from_item.quantity or 0, from_item_unit, to_item.quantity or 0, to_item_unit
            )
            self._convert_recipe_quantities(from_item, from_item_unit, merged_unit)
            self._convert_recipe_quantities(to_item, to_item_unit, merged_unit)
            to_item.quantity = merged_qty
            to_item.unit_id = merged_unit.id
            to_item.unit = merged_unit

        else:
            # No conversion needed, just sum the quantities
            to_item.quantity += from_item.quantity

        if to_item.note != from_item.note:
            to_item.note = " | ".join([note for note in [to_item.note, from_item.note] if note])

        if from_item.note and to_item.note != from_item.note:
            notes: set[str] = set(to_item.note.split(" | ")) if to_item.note else set()
            notes.add(from_item.note)
            to_item.note = " | ".join([note for note in notes if note])

        if to_item.extras and from_item.extras:
            to_item.extras.update(from_item.extras)

        updated_refs = {ref.recipe_id: ref for ref in from_item.recipe_references}
        for to_ref in to_item.recipe_references:
            if to_ref.recipe_id not in updated_refs:
                updated_refs[to_ref.recipe_id] = to_ref
                continue

            # merge recipe scales
            base_ref = updated_refs[to_ref.recipe_id]

            # if the scale is missing we assume it's 1 for backwards compatibility
            # if the scale is 0 we leave it alone
            if base_ref.recipe_scale is None:
                base_ref.recipe_scale = 1

            if to_ref.recipe_scale is None:
                to_ref.recipe_scale = 1

            base_ref.recipe_scale += to_ref.recipe_scale

        return to_item.cast(ShoppingListItemUpdate, recipe_references=list(updated_refs.values()))

    def remove_unused_recipe_references(self, shopping_list_id: UUID4) -> None:
        shopping_list = cast(ShoppingListOut, self.shopping_lists.get_one(shopping_list_id))

        recipe_ids_to_keep: set[UUID4] = set()
        for item in shopping_list.list_items:
            # checked items keep their recipe references so they can be restored if the item is unchecked,
            # but they shouldn't keep the list-level references alive
            if item.checked:
                continue

            recipe_ids_to_keep.update([ref.recipe_id for ref in item.recipe_references])

        list_refs_to_delete: set[UUID4] = set()
        for list_ref in shopping_list.recipe_references:
            if list_ref.recipe_id not in recipe_ids_to_keep:
                list_refs_to_delete.add(list_ref.id)

        if list_refs_to_delete:
            self.list_refs.delete_many(list_refs_to_delete)

    def get_nested_recipe_ids(self, recipe_ids: set[UUID4], parent_recipe_ids: set[UUID4]) -> set[UUID4]:
        """Get the recipes from `recipe_ids` which are used as an ingredient of any recipe in `parent_recipe_ids`"""
        if not (recipe_ids and parent_recipe_ids):
            return set()

        stmt = select(RecipeIngredientModel.referenced_recipe_id).where(
            RecipeIngredientModel.referenced_recipe_id.in_(recipe_ids),
            RecipeIngredientModel.recipe_id.in_(parent_recipe_ids),
        )
        return set(self.repos.session.execute(stmt).scalars().all())

    def get_nested_recipe_scales(self, recipe_id: UUID4, skip_recipe_ids: Iterable[UUID4] = ()) -> dict[UUID4, float]:
        """
        Get the scale of each recipe that one unit of this recipe adds to a list as an ingredient, at any depth

        This follows the same links as `get_shopping_list_items_from_recipe`, except the links to `skip_recipe_ids`
        """

        # Recipes are household-scoped, but any recipe in the group is a valid source.
        group_recipes_repo = get_repositories(
            self.repos.session, group_id=self.repos.group_id, household_id=None
        ).recipes
        recipe = group_recipes_repo.get_one(recipe_id, "id")
        scales: dict[UUID4, float] = {}

        def add_scales(ingredients: list[RecipeIngredient], scale: float) -> None:
            for ingredient in ingredients:
                sub_recipe = ingredient.referenced_recipe
                if sub_recipe is None or sub_recipe.id is None or sub_recipe.id in skip_recipe_ids:
                    continue

                sub_scale = (ingredient.quantity or 1) * scale
                scales[sub_recipe.id] = scales.get(sub_recipe.id, 0) + sub_scale
                add_scales(sub_recipe.recipe_ingredient, sub_scale)

        if recipe is not None:
            add_scales(recipe.recipe_ingredient, 1)

        return scales

    def restore_recipe_references(self, shopping_list_id: UUID4, recipe_ids: set[UUID4]) -> None:
        """
        Create or increase the list-level references for these recipes, based on the unchecked items

        Recipes that were only added as an ingredient of another recipe on the list are skipped,
        since those don't get their own list-level reference
        """

        shopping_list = cast(ShoppingListOut, self.shopping_lists.get_one(shopping_list_id))

        recipe_scales: dict[UUID4, float] = {}
        all_item_recipe_ids: set[UUID4] = set()
        for item in shopping_list.list_items:
            for ref in item.recipe_references:
                all_item_recipe_ids.add(ref.recipe_id)
                if item.checked or ref.recipe_id not in recipe_ids:
                    continue

                # if the scale is missing we assume it's 1 for backwards compatibility
                recipe_scale = 1 if ref.recipe_scale is None else ref.recipe_scale
                if recipe_scale > 0:
                    recipe_scales[ref.recipe_id] = max(recipe_scales.get(ref.recipe_id, 0), recipe_scale)

        list_refs_by_recipe_id = {list_ref.recipe_id: list_ref for list_ref in shopping_list.recipe_references}
        nested_recipe_ids = self.get_nested_recipe_ids(
            set(recipe_scales) - set(list_refs_by_recipe_id),
            all_item_recipe_ids | set(list_refs_by_recipe_id),
        )

        new_list_refs: list[dict] = []
        for recipe_id, recipe_scale in recipe_scales.items():
            list_ref = list_refs_by_recipe_id.get(recipe_id)
            if list_ref is None:
                if recipe_id not in nested_recipe_ids:
                    new_list_refs.append(
                        {"shopping_list_id": shopping_list_id, "recipe_id": recipe_id, "recipe_quantity": recipe_scale}
                    )

            elif list_ref.recipe_quantity < recipe_scale:
                list_ref.recipe_quantity = recipe_scale
                self.list_refs.update(list_ref.id, list_ref)

        if new_list_refs:
            self.list_refs.create_many(new_list_refs)

    def keep_omitted_recipe_references(self, update_items: list[ShoppingListItemUpdateBulk]) -> None:
        """Copy the saved recipe references to each update which does not include the `recipe_references` field"""
        items_without_refs = [item for item in update_items if "recipe_references" not in item.model_fields_set]
        if not items_without_refs:
            return

        item_ids = ", ".join(f'"{item.id}"' for item in items_without_refs)
        query = PaginationQuery(per_page=-1, query_filter=f"id IN [{item_ids}]")
        saved_refs = {item.id: item.recipe_references for item in self.list_items.page_all(query).items}

        for item in items_without_refs:
            item.recipe_references = [ref.cast(ShoppingListItemRecipeRefUpdate) for ref in saved_refs.get(item.id, [])]

    def get_recipe_ids_to_restore(self, update_items: list[ShoppingListItemUpdateBulk]) -> dict[UUID4, set[UUID4]]:
        """Get the recipes referenced by items which are being unchecked, grouped by shopping list"""
        unchecked_items = [item for item in update_items if not item.checked and item.recipe_references]
        if not unchecked_items:
            return {}

        item_ids = ", ".join(f'"{item.id}"' for item in unchecked_items)
        query = PaginationQuery(per_page=-1, query_filter=f"id IN [{item_ids}] AND checked=true")
        checked_item_ids = {item.id for item in self.list_items.page_all(query).items}

        recipe_ids_by_list: dict[UUID4, set[UUID4]] = {}
        for item in unchecked_items:
            if item.id not in checked_item_ids:
                continue

            recipe_ids_by_list.setdefault(item.shopping_list_id, set()).update(
                ref.recipe_id for ref in item.recipe_references
            )

        return recipe_ids_by_list

    def find_matching_label(self, item: ShoppingListItemBase) -> UUID4 | None:
        if item.label_id:
            return item.label_id
        if item.food:
            return item.food.label_id

        food_search = self.data_matcher.find_food_match(item.display)
        return food_search.label_id if food_search else None

    def _require_lists_in_scope(self, list_ids: Iterable[UUID4]) -> None:
        """Raise 404 unless every list is visible to the caller's household."""

        for list_id in set(list_ids):
            if self.shopping_lists.get_one(list_id) is None:
                raise not_found()

    def bulk_create_items(
        self, create_items: list[ShoppingListItemCreate], auto_find_labels=True
    ) -> ShoppingListItemsCollectionOut:
        """
        Create a list of items, merging into existing ones where possible.
        Optionally try to find a label for each item if one isn't provided using the item's food data or display name.
        """

        self._require_lists_in_scope(item.shopping_list_id for item in create_items)

        # consolidate items to be created
        consolidated_create_items: list[ShoppingListItemCreate] = []
        for create_item in create_items:
            merged = False
            for i, filtered_item in enumerate(consolidated_create_items):
                if not self.can_merge(create_item, filtered_item):
                    continue

                consolidated_create_items[i] = self.merge_items(create_item, filtered_item).cast(ShoppingListItemCreate)
                merged = True
                break

            if not merged:
                consolidated_create_items.append(create_item)

        create_items = consolidated_create_items
        filtered_create_items: list[ShoppingListItemCreate] = []

        # check to see if we can merge into any existing items
        update_items: list[ShoppingListItemUpdateBulk] = []
        existing_items_map: dict[UUID4, list[ShoppingListItemOut]] = {}
        for create_item in create_items:
            if create_item.shopping_list_id not in existing_items_map:
                query = PaginationQuery(
                    per_page=-1, query_filter=f"shopping_list_id={create_item.shopping_list_id} AND checked=false"
                )
                items_data = self.list_items.page_all(query)
                existing_items_map[create_item.shopping_list_id] = items_data.items

            merged = False
            for existing_item in existing_items_map[create_item.shopping_list_id]:
                if not self.can_merge(existing_item, create_item):
                    continue

                updated_existing_item = self.merge_items(create_item, existing_item).cast(
                    ShoppingListItemUpdateBulk, id=existing_item.id
                )
                update_items.append(updated_existing_item.cast(ShoppingListItemUpdateBulk, id=existing_item.id))
                merged = True
                break

            if merged or create_item.quantity < 0:
                continue

            # create the item
            if auto_find_labels:
                create_item.label_id = self.find_matching_label(create_item)

            filtered_create_items.append(create_item)

        created_items = self.list_items.create_many(filtered_create_items) if filtered_create_items else []
        updated_items = self.list_items.update_many(update_items) if update_items else []

        for list_id in {item.shopping_list_id for item in created_items + updated_items}:
            self.remove_unused_recipe_references(list_id)

        return ShoppingListItemsCollectionOut(
            created_items=created_items, updated_items=updated_items, deleted_items=[]
        )

    def bulk_update_items(self, update_items: list[ShoppingListItemUpdateBulk]) -> ShoppingListItemsCollectionOut:
        # Items are household-scoped, but the target list in the body is not, so it is checked separately.
        self._require_lists_in_scope(item.shopping_list_id for item in update_items)

        self.keep_omitted_recipe_references(update_items)
        recipe_ids_to_restore = self.get_recipe_ids_to_restore(update_items)

        # consolidate items to be created
        consolidated_update_items: list[ShoppingListItemUpdateBulk] = []
        delete_items: set[UUID4] = set()
        seen_update_ids: set[UUID4] = set()
        for update_item in update_items:
            # if the same item appears multiple times in one request, ignore all but the first instance
            if update_item.id in seen_update_ids:
                continue

            seen_update_ids.add(update_item.id)

            merged = False
            for i, filtered_item in enumerate(consolidated_update_items):
                if not self.can_merge(update_item, filtered_item):
                    continue

                consolidated_update_items[i] = self.merge_items(update_item, filtered_item).cast(
                    ShoppingListItemUpdateBulk, id=filtered_item.id
                )
                delete_items.add(update_item.id)
                merged = True
                break

            if not merged:
                consolidated_update_items.append(update_item)

        update_items = consolidated_update_items

        # check to see if we can merge into any existing items
        filtered_update_items: list[ShoppingListItemUpdateBulk] = []
        existing_items_map: dict[UUID4, list[ShoppingListItemOut]] = {}
        for update_item in update_items:
            if update_item.shopping_list_id not in existing_items_map:
                query = PaginationQuery(
                    per_page=-1, query_filter=f"shopping_list_id={update_item.shopping_list_id} AND checked=false"
                )
                items_data = self.list_items.page_all(query)
                existing_items_map[update_item.shopping_list_id] = items_data.items

            merged = False
            for existing_item in existing_items_map[update_item.shopping_list_id]:
                if existing_item.id in delete_items or existing_item.id == update_item.id:
                    continue

                if not self.can_merge(update_item, existing_item):
                    continue

                updated_existing_item = self.merge_items(update_item, existing_item).cast(
                    ShoppingListItemUpdateBulk, id=existing_item.id
                )
                filtered_update_items.append(updated_existing_item)
                delete_items.add(update_item.id)
                merged = True
                break

            if merged:
                continue

            # update or delete the item
            if update_item.quantity < 0:
                delete_items.add(update_item.id)
                continue

            filtered_update_items.append(update_item)

        updated_items = cast(
            list[ShoppingListItemOut],
            self.list_items.update_many(filtered_update_items) if filtered_update_items else [],  # type: ignore
        )

        deleted_items = cast(
            list[ShoppingListItemOut],
            self.list_items.delete_many(delete_items) if delete_items else [],  # type: ignore
        )

        for list_id in {item.shopping_list_id for item in updated_items + deleted_items}:
            self.remove_unused_recipe_references(list_id)

        for list_id, recipe_ids in recipe_ids_to_restore.items():
            self.restore_recipe_references(list_id, recipe_ids)

        return ShoppingListItemsCollectionOut(
            created_items=[], updated_items=updated_items, deleted_items=deleted_items
        )

    def bulk_delete_items(self, delete_items: list[UUID4]) -> ShoppingListItemsCollectionOut:
        deleted_items = cast(
            list[ShoppingListItemOut],
            self.list_items.delete_many(set(delete_items)) if delete_items else [],  # type: ignore
        )

        for list_id in {item.shopping_list_id for item in deleted_items}:
            self.remove_unused_recipe_references(list_id)

        return ShoppingListItemsCollectionOut(created_items=[], updated_items=[], deleted_items=deleted_items)

    def get_shopping_list_items_from_recipe(
        self,
        list_id: UUID4,
        recipe_id: UUID4,
        scale: float = 1,
        recipe_ingredients: list[RecipeIngredient] | None = None,
        skip_on_hand: bool | None = None,
    ) -> list[ShoppingListItemCreate]:
        """Generates a list of new list items based on a recipe"""

        if skip_on_hand is None:
            skip_on_hand = recipe_ingredients is None

        if recipe_ingredients is None:
            group_recipes_repo = get_repositories(
                self.repos.session, group_id=self.repos.group_id, household_id=None
            ).recipes
            recipe = group_recipes_repo.get_one(recipe_id, "id")
            if not recipe:
                raise UnexpectedNone("Recipe not found")

            recipe_ingredients = recipe.recipe_ingredient

        list_items: list[ShoppingListItemCreate] = []
        for ingredient in recipe_ingredients:
            sub_recipe = ingredient.referenced_recipe
            if sub_recipe is not None and sub_recipe.id is not None:
                # Recursively process sub-recipe ingredients
                sub_scale = (ingredient.quantity or 1) * scale
                sub_items = self.get_shopping_list_items_from_recipe(
                    list_id,
                    sub_recipe.id,
                    sub_scale,
                    sub_recipe.recipe_ingredient,
                    skip_on_hand,
                )
                list_items.extend(sub_items)
                continue

            if isinstance(ingredient.food, IngredientFoodOut):
                if skip_on_hand and self._is_on_hand(list_id, ingredient.food):
                    continue
                food_id = ingredient.food.id
                label_id = ingredient.food.label_id
            else:
                food_id = None
                label_id = None

            if isinstance(ingredient.unit, IngredientUnitOut):
                unit_id = ingredient.unit.id

            else:
                unit_id = None

            new_item = ShoppingListItemCreate(
                shopping_list_id=list_id,
                note=ingredient.note,
                quantity=ingredient.quantity * scale if ingredient.quantity else 0,
                food_id=food_id,
                label_id=label_id,
                unit_id=unit_id,
                recipe_references=[
                    ShoppingListItemRecipeRefCreate(
                        recipe_id=recipe_id,
                        recipe_quantity=ingredient.quantity,
                        recipe_scale=scale,
                        recipe_note=ingredient.note or None,
                    )
                ],
            )

            # some recipes have the same ingredient multiple times, so we check to see if we can combine them
            merged = False
            for existing_item in list_items:
                if not self.can_merge(existing_item, new_item):
                    continue

                # since this is the same recipe, we combine the quanities, rather than the scales
                # all items will have exactly one recipe reference
                if ingredient.quantity:
                    existing_unit = self._unit_of(existing_item)
                    new_unit = self._unit_of(new_item)
                    if (
                        existing_unit
                        and existing_unit.standard_unit
                        and new_unit
                        and new_unit.standard_unit
                        and existing_unit.id != new_unit.id
                    ):
                        merged_qty, merged_unit = merge_quantity_and_unit(
                            existing_item.quantity or 0, existing_unit, new_item.quantity or 0, new_unit
                        )
                        self._convert_recipe_quantities(existing_item, existing_unit, merged_unit)
                        self._convert_recipe_quantities(new_item, new_unit, merged_unit)
                        existing_item.quantity = merged_qty
                        existing_item.unit_id = merged_unit.id
                        existing_item.unit = merged_unit
                        existing_item.recipe_references[0].recipe_quantity += new_item.recipe_references[
                            0
                        ].recipe_quantity
                    else:
                        existing_item.quantity += ingredient.quantity * scale
                        existing_item.recipe_references[0].recipe_quantity += ingredient.quantity  # type: ignore

                # merge notes
                if new_item.note and existing_item.note != new_item.note:
                    notes: set[str] = set(existing_item.note.split(" | ")) if existing_item.note else set()
                    notes.add(new_item.note)
                    existing_item.note = " | ".join([note for note in notes if note])

                merged = True
                break

            if not merged:
                list_items.append(new_item)

        return list_items

    def _is_on_hand(self, list_id: UUID4, food: IngredientFoodOut) -> bool:
        shopping_list = self.shopping_lists.get_one(list_id)
        if shopping_list is None:
            return False
        household = self.repos.households.get_by_slug_or_id(shopping_list.household_id)
        if household is None:
            return False
        return household.slug in food.households_with_ingredient_food

    def add_recipe_ingredients_to_list(
        self,
        list_id: UUID4,
        recipe_items: list[ShoppingListAddRecipeParamsBulk],
    ) -> tuple[ShoppingListOut, ShoppingListItemsCollectionOut]:
        """
        Adds recipe ingredients to a list

        Returns a tuple of:
        - Updated Shopping List
        - Impacted Shopping List Items
        """

        self._require_lists_in_scope([list_id])

        # Recipes are household-scoped, but any recipe in the group is a valid source.
        group_recipes_repo = get_repositories(
            self.repos.session, group_id=self.repos.group_id, household_id=None
        ).recipes
        for recipe_id in {recipe.recipe_id for recipe in recipe_items}:
            if group_recipes_repo.get_one(recipe_id, "id") is None:
                raise not_found()

        items_to_create = [
            item
            for recipe in recipe_items
            for item in self.get_shopping_list_items_from_recipe(
                list_id, recipe.recipe_id, recipe.recipe_increment_quantity, recipe.recipe_ingredients
            )
        ]
        item_changes = self.bulk_create_items(items_to_create)
        updated_list = cast(ShoppingListOut, self.shopping_lists.get_one(list_id))

        # update list-level recipe references
        list_data = updated_list.model_dump()
        list_refs: list[dict] = list_data["recipe_references"]
        for recipe in recipe_items:
            existing_ref = next((ref for ref in list_refs if ref["recipe_id"] == recipe.recipe_id), None)
            if existing_ref:
                existing_ref["recipe_quantity"] += recipe.recipe_increment_quantity
            else:
                list_refs.append({"recipe_id": recipe.recipe_id, "recipe_quantity": recipe.recipe_increment_quantity})

        updated_list = self.shopping_lists.update(updated_list.id, list_data)
        return updated_list, item_changes

    def remove_recipe_ingredients_from_list(
        self, list_id: UUID4, recipe_id: UUID4, recipe_decrement: float = 1
    ) -> tuple[ShoppingListOut, ShoppingListItemsCollectionOut]:
        """
        Removes a recipe's ingredients from a list, including the ingredients of its nested recipes

        A nested recipe can also be on the list in its own right, or because another recipe uses it.
        That part stays on the list.

        Returns a tuple of:
        - Updated Shopping List
        - Impacted Shopping List Items
        """

        shopping_list = self.shopping_lists.get_one(list_id)
        if shopping_list is None:
            raise UnexpectedNone("Shopping list not found, cannot remove recipe ingredients")

        list_quantities = {ref.recipe_id: ref.recipe_quantity or 0 for ref in shopping_list.recipe_references}

        # never remove more of the nested recipes than this recipe can have added
        nested_decrement = min(recipe_decrement, list_quantities.get(recipe_id, 0))
        nested_decrements = {
            nested_id: scale * nested_decrement for nested_id, scale in self.get_nested_recipe_scales(recipe_id).items()
        }

        # The part of each nested recipe that must stay on the list. A nested recipe without its own
        # list-level reference came with the recipes that use it, so it counts towards those.
        kept_scales = dict(list_quantities)
        if nested_decrements:
            for other_id, quantity in list_quantities.items():
                if other_id == recipe_id:
                    continue
                for nested_id, scale in self.get_nested_recipe_scales(other_id, list_quantities).items():
                    kept_scales[nested_id] = kept_scales.get(nested_id, 0) + scale * quantity

        update_items: list[ShoppingListItemUpdateBulk] = []
        delete_items: list[UUID4] = []
        for item in shopping_list.list_items:
            # checked items are left as they are, even if they still reference the recipe
            if item.checked:
                continue
            if item.food is not None and self._is_on_hand(list_id, item.food):
                continue
            found = False

            refs = cast(list[ShoppingListItemRecipeRefOut], item.recipe_references)
            # an item can reference both the recipe and its nested recipes, so check every reference
            for ref in list(refs):
                if ref.recipe_id != recipe_id and ref.recipe_id not in nested_decrements:
                    continue

                # if the scale is missing we assume it's 1 for backwards compatibility
                # if the scale is 0 we leave it alone
                if ref.recipe_scale is None:
                    ref.recipe_scale = 1

                if ref.recipe_id == recipe_id:
                    decrement = recipe_decrement
                else:
                    removable = ref.recipe_scale - kept_scales.get(ref.recipe_id, 0)
                    decrement = min(nested_decrements[ref.recipe_id], removable)
                    if decrement <= 0:
                        continue

                # Set Quantity
                if ref.recipe_scale > decrement:
                    # remove only part of the reference
                    item.quantity -= decrement * ref.recipe_quantity

                else:
                    # remove everything that's left on the reference
                    item.quantity -= ref.recipe_scale * ref.recipe_quantity

                # Set Reference Scale
                ref.recipe_scale -= decrement
                # fractional scales can leave a tiny float remainder
                if ref.recipe_scale < 1e-9:
                    item.recipe_references.remove(ref)

                found = True

            if found:
                # unit conversion can leave a tiny float remainder
                if abs(item.quantity) < 1e-9:
                    item.quantity = 0

                # only remove a 0 quantity item if we removed its last recipe reference
                if item.quantity < 0 or (item.quantity == 0 and not item.recipe_references):
                    delete_items.append(item.id)

                else:
                    update_items.append(item.cast(ShoppingListItemUpdateBulk))

        response_update = self.bulk_update_items(update_items)

        deleted_item_ids = [item.id for item in response_update.deleted_items]
        response_delete = self.bulk_delete_items([id for id in delete_items if id not in deleted_item_ids])

        items = ShoppingListItemsCollectionOut(
            created_items=response_update.created_items + response_delete.created_items,
            updated_items=response_update.updated_items + response_delete.updated_items,
            deleted_items=response_update.deleted_items + response_delete.deleted_items,
        )

        # Decrement the list recipe reference count
        updated_list = self.shopping_lists.get_one(shopping_list.id)
        for recipe_ref in updated_list.recipe_references:  # type: ignore
            if recipe_ref.recipe_id != recipe_id or recipe_ref.recipe_quantity is None:
                continue

            recipe_ref.recipe_quantity -= recipe_decrement

            if recipe_ref.recipe_quantity <= 0.0:
                self.list_refs.delete(recipe_ref.id)

            else:
                self.list_refs.update(recipe_ref.id, recipe_ref)

            break

        return self.shopping_lists.get_one(shopping_list.id), items  # type: ignore

    def create_one_list(self, data: ShoppingListCreate, owner_id: UUID4):
        create_data = data.cast(ShoppingListSave, group_id=self.repos.group_id, user_id=owner_id)
        new_list = self.shopping_lists.create(create_data)  # type: ignore

        labels = self.repos.group_multi_purpose_labels.page_all(
            PaginationQuery(page=1, per_page=-1, order_by="name", order_direction=OrderDirection.asc)
        )
        label_settings = [
            ShoppingListMultiPurposeLabelCreate(shopping_list_id=new_list.id, label_id=label.id, position=i)
            for i, label in enumerate(labels.items)
        ]

        self.repos.shopping_list_multi_purpose_labels.create_many(label_settings)
        return self.shopping_lists.get_one(new_list.id)

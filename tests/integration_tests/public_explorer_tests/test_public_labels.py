import pytest
from fastapi.testclient import TestClient

from mealie.schema.labels.multi_purpose_label import MultiPurposeLabelSave
from tests.utils import api_routes
from tests.utils.factories import random_int, random_string
from tests.utils.fixture_schemas import TestUser


def set_group_privacy(user: TestUser, is_private_group: bool, is_private_household: bool) -> None:
    database = user.repos

    group = database.groups.get_one(user.group_id)
    assert group and group.preferences
    group.preferences.private_group = is_private_group
    database.group_preferences.update(group.id, group.preferences)

    household = database.households.get_one(user.household_id)
    assert household and household.preferences
    household.preferences.private_household = is_private_household
    household.preferences.recipe_public = not is_private_household
    database.household_preferences.update(household.id, household.preferences)


@pytest.mark.parametrize("is_private_group", [True, False])
@pytest.mark.parametrize("is_private_household", [True, False])
def test_get_all_labels(
    api_client: TestClient,
    unique_user: TestUser,
    is_private_group: bool,
    is_private_household: bool,
):
    set_group_privacy(unique_user, is_private_group, is_private_household)
    labels = unique_user.repos.group_multi_purpose_labels.create_many(
        [MultiPurposeLabelSave(name=random_string(), group_id=unique_user.group_id) for _ in range(random_int(15, 20))]
    )

    response = api_client.get(api_routes.explore_groups_group_slug_labels(unique_user.group_id))

    # whether or not the household is private shouldn't affect label visibility
    if is_private_group:
        assert response.status_code == 404
        return

    assert response.status_code == 200
    fetched_ids: set[str] = {label["id"] for label in response.json()["items"]}
    for label in labels:
        assert str(label.id) in fetched_ids


@pytest.mark.parametrize("is_private_group", [True, False])
@pytest.mark.parametrize("is_private_household", [True, False])
def test_get_one_label(
    api_client: TestClient,
    unique_user: TestUser,
    is_private_group: bool,
    is_private_household: bool,
):
    set_group_privacy(unique_user, is_private_group, is_private_household)
    label = unique_user.repos.group_multi_purpose_labels.create(
        MultiPurposeLabelSave(name=random_string(), group_id=unique_user.group_id)
    )

    response = api_client.get(api_routes.explore_groups_group_slug_labels_item_id(unique_user.group_id, label.id))

    if is_private_group:
        assert response.status_code == 404
        return

    assert response.status_code == 200
    assert response.json()["id"] == str(label.id)


def test_labels_are_scoped_to_group(api_client: TestClient, unique_user: TestUser, g2_user: TestUser):
    set_group_privacy(unique_user, is_private_group=False, is_private_household=False)
    other_label = g2_user.repos.group_multi_purpose_labels.create(
        MultiPurposeLabelSave(name=random_string(), group_id=g2_user.group_id)
    )

    response = api_client.get(api_routes.explore_groups_group_slug_labels(unique_user.group_id))
    assert response.status_code == 200
    assert str(other_label.id) not in {label["id"] for label in response.json()["items"]}

    response = api_client.get(api_routes.explore_groups_group_slug_labels_item_id(unique_user.group_id, other_label.id))
    assert response.status_code == 404

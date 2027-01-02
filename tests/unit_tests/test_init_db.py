from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from mealie.db import init_db


def run_init_db(monkeypatch: pytest.MonkeyPatch, *, oidc_provides_admin: bool, group_exists: bool):
    settings = SimpleNamespace(
        DEFAULT_GROUP="Home",
        DEFAULT_HOUSEHOLD="Family",
        OIDC_PROVIDES_ADMIN=oidc_provides_admin,
    )
    monkeypatch.setattr(init_db, "get_app_settings", lambda: settings)

    repos = MagicMock()
    existing_group = SimpleNamespace(id="group-id")
    repos.groups.get_by_name.return_value = existing_group if group_exists else None
    repos.households.get_by_name.return_value = SimpleNamespace(id="household-id")
    monkeypatch.setattr(init_db, "get_repositories", MagicMock(return_value=repos))

    default_group_init = MagicMock(return_value=existing_group)
    default_user_init = MagicMock()
    monkeypatch.setattr(init_db, "default_group_init", default_group_init)
    monkeypatch.setattr(init_db, "default_household_init", MagicMock())
    monkeypatch.setattr(init_db, "default_user_init", default_user_init)

    init_db.init_db(MagicMock())
    return default_group_init, default_user_init


@pytest.mark.parametrize(
    ("oidc_provides_admin", "group_exists"),
    [(True, False), (True, True), (False, False), (False, True)],
)
def test_init_db_default_user_and_group(monkeypatch: pytest.MonkeyPatch, oidc_provides_admin: bool, group_exists: bool):
    default_group_init, default_user_init = run_init_db(
        monkeypatch, oidc_provides_admin=oidc_provides_admin, group_exists=group_exists
    )

    # The default admin with its known password must not be created when an
    # OIDC admin group provides the first admin.
    assert default_user_init.called is not oidc_provides_admin
    # A restart before the first OIDC login reaches init_db again with no
    # users in the database. It must reuse the group from the first start.
    assert default_group_init.called is not group_exists

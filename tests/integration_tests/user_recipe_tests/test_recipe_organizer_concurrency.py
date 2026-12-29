from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Connection

from mealie.db.db_setup import engine
from mealie.db.models.recipe.ingredient import RecipeIngredientModel
from mealie.db.models.recipe.instruction import RecipeInstruction, RecipeNoteRefLink
from mealie.db.models.recipe.note import Note
from tests.utils import api_routes


def _persisted_children(recipe_id: str) -> tuple[tuple, ...]:
    ingredient = RecipeIngredientModel.__table__.c
    step = RecipeInstruction.__table__.c
    note = Note.__table__.c
    link = RecipeNoteRefLink.__table__.c
    recipe = UUID(recipe_id)
    statements = (
        sa.select(ingredient.position, ingredient.note, ingredient.reference_id)
        .where(ingredient.recipe_id == recipe)
        .order_by(ingredient.position, ingredient.id),
        sa.select(step.position, step.text).where(step.recipe_id == recipe).order_by(step.position, step.id),
        sa.select(note.reference_id, note.title, note.text)
        .where(note.recipe_id == recipe)
        .order_by(note.reference_id, note.id),
        sa.select(step.position, link.reference_id)
        .join_from(RecipeInstruction.__table__, RecipeNoteRefLink.__table__, step.id == link.instruction_id)
        .where(step.recipe_id == recipe)
        .order_by(step.position, link.reference_id),
    )
    with engine.connect() as conn:
        return tuple(tuple(conn.execute(stmt)) for stmt in statements)


def _seed_recipe(client: TestClient, headers: dict) -> tuple[str, dict]:
    slug = f"organizer-concurrency-{uuid4().hex}"
    url = api_routes.recipes_slug(slug)
    assert client.post(api_routes.recipes, json={"name": slug}, headers=headers).status_code == 201
    recipe = client.get(url, headers=headers).json()
    refs = [str(uuid4()) for _ in range(3)]
    recipe.update(
        recipeIngredient=[{"note": f"Ingredient {i}", "referenceId": str(uuid4())} for i in range(10)],
        recipeInstructions=[
            {"text": f"Step {i}", "noteReferences": [{"referenceId": refs[i]}] if i < 3 else []} for i in range(8)
        ],
        notes=[
            {"referenceId": ref, "title": "" if i == 1 else f"Note {i}", "text": "" if i == 1 else f"Text {i}"}
            for i, ref in enumerate(refs)
        ],
    )
    response = client.put(url, json=recipe, headers=headers)
    assert response.status_code == 200, response.text
    return url, response.json()


@pytest.mark.parametrize(("field", "table"), [("tags", "tags"), ("recipeCategory", "categories"), ("tools", "tools")])
@pytest.mark.parametrize("same_recipe", [True, False], ids=["same-recipe", "different-recipes"])
def test_concurrent_recipe_updates_create_same_organizer(
    api_client: TestClient, user_tuple: list, field: str, table: str, same_recipe: bool
) -> None:
    postgres = engine.dialect.name == "postgresql"
    if not postgres and not same_recipe:
        pytest.skip("SQLite serializes writers before the organizer insert")

    owner, collaborator = user_tuple
    put_url, recipe = _seed_recipe(api_client, owner.token)
    patch_url, other = (put_url, recipe) if same_recipe else _seed_recipe(api_client, collaborator.token)
    recipe_ids = {recipe["id"], other["id"]}
    original = {recipe_id: _persisted_children(recipe_id) for recipe_id in recipe_ids}
    for rows in original.values():
        assert tuple(map(len, rows)) == (10, 8, 3, 3)
        assert Counter((title, text) for _, title, text in rows[2])[("", "")] == 1
        assert {ref for _, ref in rows[3]} == {ref for ref, _, _ in rows[2]}

    name = f"concurrent-{uuid4().hex}"
    organizer = [{"name": name}]
    put_inserted = Event()
    allow_put_to_continue = Event()
    put_connection: Connection | None = None
    put_has_recipe_lock = False
    sqlstates: list[str] = []
    trace: list[tuple[str, bool]] = []

    def is_insert(sql: str, params: object) -> bool:
        return sql.lstrip().upper().startswith(f"INSERT INTO {table.upper()} ") and name in str(params)

    def is_recipe_lock(sql: str) -> bool:
        sql = sql.upper()
        return ("SELECT RECIPES.ID" in sql and "FOR " in sql) or sql.startswith("UPDATE RECIPES SET UPDATE_AT=")

    def before_execute(conn, _cursor, sql, params, _context, _many) -> None:
        nonlocal put_connection
        insert = is_insert(sql, params)
        lock = is_recipe_lock(sql)
        if put_connection is None and (lock or insert):
            put_connection = conn
        if lock or insert or sql.upper().startswith("ROLLBACK TO SAVEPOINT"):
            trace.append((sql, conn is put_connection))
        if put_inserted.is_set() and conn is not put_connection:
            if insert or (lock and put_has_recipe_lock and (same_recipe or not postgres)):
                allow_put_to_continue.set()

    def after_execute(_conn, _cursor, sql, params, _context, _many) -> None:
        nonlocal put_has_recipe_lock
        if not put_inserted.is_set():
            if is_recipe_lock(sql):
                put_has_recipe_lock = True
            if is_insert(sql, params):
                put_inserted.set()
                assert allow_put_to_continue.wait(timeout=10), trace

    def record_sqlstate(context) -> None:
        if state := getattr(context.original_exception, "pgcode", None):
            sqlstates.append(state)

    def limit_statement_time(conn: Connection) -> None:
        conn.exec_driver_sql("SET LOCAL statement_timeout = 12000")

    hooks = {
        "before_cursor_execute": before_execute,
        "after_cursor_execute": after_execute,
        "handle_error": record_sqlstate,
    }
    if postgres:
        hooks["begin"] = limit_statement_time

    def send(method: str, url: str, payload: dict, headers: dict) -> int:
        client = TestClient(api_client.app, raise_server_exceptions=False)
        try:
            return client.request(method, url, json=payload, headers=headers).status_code
        finally:
            client.close()

    for event, hook in hooks.items():
        sa.event.listen(engine, event, hook)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                put = pool.submit(send, "PUT", put_url, {**recipe, field: organizer}, owner.token)
                assert put_inserted.wait(timeout=10), trace
                patch = pool.submit(send, "PATCH", patch_url, {field: organizer}, collaborator.token)
                statuses = (put.result(timeout=25), patch.result(timeout=25))
            finally:
                allow_put_to_continue.set()
    finally:
        for event, hook in hooks.items():
            sa.event.remove(engine, event, hook)

    assert "40P01" not in sqlstates, (statuses, sqlstates, trace)
    assert statuses == (200, 200), (sqlstates, trace)
    if not same_recipe:
        assert sqlstates == ["23505"], trace
        assert any(sql.upper().startswith("ROLLBACK TO SAVEPOINT") for sql, _ in trace), trace

    assert {recipe_id: _persisted_children(recipe_id) for recipe_id in recipe_ids} == original
    organizer_ids = set()
    for url, user in ((put_url, owner), (patch_url, collaborator)):
        response = api_client.get(url, headers=user.token)
        assert response.status_code == 200
        (organizer,) = response.json()[field]
        assert organizer["name"] == name
        organizer_ids.add(organizer["id"])
    assert len(organizer_ids) == 1

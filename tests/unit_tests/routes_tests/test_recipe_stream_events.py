import asyncio
import logging
from collections.abc import Awaitable, Callable
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks

from mealie.routes.recipe.recipe_crud_routes import RecipeController
from mealie.schema.response.responses import SSEDataEventStatus


def stream_controller(request_bg: BackgroundTasks) -> SimpleNamespace:
    event_bus = SimpleNamespace(bg=request_bg)
    return SimpleNamespace(event_bus=event_bus, logger=logging.getLogger(__name__), _error_message=str)


@pytest.mark.asyncio
async def test_stream_sends_creation_events_after_client_disconnect():
    request_bg = BackgroundTasks()
    controller = stream_controller(request_bg)
    sent = asyncio.Event()
    release = asyncio.Event()

    async def publish() -> None:
        sent.set()

    async def create(on_progress: Callable[[str], Awaitable[None]]) -> str:
        await on_progress("working")
        await release.wait()
        controller.event_bus.bg.add_task(publish)
        return "new-recipe"

    stream = RecipeController._stream_recipe_creation(controller, create)
    first = await anext(stream)
    assert first.event == SSEDataEventStatus.PROGRESS

    await stream.aclose()
    release.set()
    await asyncio.wait_for(sent.wait(), timeout=5)

    assert request_bg.tasks == []


@pytest.mark.asyncio
async def test_stream_sends_creation_events_once_when_the_client_stays():
    request_bg = BackgroundTasks()
    controller = stream_controller(request_bg)
    calls: list[str] = []
    sent = asyncio.Event()

    async def publish() -> None:
        calls.append("recipe-created")
        sent.set()

    async def create(_: Callable[[str], Awaitable[None]]) -> str:
        controller.event_bus.bg.add_task(publish)
        return "new-recipe"

    events = [event async for event in RecipeController._stream_recipe_creation(controller, create)]
    await asyncio.wait_for(sent.wait(), timeout=5)
    await request_bg()

    assert [event.event for event in events] == [SSEDataEventStatus.DONE]
    assert calls == ["recipe-created"]

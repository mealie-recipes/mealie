import asyncio
import logging
from collections.abc import Awaitable, Callable
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks

from mealie.routes.recipe import recipe_crud_routes
from mealie.routes.recipe.recipe_crud_routes import RecipeController
from mealie.schema.response.responses import SSEDataEventStatus


def stream_controller(request_bg: BackgroundTasks) -> SimpleNamespace:
    # A stand-in for the controller: the stream method only needs these three attributes.
    event_bus = SimpleNamespace(bg=request_bg)
    return SimpleNamespace(event_bus=event_bus, logger=logging.getLogger(__name__), _error_message=str)


async def finish_stream_tasks() -> None:
    await asyncio.gather(*recipe_crud_routes._stream_tasks)


@pytest.mark.asyncio
async def test_events_are_sent_after_client_disconnect():
    request_bg = BackgroundTasks()
    controller = stream_controller(request_bg)
    release = asyncio.Event()
    sent: list[str] = []

    async def create(on_progress: Callable[[str], Awaitable[None]]) -> str:
        await on_progress("working")
        await release.wait()
        controller.event_bus.bg.add_task(sent.append, "recipe-created")
        return "new-recipe"

    stream = RecipeController._stream_recipe_creation(controller, create)
    first = await anext(stream)
    assert first.event == SSEDataEventStatus.PROGRESS

    await stream.aclose()  # the client disconnects
    release.set()
    await finish_stream_tasks()

    assert sent == ["recipe-created"]
    assert request_bg.tasks == []


@pytest.mark.asyncio
async def test_events_are_sent_once_when_client_stays():
    request_bg = BackgroundTasks()
    controller = stream_controller(request_bg)
    sent: list[str] = []

    async def create(_: Callable[[str], Awaitable[None]]) -> str:
        controller.event_bus.bg.add_task(sent.append, "recipe-created")
        return "new-recipe"

    events = [e async for e in RecipeController._stream_recipe_creation(controller, create)]
    await finish_stream_tasks()
    await request_bg()  # FastAPI runs the request's tasks after the response

    assert [e.event for e in events] == [SSEDataEventStatus.DONE]
    assert sent == ["recipe-created"]
    assert request_bg.tasks == []


@pytest.mark.asyncio
async def test_failing_event_is_logged_and_stream_still_completes(caplog: pytest.LogCaptureFixture):
    controller = stream_controller(BackgroundTasks())

    def broken_notifier() -> None:
        raise RuntimeError("notifier is down")

    async def create(_: Callable[[str], Awaitable[None]]) -> str:
        controller.event_bus.bg.add_task(broken_notifier)
        return "new-recipe"

    with caplog.at_level(logging.ERROR):
        events = [e async for e in RecipeController._stream_recipe_creation(controller, create)]
        await finish_stream_tasks()

    assert [e.event for e in events] == [SSEDataEventStatus.DONE]
    assert "Error in sending recipe creation events" in caplog.text

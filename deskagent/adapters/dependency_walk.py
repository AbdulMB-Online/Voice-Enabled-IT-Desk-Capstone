"""What a service relies on, read one record at a time. The service has no query for it."""

from collections.abc import Awaitable, Callable

from deskagent.contracts import Component, ComponentId, Dependencies, Service
from deskagent.ports import NotFound


async def walk(
    service: Service, component: Callable[[ComponentId], Awaitable[Component]]
) -> Dependencies:
    """Reads each component once, so parts that depend on each other do not go round for ever."""
    reached: set[ComponentId] = set()
    missing: set[ComponentId] = set()
    waiting = list(service.depends_on)
    while waiting:
        component_id = waiting.pop()
        if component_id in reached:
            continue
        reached.add(component_id)
        try:
            waiting.extend((await component(component_id)).depends_on)
        except NotFound:
            missing.add(component_id)
    return Dependencies(components=frozenset(reached), missing=frozenset(missing))

"""The names in an incident email come from records, and an ID stands in for a missing one."""

from typing import Any

from support.loader import load_world
from support.notices import OPENED
from support.world import small_dataset

from deskagent.adapters.fake import FakeCaller, FakeDesk, fake_ports
from deskagent.notifier.names import names_of
from deskagent.notifier.wording import IncidentNames
from deskagent.ports import CatalogReader, ServiceUnreachable


def catalog() -> CatalogReader:
    desk = FakeDesk(load_world(small_dataset()))
    return fake_ports(desk, FakeCaller(desk)).catalog


class DeadCatalog:
    def __getattr__(self, name: str) -> Any:
        async def lost(*_: object) -> None:
            raise ServiceUnreachable

        return lost


async def test_names_of_an_incident_come_from_the_catalog() -> None:
    assert await names_of(catalog(), OPENED) == IncidentNames(
        service="Project Workspaces", site="Harbor Point", team="Storage Platform"
    )


async def test_names_that_cannot_be_read_are_replaced_by_ids() -> None:
    names = await names_of(DeadCatalog(), OPENED)  # type: ignore[arg-type]

    assert names == IncidentNames(service="SVC-1", site="SITE-1", team="the service desk")


async def test_team_whose_name_cannot_be_read_is_named_by_its_id() -> None:
    class NoTargets:
        def __getattr__(self, name: str) -> Any:
            return getattr(DeadCatalog() if name == "routing_targets" else catalog(), name)

    names = await names_of(NoTargets(), OPENED)  # type: ignore[arg-type]

    assert names.team == "GRP-PLATFORM"

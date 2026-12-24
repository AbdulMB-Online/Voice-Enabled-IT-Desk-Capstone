"""Finding catalog names through a search that is exact and returns ten at most (VOI-13)."""

import pytest

from deskagent.adapters.fake import FakeDesk, FakeWorld, fake_ports
from deskagent.agents.name_finder import NameFinder
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    HeardText,
    RedactedText,
    RequestContext,
    ResourceMatches,
)
from deskagent.domain.conversation.config import NameSearch
from deskagent.ports import CatalogReader, ServiceUnreachable

CONTEXT = CallContext(call_id=CallId("CALL-1"), client=Agent.CONVERSATION)
SEARCH = NameSearch(minimum_similarity=0.7, filler_words=frozenset({"the", "called", "its"}))


def heard(text: str, confidence: float = 0.9) -> HeardText:
    return HeardText(text=RedactedText(text), confidence=confidence)


def catalog_of(*names: str) -> CatalogReader:
    resources = [
        {
            "resource_id": f"RES-{number}",
            "name": name,
            "service_id": "SVC-1",
            "owner_id": "EMP-1",
            "access_levels": ["read-only"],
            "migration_wave": 1,
        }
        for number, name in enumerate(names)
    ]
    return fake_ports(FakeDesk(FakeWorld.model_validate({"resources": resources}))).catalog


class Counting:
    """Passes searches on and keeps what was asked for."""

    def __init__(self, catalog: CatalogReader, failures: int = 0) -> None:
        self._catalog = catalog
        self._failures = failures
        self.asked: list[str] = []

    async def search_resources(self, context: RequestContext, name: str) -> ResourceMatches:
        self.asked.append(name)
        if self._failures:
            self._failures -= 1
            raise ServiceUnreachable
        return await self._catalog.search_resources(context, name)


CROWD = [f"Jasper {letter}ield" for letter in "abcdefghijkl"]


async def names(catalog: object, *guesses: HeardText) -> list[str]:
    finder = NameFinder(catalog, SEARCH)  # type: ignore[arg-type]
    return [match.name for match in await finder.resources(CONTEXT, guesses)]


async def test_name_finder_exact_name_is_found() -> None:
    assert await names(catalog_of("Larkspur Glen"), heard("its called larkspur glen")) == [
        "Larkspur Glen"
    ]


async def test_name_finder_misheard_word_is_found_by_a_shorter_piece() -> None:
    assert await names(catalog_of("Larkspur Glen"), heard("lark spare glenn")) == ["Larkspur Glen"]


async def test_name_finder_name_past_the_tenth_result_is_found_by_narrowing() -> None:
    catalog = catalog_of(*CROWD, "Jasper March")

    assert (await names(catalog, heard("jasper march")))[0] == "Jasper March"


async def test_name_finder_only_filler_words_asks_the_catalog_nothing() -> None:
    catalog = Counting(catalog_of("The Annex"))

    await names(catalog, heard("its the called"))

    assert catalog.asked == []


async def test_name_finder_same_words_again_uses_the_kept_results() -> None:
    catalog = Counting(catalog_of("Larkspur Glen"))
    finder = NameFinder(catalog, SEARCH)  # type: ignore[arg-type]
    await finder.resources(CONTEXT, (heard("larkspur glen"),))
    first = len(catalog.asked)

    await finder.resources(CONTEXT, (heard("larkspur glen"),))

    assert len(catalog.asked) == first


async def test_name_finder_failed_search_reaches_the_caller() -> None:
    with pytest.raises(ServiceUnreachable):
        await names(Counting(catalog_of("Larkspur Glen"), failures=1), heard("larkspur"))


async def test_name_finder_failed_search_is_not_kept() -> None:
    finder = NameFinder(Counting(catalog_of("Larkspur Glen"), failures=1), SEARCH)  # type: ignore[arg-type]
    with pytest.raises(ServiceUnreachable):
        await finder.resources(CONTEXT, (heard("larkspur glen"),))

    assert len(await finder.resources(CONTEXT, (heard("larkspur glen"),))) == 1


async def test_name_finder_service_is_found() -> None:
    world = FakeWorld.model_validate(
        {
            "services": [
                {
                    "service_id": "SVC-1",
                    "name": "Staff Mail",
                    "depends_on": [],
                    "owner_group": "GRP-1",
                }
            ]
        }
    )
    finder = NameFinder(fake_ports(FakeDesk(world)).catalog, SEARCH)

    assert [m.key for m in await finder.services(CONTEXT, (heard("staff male"),))] == ["SVC-1"]


async def test_name_finder_building_is_found() -> None:
    world = FakeWorld.model_validate(
        {"buildings": [{"building_id": "BLD-1", "name": "Potter House", "site_id": "SITE-1"}]}
    )
    finder = NameFinder(fake_ports(FakeDesk(world)).catalog, SEARCH)

    assert [m.key for m in await finder.buildings(CONTEXT, (heard("potters house"),))] == ["BLD-1"]

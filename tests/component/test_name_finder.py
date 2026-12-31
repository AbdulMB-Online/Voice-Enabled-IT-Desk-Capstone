"""Finding catalog names through a search that is exact and returns ten at most (VOI-13)."""

import pytest
from support.conversation import WORLD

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
    Site,
)
from deskagent.contracts.enums import BlockReason
from deskagent.domain.conversation.config import NameSearch
from deskagent.ports import Blocked, CatalogReader, ServiceUnreachable

CONTEXT = CallContext(call_id=CallId("CALL-1"), client=Agent.CONVERSATION)
SEARCH = NameSearch(
    minimum_similarity=0.7, filler_words=frozenset({"the", "called", "its"}), maximum_searches=60
)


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

    async def sites(self, context: RequestContext) -> tuple[Site, ...]:
        return await self._catalog.sites(context)


def finder_for(catalog: object) -> NameFinder:
    directory = fake_ports(FakeDesk(FakeWorld())).directory
    return NameFinder(catalog, directory, SEARCH)  # type: ignore[arg-type]


def finder_in(world: FakeWorld) -> NameFinder:
    ports = fake_ports(FakeDesk(world))
    return NameFinder(ports.catalog, ports.directory, SEARCH)


CROWD = [f"Jasper {letter}ield" for letter in "abcdefghijkl"]


async def names(catalog: object, *guesses: HeardText) -> list[str]:
    finder = finder_for(catalog)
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
    finder = finder_for(catalog)
    await finder.resources(CONTEXT, (heard("larkspur glen"),))
    first = len(catalog.asked)

    await finder.resources(CONTEXT, (heard("larkspur glen"),))

    assert len(catalog.asked) == first


async def test_name_finder_failed_search_reaches_the_caller() -> None:
    with pytest.raises(ServiceUnreachable):
        await names(Counting(catalog_of("Larkspur Glen"), failures=1), heard("larkspur"))


async def test_name_finder_failed_search_is_not_kept() -> None:
    finder = finder_for(Counting(catalog_of("Larkspur Glen"), failures=1))
    with pytest.raises(ServiceUnreachable):
        await finder.resources(CONTEXT, (heard("larkspur glen"),))

    assert len(await finder.resources(CONTEXT, (heard("larkspur glen"),))) == 1


def finder_of_services(*names: str) -> NameFinder:
    services = [
        {"service_id": f"SVC-{n}", "name": name, "depends_on": [], "owner_group": "GRP-1"}
        for n, name in enumerate(names, start=1)
    ]
    ports = fake_ports(FakeDesk(FakeWorld.model_validate({"services": services})))
    return NameFinder(ports.catalog, ports.directory, SEARCH)


async def test_name_finder_service_named_by_one_of_its_words_is_found_when_asked_to() -> None:
    finder = finder_of_services("Remote Access Gateway", "Staff Mail")

    found = await finder.services(CONTEXT, (heard("its the gateway"),), by_one_word=True)

    assert [match.name for match in found] == ["Remote Access Gateway"]


async def test_name_finder_service_named_by_one_word_is_not_found_unasked() -> None:
    """In an opening a word of a name may be ordinary speech: "I need access"."""
    finder = finder_of_services("Remote Access Gateway", "Staff Mail")

    assert await finder.services(CONTEXT, (heard("its the gateway"),)) == ()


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
    finder = finder_in(world)

    assert [m.key for m in await finder.services(CONTEXT, (heard("staff male"),))] == ["SVC-1"]


async def test_name_finder_building_is_found() -> None:
    world = FakeWorld.model_validate(
        {"buildings": [{"building_id": "BLD-1", "name": "Potter House", "site_id": "SITE-1"}]}
    )
    finder = finder_in(world)

    assert [m.key for m in await finder.buildings(CONTEXT, (heard("potters house"),))] == ["BLD-1"]


async def test_name_finder_site_is_found() -> None:
    world = FakeWorld.model_validate({"sites": [{"site_id": "SITE-1", "name": "Silverdale"}]})

    found = await finder_in(world).sites(CONTEXT, (heard("in silver dale"),))

    assert [match.key for match in found] == ["SITE-1"]


async def test_name_finder_person_is_found_by_employee_number() -> None:
    world = FakeWorld.model_validate({"employees": [person("Leila Calloway", "E1")]})

    found = await finder_in(world).people(CONTEXT, (heard("its for lila calloway"),))

    assert [match.key for match in found] == ["E1"]


def person(name: str, number: str) -> dict[str, object]:
    return {
        "employee_id": f"EMP-{number}",
        "employee_number": number,
        "name": name,
        "site_id": "SITE-1",
        "building_id": "BLD-1",
        "department": "d",
        "title": "t",
    }


class Refusing(Counting):
    """A guard that will not let one piece be searched for."""

    def __init__(self, catalog: CatalogReader, piece: str, reason: BlockReason) -> None:
        super().__init__(catalog)
        self._piece = piece
        self._reason = reason

    async def search_resources(self, context: RequestContext, name: str) -> ResourceMatches:
        if name == self._piece:
            raise Blocked(self._reason)
        return await super().search_resources(context, name)


async def test_name_finder_piece_that_may_be_a_secret_is_skipped() -> None:
    catalog = Refusing(catalog_of("Tulipa Court"), "tulip", BlockReason.SUSPECTED_SECRET)

    assert await names(catalog, heard("tulips court")) == ["Tulipa Court"]


async def test_name_finder_any_other_refusal_reaches_the_caller() -> None:
    catalog = Refusing(catalog_of("Tulipa Court"), "tulip", BlockReason.WRONG_CALL)

    with pytest.raises(Blocked):
        await names(catalog, heard("tulips court"))


async def test_name_finder_long_reply_stops_at_the_most_searches_allowed() -> None:
    catalog = Counting(catalog_of("Tulipa Court"))
    text = " ".join(f"{letter}nrelated" for letter in "abcdefghijklmnopqrstuvwxyz")

    await names(catalog, heard(text))

    assert len(catalog.asked) == SEARCH.maximum_searches


@pytest.mark.parametrize("said", ["corrievale", "porter", "staff", "juniper"])
async def test_name_finder_has_a_word_of_any_place_service_or_workspace(said: str) -> None:
    assert await finder_in(WORLD).has_a_word_of(CONTEXT, (heard(said),))


@pytest.mark.parametrize("said", ["plain", "junipers", "porters", "lark spur", "leila", "oseis"])
async def test_name_finder_has_a_word_of_a_name_when_one_is_misheard_or_is_a_persons(
    said: str,
) -> None:
    """A correction is often misheard too, and may be the name of who a request is for."""
    assert await finder_in(WORLD).has_a_word_of(CONTEXT, (heard(said),))


@pytest.mark.parametrize("said", ["the", "jun", "splendid"])
async def test_name_finder_has_no_word_of_a_name_when_only_filler_or_a_piece_is_said(
    said: str,
) -> None:
    finder = finder_for(catalog_of("The Annex", "Juniper Lane"))

    assert not await finder.has_a_word_of(CONTEXT, (heard(said),))


async def test_name_finder_word_with_too_many_results_may_be_in_a_name() -> None:
    """Only ten come back, so the name it is in may not be among them."""
    finder = finder_for(catalog_of(*(f"Jasper{letter} Field" for letter in "abcdefghijkl")))

    assert await finder.has_a_word_of(CONTEXT, (heard("jasper"),))


async def test_name_finder_word_the_guard_will_not_look_up_may_be_in_a_name() -> None:
    finder = finder_for(
        Refusing(catalog_of("Tulipa Court"), "splendid", BlockReason.SUSPECTED_SECRET)
    )

    assert await finder.has_a_word_of(CONTEXT, (heard("splendid"),))


async def test_name_finder_any_other_refusal_reaches_the_caller_of_has_a_word_of() -> None:
    finder = finder_for(Refusing(catalog_of("Tulipa Court"), "splendid", BlockReason.WRONG_CALL))

    with pytest.raises(Blocked):
        await finder.has_a_word_of(CONTEXT, (heard("splendid"),))


PEOPLE = [
    person("Leila Calloway", "E1"),
    person("Sam Osei", "E2"),
    person("Samuel Osei", "E3"),
    person("Priya Nair", "E4"),
    person("Priya Shah", "E5"),
]


async def called(said: str, people: list[dict[str, object]] = PEOPLE) -> str | None:
    found = await finder_in(FakeWorld.model_validate({"employees": people})).person_called(
        CONTEXT, said
    )
    return found.key if found else None


@pytest.mark.parametrize(
    ("said", "number"),
    [
        ("calloway", "E1"),
        ("Leila", "E1"),
        ("leilas", "E1"),
        ("nair", "E4"),
        ("the priya nair", "E4"),
    ],
)
async def test_name_finder_part_of_one_persons_name_finds_them(said: str, number: str) -> None:
    assert await called(said) == number


@pytest.mark.parametrize("said", ["priya", "osei", "zebedee", "priya calloway", "lei", "the", "jo"])
async def test_name_finder_part_of_no_name_or_of_several_finds_nobody(said: str) -> None:
    assert await called(said) is None


async def test_name_finder_part_of_a_name_with_too_many_results_finds_nobody() -> None:
    """Only ten come back, so somebody else with the name may not be among them."""
    crowd = [person("Sam Osei", "E0"), *(person(f"Samuel P{n}", f"E{n}") for n in range(1, 12))]

    assert await called("sam", crowd) is None


class RefusingDirectory:
    def __init__(self, reason: BlockReason) -> None:
        self._reason = reason

    async def search_by_name(self, context: RequestContext, name: str) -> object:
        raise Blocked(self._reason)


async def test_name_finder_part_of_a_name_that_may_be_a_secret_finds_nobody() -> None:
    directory = RefusingDirectory(BlockReason.SUSPECTED_SECRET)
    finder = NameFinder(catalog_of(), directory, SEARCH)  # type: ignore[arg-type]

    assert await finder.person_called(CONTEXT, "calloway") is None


async def test_name_finder_any_other_refusal_reaches_the_caller_of_person_called() -> None:
    directory = RefusingDirectory(BlockReason.WRONG_CALL)
    finder = NameFinder(catalog_of(), directory, SEARCH)  # type: ignore[arg-type]

    with pytest.raises(Blocked):
        await finder.person_called(CONTEXT, "calloway")

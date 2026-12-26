"""init-db makes the schema, and a run refuses any other."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from support.postgres import as_admin, database_settings, stores_for

from deskagent.adapters.postgres import DatabaseNotReady, init_database
from deskagent.settings import DatabaseSettings

pytestmark = pytest.mark.database


@pytest.fixture
def empty(database: DatabaseSettings) -> Iterator[DatabaseSettings]:
    """A database of its own, with no schema yet."""
    name = f"test_{uuid4().hex}"
    as_admin(lambda cursor: cursor.execute(f"CREATE DATABASE {name}"))
    yield database_settings(name)
    as_admin(lambda cursor: cursor.execute(f"DROP DATABASE {name} WITH (FORCE)"))


async def refusal(settings: DatabaseSettings) -> str:
    with pytest.raises(DatabaseNotReady) as refused:
        async with stores_for(settings):
            pass
    return str(refused.value)


def name_of(settings: DatabaseSettings) -> str:
    assert settings.url is not None
    return settings.url.get_secret_value().rsplit("/", 1)[1]


async def test_schema_missing_is_refused(empty: DatabaseSettings) -> None:
    assert "init-db" in await refusal(empty)


async def test_schema_made_by_init_db_is_accepted(empty: DatabaseSettings) -> None:
    await init_database(empty)

    async with stores_for(empty) as opened:
        assert opened is not None


async def test_schema_init_db_twice_changes_nothing(empty: DatabaseSettings) -> None:
    first = await init_database(empty)

    assert (len(first) > 0, await init_database(empty)) == (True, ())


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE schema_version SET sha256 = 'other'",
        "INSERT INTO schema_version (version, name, sha256) VALUES (999, 'later', 'x')",
        "DELETE FROM schema_version",
    ],
    ids=["edited file", "newer than this app", "older than this app"],
)
async def test_schema_that_is_not_the_one_we_know_is_refused(
    empty: DatabaseSettings, change: str
) -> None:
    await init_database(empty)
    as_admin(lambda cursor: cursor.execute(change), name_of(empty))

    assert "schema" in await refusal(empty)


async def test_schema_init_db_refuses_a_file_that_was_edited_after_it_was_applied(
    empty: DatabaseSettings,
) -> None:
    await init_database(empty)
    change = "UPDATE schema_version SET sha256 = 'other'"
    as_admin(lambda cursor: cursor.execute(change), name_of(empty))

    with pytest.raises(DatabaseNotReady, match="was changed"):
        await init_database(empty)


async def test_database_that_cannot_be_reached_is_refused_with_no_address(
    database: DatabaseSettings,
) -> None:
    nowhere = "postgresql://someone:hunter2@127.0.0.1:1/desk"
    settings = database_settings(url=nowhere, trace_reader_url=nowhere, connect_timeout_seconds=1)

    message = await refusal(settings)

    assert ("could not be reached" in message, "hunter2" in message) == (True, False)

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from support.harness import Harness, fake_harness, read_through_harness, service_harness
from support.postgres import postgres_harness
from support.stores import (
    CheckpointHarness,
    FileCheckpointHarness,
    MemoryCheckpointHarness,
    MemoryHarness,
    StoreHarness,
)


@pytest.fixture(
    params=[fake_harness, service_harness, read_through_harness],
    ids=["fake", "service", "read_through"],
)
async def harness(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Harness]:
    """Every contract test runs once per harness listed here."""
    async with request.param(tmp_path) as chosen:
        yield chosen


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.database)])
async def stores(request: pytest.FixtureRequest) -> AsyncIterator[StoreHarness]:
    if request.param == "memory":
        yield MemoryHarness()
        return
    async with postgres_harness(request.getfixturevalue("database")) as harness:
        yield harness


@pytest.fixture(params=[MemoryCheckpointHarness, FileCheckpointHarness], ids=["memory", "files"])
def kept(request: pytest.FixtureRequest, tmp_path: Path) -> CheckpointHarness:
    return request.param(tmp_path)

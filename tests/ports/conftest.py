from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from support.harness import Harness, fake_harness, service_harness
from support.stores import MemoryHarness, StoreHarness


@pytest.fixture(params=[fake_harness, service_harness], ids=["fake", "service"])
async def harness(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Harness]:
    """Every contract test runs once per harness listed here."""
    async with request.param(tmp_path) as chosen:
        yield chosen


@pytest.fixture(params=[MemoryHarness], ids=["memory"])
def stores(request: pytest.FixtureRequest) -> StoreHarness:
    return request.param()

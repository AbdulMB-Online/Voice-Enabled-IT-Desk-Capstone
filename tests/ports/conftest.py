import pytest
from support.harness import FakeHarness, Harness
from support.stores import MemoryHarness, StoreHarness


@pytest.fixture(params=[FakeHarness], ids=["fake"])
def harness(request: pytest.FixtureRequest) -> Harness:
    """Every contract test runs once per harness listed here."""
    return request.param()


@pytest.fixture(params=[MemoryHarness], ids=["memory"])
def stores(request: pytest.FixtureRequest) -> StoreHarness:
    return request.param()

import pytest
from support.harness import FakeHarness, Harness


@pytest.fixture(params=[FakeHarness], ids=["fake"])
def harness(request: pytest.FixtureRequest) -> Harness:
    """Every contract test runs once per harness listed here."""
    return request.param()

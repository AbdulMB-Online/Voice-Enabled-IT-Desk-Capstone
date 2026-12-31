"""The page's graphics: how values are sorted into columns."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deskagent.observability.dashboard.charts import Bins, bins

VALUES = st.lists(st.floats(min_value=0, max_value=1e6), min_size=1, max_size=50)


@pytest.mark.parametrize(
    ("values", "held"),
    [
        ([1.5, 1.5, 9.5], Bins(1.0, 1.0, (2, 0, 0, 0, 0, 0, 0, 0, 1))),
        ([0.0, 19.4], Bins(0.0, 2.0, (1, 0, 0, 0, 0, 0, 0, 0, 0, 1))),
        ([2.0, 4.0], Bins(2.0, 0.5, (1, 0, 0, 0, 1))),
        ([0.2], Bins(0.2, 0.02, (1,))),
        ([0.0, 0.0], Bins(0.0, 1.0, (2,))),
    ],
    ids=["seconds", "from nothing", "on an edge", "one small value", "all nothing"],
)
def test_bins_sorts_values_into_columns_of_a_round_width(values: list[float], held: Bins) -> None:
    assert bins(values) == held


@pytest.mark.parametrize(("step", "places"), [(20.0, 0), (1.0, 0), (0.5, 1), (0.002, 3)])
def test_bins_says_how_many_decimal_places_its_edges_need(step: float, places: int) -> None:
    assert Bins(0.0, step, (1,)).places == places


@given(VALUES)
def test_bins_counts_every_value_once(values: list[float]) -> None:
    assert sum(bins(values).counts) == len(values)


@given(VALUES)
def test_bins_never_makes_more_than_thirteen_columns(values: list[float]) -> None:
    assert len(bins(values).counts) <= 13


@given(VALUES)
def test_bins_has_a_value_in_its_first_and_its_last_column(values: list[float]) -> None:
    counts = bins(values).counts

    assert 0 not in (counts[0], counts[-1])

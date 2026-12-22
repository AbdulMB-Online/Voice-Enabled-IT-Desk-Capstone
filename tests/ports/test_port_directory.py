import pytest
from support.harness import Harness
from support.world import ANA, BEN, CLEO

from deskagent.contracts import Agent, EmployeeId, EmployeeNumber, RequestContext
from deskagent.ports import InvalidRequest, NotFound

OUTSIDE_A_CALL = RequestContext(client=Agent.IDENTITY)


@pytest.mark.parametrize("number", ["E10001", "10001", "e10001"])
async def test_directory_finds_an_employee_by_number(harness: Harness, number: str) -> None:
    found = await harness.ports.directory.find_by_number(OUTSIDE_A_CALL, EmployeeNumber(number))

    assert found is not None and found.employee_id == ANA


async def test_directory_answers_an_unknown_number_with_nothing(harness: Harness) -> None:
    found = await harness.ports.directory.find_by_number(OUTSIDE_A_CALL, EmployeeNumber("E99999"))

    assert found is None


async def test_directory_searches_by_part_of_a_name(harness: Harness) -> None:
    matches = await harness.ports.directory.search_by_name(OUTSIDE_A_CALL, "okoro")

    assert [employee.employee_id for employee in matches.results] == [BEN]


async def test_directory_refuses_a_name_that_is_too_short(harness: Harness) -> None:
    with pytest.raises(InvalidRequest):
        await harness.ports.directory.search_by_name(OUTSIDE_A_CALL, "an")


async def test_directory_record_shows_the_delegate_approver(harness: Harness) -> None:
    employee = await harness.ports.directory.employee(OUTSIDE_A_CALL, EmployeeId(CLEO))

    assert employee.out_of_office is not None and employee.out_of_office.delegate_approver == BEN


async def test_directory_raises_not_found_for_an_unknown_employee(harness: Harness) -> None:
    with pytest.raises(NotFound):
        await harness.ports.directory.employee(OUTSIDE_A_CALL, EmployeeId("EMP-9999"))

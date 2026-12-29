"""Which new incidents are worth an email (VOI-17)."""

from support.notices import OPENED

from deskagent.notifier.rules import email_for
from deskagent.ports import EmailState, IncidentEmail


def test_email_for_an_incident_with_enough_people_is_waiting_to_be_sent() -> None:
    assert email_for(OPENED, fewest_affected=12) == IncidentEmail(
        incident=OPENED, state=EmailState.WAITING
    )


def test_email_for_an_incident_with_fewer_people_is_not_needed() -> None:
    assert email_for(OPENED, fewest_affected=13).state is EmailState.NOT_NEEDED

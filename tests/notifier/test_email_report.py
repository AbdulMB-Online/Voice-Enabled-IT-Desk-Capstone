"""What a run says about its incident emails (VOI-17)."""

from support.notices import OPENED

from deskagent.contracts import IncidentRef
from deskagent.notifier.report import EmailReport
from deskagent.ports import EmailState, IncidentEmail


def test_report_counts_what_became_of_every_email() -> None:
    states = [EmailState.SENT, *EmailState]
    held = [
        IncidentEmail(
            incident=OPENED.model_copy(update={"reference": IncidentRef(f"INC-{n}")}), state=state
        )
        for n, state in enumerate(states)
    ]

    assert EmailReport.of(held, real=False) == EmailReport(
        sent=2, not_needed=1, refused=1, to_send=1, to_check=2, real=False
    )


def test_report_of_a_quiet_run_says_none() -> None:
    assert str(EmailReport.of((), real=True)) == "none"


def test_report_in_words_names_only_what_there_is() -> None:
    report = EmailReport(sent=2, not_needed=1, refused=0, to_send=0, to_check=0, real=True)

    assert str(report) == "2 sent, 1 not needed"


def test_report_in_words_says_what_a_person_has_to_do() -> None:
    report = EmailReport(sent=0, not_needed=0, refused=1, to_send=2, to_check=3, real=True)

    assert str(report) == (
        "1 refused, 2 still to send (use --recover), "
        "3 that may have been sent, to check in incident_emails.json"
    )


def test_report_in_words_says_when_nothing_was_really_sent() -> None:
    report = EmailReport(sent=2, not_needed=0, refused=0, to_send=0, to_check=0, real=False)

    assert str(report) == "2 sent (pretend only: real messages are off)"

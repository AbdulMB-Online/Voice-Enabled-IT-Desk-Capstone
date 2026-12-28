"""Whether the desk can keep a history of what it does, and what it could not keep."""

import pytest

from deskagent.observability.persistence_report import PersistenceReport, RunHistory

CUT_SHORT = "the run was cut short, so what it was doing then may be missing"


def test_persistence_report_starts_out_keeping_everything() -> None:
    assert PersistenceReport("postgres").keeping is True


def test_persistence_report_a_failure_means_nothing_is_kept_for_now() -> None:
    report = PersistenceReport("postgres")

    report.failed("step")

    assert report.keeping is False


def test_persistence_report_an_answer_means_records_are_kept_again() -> None:
    report = PersistenceReport("postgres")
    report.failed("step")

    report.answered()

    assert report.keeping is True


def test_persistence_report_with_nothing_lost_is_complete_once_finished() -> None:
    report = PersistenceReport("memory")

    assert [report.history(finished=done).complete for done in (False, True)] == [False, True]


def test_persistence_report_what_was_lost_is_still_counted_after_an_answer() -> None:
    report = PersistenceReport("postgres")
    report.failed("step")
    report.failed("trace")
    report.failed("step")
    report.answered()

    assert report.history(finished=True) == RunHistory(
        run_id=report.run_id,
        storage="postgres",
        finished=True,
        complete=False,
        lost={"step": 2, "trace": 1},
        notes=(),
    )


def test_persistence_report_a_read_that_failed_lost_nothing() -> None:
    report = PersistenceReport("postgres")

    report.failed(None)

    assert report.history(finished=True).complete is True


def test_persistence_report_a_note_makes_the_history_incomplete() -> None:
    report = PersistenceReport("postgres")

    report.note("the traces were not exported")

    history = report.history(finished=True)
    assert (history.complete, history.notes) == (False, ("the traces were not exported",))


def test_persistence_report_what_a_recovery_can_still_add_makes_the_history_incomplete() -> None:
    report = PersistenceReport("postgres")

    report.left_to_finish("the traces are in the database")

    history = report.history(finished=True)
    assert (history.complete, history.to_finish) == (False, ("the traces are in the database",))


def test_persistence_report_of_a_recovered_run_finds_out_again_what_is_left_to_finish() -> None:
    first = PersistenceReport("postgres")
    first.left_to_finish("the traces are in the database")

    again = PersistenceReport("postgres", first.history(finished=True))

    assert again.history(finished=True).complete is True


def test_persistence_report_reads_a_history_from_before_there_was_anything_to_finish() -> None:
    held = PersistenceReport("postgres").history(finished=True)
    before = held.model_dump_json(exclude={"to_finish"})

    assert RunHistory.model_validate_json(before) == held


def test_persistence_report_each_run_has_an_id_of_its_own() -> None:
    assert PersistenceReport("memory").run_id != PersistenceReport("memory").run_id


def test_persistence_report_of_a_recovered_run_goes_on_with_its_id_and_its_losses() -> None:
    first = PersistenceReport("postgres")
    first.failed("step")

    again = PersistenceReport("postgres", first.history(finished=True))

    assert again.history(finished=True) == first.history(finished=True)


@pytest.mark.parametrize("times", [1, 2])
def test_persistence_report_of_a_run_that_was_cut_short_says_so_once(times: int) -> None:
    report = PersistenceReport("postgres")
    for _ in range(times):
        report = PersistenceReport("postgres", report.history(finished=False))

    assert report.history(finished=True).notes == (CUT_SHORT,)


def test_persistence_report_says_where_the_earlier_records_are() -> None:
    held = PersistenceReport("postgres").history(finished=True)

    report = PersistenceReport("memory", held)

    assert report.history(finished=True).notes == (
        "the records from before a recovery are in postgres",
    )

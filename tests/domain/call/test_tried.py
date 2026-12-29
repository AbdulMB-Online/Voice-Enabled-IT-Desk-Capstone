"""Which results of the steps a caller tried still stand (VOI-23)."""

from support.critic import tried

from deskagent.domain.call.tried import last_results


def test_last_results_drop_one_the_caller_took_back() -> None:
    corrected = tried("fixed") + tried("still_failing", "fixed")

    assert last_results(corrected) == corrected[1:]


def test_last_results_keep_the_same_step_of_another_article() -> None:
    both = tried("still_failing", article="KB-1") + tried("fixed", article="KB-2")

    assert last_results(both) == both

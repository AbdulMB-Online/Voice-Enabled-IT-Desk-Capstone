"""The Critic's own checks against every record write the build-set labels expect (VOI-10).

The model says yes to all of them, so this proves the checks made by code: they pass every write
that is right, and refuse one with a single mistake in it before a model is asked.
"""

import pytest
from support.critic import SaysYes
from support.critic_build_set import MISTAKES, WRITES, LabelWrite, case, review, spoiled
from support.triage_facts import DATASET

from deskagent.contracts import CriticCode
from deskagent.domain.critic.case import WriteCase
from deskagent.domain.critic.question import ArticleText
from deskagent.guardrails.model_input import screen_model_input

# Access lost in a migration is reported for one person. VOI-23 adds the pattern that reads the
# wave an incident covers, and until then such a report is refused.
MIGRATION = [held for held in WRITES if case(held) is None]
CHECKED = [held for held in WRITES if case(held) is not None]
WITH_ARTICLE = [held for held in WRITES if held.write.get("article_id")]
SPOILED = [
    pytest.param(spoiled(held, mistake), id=f"{held.name}-{name}")
    for held in CHECKED
    for name, mistake in MISTAKES[WriteCase(str(case(held)))].items()
]


@pytest.mark.parametrize("held", CHECKED, ids=lambda held: held.name)
async def test_critic_approves_every_write_a_label_expects(held: LabelWrite) -> None:
    assert (await review(held, SaysYes())).codes == ()


@pytest.mark.parametrize("held", SPOILED)
async def test_critic_refuses_a_write_with_one_mistake_before_asking_a_model(
    held: LabelWrite,
) -> None:
    llm = SaysYes()

    verdict = await review(held, llm)

    assert (verdict.approved, llm.asked) == (False, [])


@pytest.mark.parametrize("held", WITH_ARTICLE, ids=lambda held: held.name)
async def test_critic_shows_the_model_what_the_article_in_the_write_is_for(
    held: LabelWrite,
) -> None:
    """Only a model can tell whether the caller's symptom is the article's."""
    llm, article = SaysYes(), DATASET["articles"][held.write["article_id"]]

    await review(held, llm)

    assert llm.asked[0].article == ArticleText(title=article["title"], text=article["text"])


@pytest.mark.parametrize("article_id", DATASET["articles"])
def test_every_article_reaches_a_model_whole(article_id: str) -> None:
    text: str = DATASET["articles"][article_id]["text"]

    assert screen_model_input(text) == text


@pytest.mark.parametrize("held", MIGRATION, ids=lambda held: held.name)
async def test_critic_refuses_a_migration_report_until_waves_can_be_read(held: LabelWrite) -> None:
    assert (await review(held, SaysYes())).codes == (CriticCode.MISSING_EVIDENCE,)


def test_every_kind_of_write_is_in_the_build_set() -> None:
    assert {case(held) for held in WRITES} == {*WriteCase, None}

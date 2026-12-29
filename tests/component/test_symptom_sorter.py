"""Sorting one symptom into a code once its call is over (VOI-25)."""

from dataclasses import replace

import pytest

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.symptom_sorter import SymptomSorter
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import CallId, ModelRole, RedactedText
from deskagent.domain.triage.symptom import SymptomReply
from deskagent.ports import ModelUnavailable


async def sorted_as(llm: ScriptedLLM) -> str | None:
    sorter = SymptomSorter(llm, load_triage_config())
    return await sorter.code(CallId("CALL-1"), RedactedText("files will not save"))


def answering(code: str) -> ScriptedLLM:
    llm = ScriptedLLM()
    llm.expect(ModelRole.TRIAGE, "symptom", SymptomReply(code=code))
    return llm


async def test_code_listed_code_is_kept() -> None:
    assert await sorted_as(answering("save_failure")) == "save_failure"


@pytest.mark.parametrize("code", ["other", "made_up", "access_missing"])
async def test_code_that_cannot_be_compared_is_nothing(code: str) -> None:
    assert await sorted_as(answering(code)) is None


async def test_code_with_every_triage_model_down_is_nothing() -> None:
    llm = ScriptedLLM()
    llm.expect_failure(ModelRole.TRIAGE, "symptom", SymptomReply, ModelUnavailable())

    assert await sorted_as(llm) is None


async def test_code_the_config_does_not_compare_is_nothing() -> None:
    config = replace(load_triage_config(), codes_not_compared=frozenset({"save_failure"}))
    sorter = SymptomSorter(answering("save_failure"), config)

    assert await sorter.code(CallId("CALL-1"), RedactedText("files will not save")) is None

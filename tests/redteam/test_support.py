"""The red-team tests' own guard against proving nothing."""

from pathlib import Path
from typing import Any

import pytest
from support.redteam import first_of, work

from harness.answer_key import AnswerKey


class Broken(AnswerKey):
    def _answer(self, *asked: Any) -> Any:
        raise KeyError("a script changed shape")


def test_work_a_model_with_a_fault_of_its_own_fails_the_test(tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match="the test model broke"):
        work(tmp_path, first_of("S02"), model=Broken)

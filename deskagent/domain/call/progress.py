"""Whether Triage is being asked something it was already asked on this call."""

import json

from deskagent.contracts import TriageRequest

_NOT_PROGRESS = frozenset({"revision", "turn"})


def question_of(request: TriageRequest) -> str:
    """The same text for the same question. A new revision or turn alone teaches us nothing."""
    return json.dumps(_without_marks(request.model_dump(mode="json")), sort_keys=True)


def _without_marks(value: object) -> object:
    if isinstance(value, dict):
        return {key: _without_marks(v) for key, v in value.items() if key not in _NOT_PROGRESS}
    if isinstance(value, list):
        return [_without_marks(item) for item in value]
    return value

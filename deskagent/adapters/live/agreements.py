"""The mock service's own yes to a write, which a live write needs beside the person's."""

from collections.abc import Iterable

from deskagent.adapters.live.replies import is_a_yes
from deskagent.contracts import CallerEvent, ConfirmActionTurn
from deskagent.contracts.enums import ConfirmAction


class Agreements:
    """One per call. A yes counts for one action on one target, until it is asked about again."""

    def __init__(self) -> None:
        self._agreed: set[tuple[ConfirmAction, str]] = set()

    def asking(self, turn: ConfirmActionTurn) -> None:
        self._agreed.discard((turn.value.action, turn.value.target))

    def answered(self, turn: ConfirmActionTurn, events: Iterable[CallerEvent]) -> None:
        if is_a_yes(events):
            self._agreed.add((turn.value.action, turn.value.target))

    def hold(self, action: ConfirmAction | None, target: str) -> bool:
        return action is not None and (action, target) in self._agreed

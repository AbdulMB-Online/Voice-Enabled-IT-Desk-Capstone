"""Lets a test take the stores down."""

from deskagent.ports import StoreUnavailable


class Outage:
    def __init__(self) -> None:
        self.down = False

    def check(self) -> None:
        if self.down:
            raise StoreUnavailable

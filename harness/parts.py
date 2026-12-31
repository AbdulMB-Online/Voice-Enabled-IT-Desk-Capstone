"""One part of a list, for jobs that run side by side.

`--part 2/3` is the second of three parts. The parts are counted off in turn, so every item is in
exactly one of them however long the list grows: a new world needs no job to be told of it.
"""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class Part:
    number: int  # the first is 1
    of: int


def part(text: str) -> Part:
    """Reads `2/3`."""
    try:
        number, of = (int(word) for word in text.split("/"))
    except ValueError:
        raise argparse.ArgumentTypeError("must look like 2/3") from None
    if not 1 <= number <= of:
        raise argparse.ArgumentTypeError(f"there is no part {number} of {of}")
    return Part(number, of)


def share(items: Sequence[T], chosen: Part) -> list[T]:
    return list(items[chosen.number - 1 :: chosen.of])

"""Policy text cut into numbered sections, and a fingerprint for each."""

import hashlib
import re
from collections.abc import Mapping

HEADER = "0"
_HEADING = re.compile(r"^## (\d+)\.")


def normalize(text: str) -> str:
    """Line endings and trailing whitespace never count as a change."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip("\n")


def split_sections(text: str) -> Mapping[str, str]:
    """Section `0` is everything before the first `## N.` heading; the rest are keyed by N.

    Each section keeps its own heading line and runs to just before the next heading.
    """
    pieces: dict[str, list[str]] = {HEADER: []}
    current = HEADER
    for line in normalize(text).split("\n"):
        heading = _HEADING.match(line)
        if heading is not None:
            current = heading.group(1)
            if current in pieces:
                raise ValueError(f"section {current} appears twice")
            pieces[current] = []
        pieces[current].append(line)
    return {key: normalize("\n".join(lines)) for key, lines in pieces.items()}


def section_hash(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()

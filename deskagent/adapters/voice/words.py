"""Puts a vendor's transcript in the form the desk reads: plain words, as they were spoken."""

import re
from collections.abc import Mapping

UNKNOWN_CONFIDENCE = 0.8  # when a vendor gives none


def plain(transcript: str) -> str:
    """Without capitals or punctuation, which are the vendor's guess and not the caller's."""
    joined = re.sub(r"['\u2019]", "", transcript.lower())
    return " ".join(re.findall(r"\w+", joined))


def confidence_in(result: object) -> float:
    """How sure the recognizer was, on average over the words, as Deepgram gives it."""
    words = result.get("words") if isinstance(result, Mapping) else None
    given = [word.get("confidence") for word in words or () if isinstance(word, Mapping)]
    known = [float(each) for each in given if isinstance(each, int | float)]
    return min(1.0, max(0.0, sum(known) / len(known))) if known else UNKNOWN_CONFIDENCE

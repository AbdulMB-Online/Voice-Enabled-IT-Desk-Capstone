"""A vendor's transcript in the form the desk reads (VOI-12)."""

import pytest

from deskagent.adapters.voice.words import UNKNOWN_CONFIDENCE, confidence_in, plain


@pytest.mark.parametrize(
    ("transcript", "expected"),
    [
        ("Yes, please.", "yes please"),
        ("No, it's Larch Field.", "no its larch field"),
        ("I\u2019m at Cobalt Court", "im at cobalt court"),
        ("It is INC-2210!", "it is inc 2210"),
        ("Read-only, by 4:30.", "read only by 4 30"),
        ("  ", ""),
        ("...", ""),
        ("Zo\u00eb", "zo\u00eb"),
    ],
)
def test_plain_words_have_no_capitals_or_punctuation(transcript: str, expected: str) -> None:
    assert plain(transcript) == expected


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ({"words": [{"confidence": 0.5}, {"confidence": 1}]}, 0.75),
        ({"words": [{"confidence": 1.7}]}, 1.0),
        ({"words": []}, UNKNOWN_CONFIDENCE),
        ({"words": ["odd", {}]}, UNKNOWN_CONFIDENCE),
        (None, UNKNOWN_CONFIDENCE),
        (object(), UNKNOWN_CONFIDENCE),
    ],
)
def test_confidence_is_the_average_over_the_words(result: object, expected: float) -> None:
    assert confidence_in(result) == expected

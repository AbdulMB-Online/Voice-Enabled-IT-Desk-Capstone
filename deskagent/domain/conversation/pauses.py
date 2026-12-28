"""Joins what a caller said in pieces, with pauses between them."""

from collections.abc import Sequence

from deskagent.contracts import HeardText, RedactedText


def joined(spoken: Sequence[tuple[HeardText, ...]]) -> tuple[HeardText, ...]:
    """The guesses for the whole: the likeliest of each piece, then the others, one at a time.

    The whole is only as likely as its least likely piece. Changing a piece lowers that by how
    much less likely the change is, so an unlikely guess never counts as much as the first.
    """
    if len(spoken) < 2:
        return spoken[0] if spoken else ()
    best = [max(guesses, key=lambda guess: guess.confidence) for guesses in spoken]
    sure = min(guess.confidence for guess in best)
    whole = [_one(best, sure)]
    for at, guesses in enumerate(spoken):
        for other in guesses:
            if other is not best[at]:
                likely = best[at].confidence
                share = other.confidence / likely if likely else 1.0
                whole.append(_one([*best[:at], other, *best[at + 1 :]], sure * share))
    return tuple(whole)


def _one(pieces: Sequence[HeardText], confidence: float) -> HeardText:
    return HeardText(
        text=RedactedText(" ".join(piece.text for piece in pieces)), confidence=confidence
    )

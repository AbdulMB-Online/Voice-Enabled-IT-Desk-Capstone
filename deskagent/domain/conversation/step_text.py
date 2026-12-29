"""Whether an article step may be said to a caller. Its text is data, from an article (VOI-23)."""

import re


def asks_for_a_secret(step: str, secrets: frozenset[str], harmless: frozenset[str]) -> bool:
    """Whether it names a password, a code or a recovery secret. The desk never asks for one,
    and never resets one, so a step about one is not for the desk to give.

    No list of the kinds of code is complete, so any code counts but the `harmless` ones, such as
    an error code."""
    words = " ".join(re.findall(r"[a-z0-9]+", step.lower().replace("'", "").replace("\u2019", "")))
    for phrase in harmless:
        words = re.sub(rf"\b{re.escape(phrase)}\b", " ", words)
    return any(f" {secret} " in f" {words} " for secret in secrets)

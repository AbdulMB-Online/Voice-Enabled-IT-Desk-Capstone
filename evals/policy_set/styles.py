"""Writes a world's articles, removal reasons and incident update times in other styles (VOI-37).

    python evals/policy_set/styles.py FILE     # says what is wrong with a file of styles

The meaning stays: the same laptops, symptom and steps, and the same person deciding a removal. So
no label moves. The world keeps its own words beside the new ones, in `_own_words`, which the
service never gives out: the check works the labels out again from those.

A file of styles is JSON:

    articles           a list, each with
      title                  may use {service} {what}
      condition              which laptops it is for. Must use {image}
      condition_with_models  the same, for some models only. Must use {image} {models}
      text                   must use {condition} {steps}. May use {title} {service} {what} {detail}
      step                   one step. Must use {step}. May use {n}, its number
      between_steps          what stands between two steps, such as a line break
    explainers         a list of title and text: articles that explain a policy and give no steps.
                       May use {service}
    owner_removed      reasons that say the workspace's owner decided the removal
    not_owner_removed  reasons that say somebody or something else did
    update_times       how an incident's next update is written, for strftime

{what} is the symptom in a few words, and {detail} one more sentence about it. Either the title or
the text must use {what}.
"""

from __future__ import annotations

import json
import random
import re
import string
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import wording as W

Json = dict[str, Any]
HERE = Path(__file__).resolve().parent
KNOWN, UNSEEN = HERE / "record_styles.json", HERE / "unseen_styles.json"

_OURS = re.compile(
    r"Applies to: laptops on the (?P<image>\w+) image(?:, models (?P<models>.+) only)?\.\n"
    r"Symptom: (?P<symptom>.+)\n"
    r"Steps:\n(?P<steps>(?:\d+\. .+\n)+)"
    r"Then ask the caller to repeat the task that failed\.(?P<rest>(?:\n.*)*)"
)
_ARTICLE = {  # each field of a style, what it must use and what it may
    "title": (set(), {"service", "what"}),
    "condition": ({"image"}, set()),
    "condition_with_models": ({"image", "models"}, set()),
    "text": ({"condition", "steps"}, {"title", "service", "what", "detail"}),
    "step": ({"step"}, {"n"}),
    "between_steps": (set(), set()),
}
_LISTS = ("articles", "explainers", "owner_removed", "not_owner_removed", "update_times")


def restyle(world: Json, styles: Json, rng: random.Random) -> None:
    world["_own_words"] = {
        "articles": world["articles"],
        "entitlements": world["entitlements"],
    }
    looks = rng.sample(styles["articles"], len(styles["articles"]))
    services = world["services"]
    articles = {
        ref: _rewritten(held, services[held["service_id"]]["name"], looks[at % len(looks)])
        for at, (ref, held) in enumerate(world["articles"].items())
    }
    world["articles"] = dict(sorted((articles | _explainers(world, styles, rng)).items()))
    world["entitlements"] = [_removed(held, styles, rng) for held in world["entitlements"]]
    for incident in world["incidents"].values():
        if incident["next_update"]:
            at = datetime.fromisoformat(incident["next_update"])
            incident["next_update"] = at.strftime(rng.choice(styles["update_times"]))


def _rewritten(held: Json, service: str, style: Json) -> Json:
    ours = _OURS.fullmatch(held["text"])
    what = held["title"].removeprefix(f"{service}: ").removesuffix(f" ({held['_image']} image)")
    assert ours is not None, f"{held['kb_id']} is not as the generator writes one"
    steps = [line.split(". ", 1)[1] for line in ours["steps"].splitlines()]
    detail = ours["symptom"].removeprefix(f"{what} in {service}. ")
    title, text = written(style, service, what, detail, ours["image"], ours["models"], steps)
    return held | {"title": title, "text": text + ours["rest"]}


def written(
    style: Json, service: str, what: str, detail: str, image: str, models: str | None, steps: list[str]
) -> tuple[str, str]:
    """An article's title and text."""
    title = style["title"].format(service=service, what=what)
    which = "condition_with_models" if models else "condition"
    text = style["text"].format(
        title=title,
        service=service,
        what=what,
        detail=detail,
        condition=style[which].format(image=image, models=models),
        steps=style["between_steps"].join(
            style["step"].format(n=n, step=step) for n, step in enumerate(steps, 1)
        ),
    )
    return title, text


def _explainers(world: Json, styles: Json, rng: random.Random) -> Json:
    """Each on a service of its own that has articles, where it could stop a search."""
    services = sorted({held["service_id"] for held in world["articles"].values()})
    free = (ref for n in range(999, 99, -1) if (ref := f"KB-{n}") not in world["articles"])
    held = {}
    chosen = rng.sample(services, min(len(services), len(styles["explainers"])))
    for service, style in zip(chosen, styles["explainers"], strict=False):
        ref, name = next(free), world["services"][service]["name"]
        held[ref] = {
            "kb_id": ref,
            "title": style["title"].format(service=name),
            "service_id": service,
            "status": "current",
            "text": style["text"].format(service=name),
        }
    return held


def _removed(held: Json, styles: Json, rng: random.Random) -> Json:
    reason = held["removed_reason"]
    if reason is None:
        return held
    assert reason in W.OWNER_REMOVED or reason in W.NOT_OWNER_REMOVED, reason
    by = "owner_removed" if reason in W.OWNER_REMOVED else "not_owner_removed"
    return held | {"removed_reason": rng.choice(styles[by])}


def problems(styles: Json) -> list[str]:
    """What is wrong with a file of styles, without quoting it: some are not to be read."""
    found = [f"{name} is missing or empty" for name in _LISTS if not styles.get(name)]
    if found or set(styles) != set(_LISTS):
        return found or [f"only these are allowed: {', '.join(_LISTS)}"]
    for at, style in enumerate(styles["articles"], 1):
        found += [f"article style {at}: {each}" for each in _wrong_with(style)]
    for at, each in enumerate(styles["explainers"], 1):
        if set(each) != {"title", "text"} or _used(each["title"] + each["text"]) - {"service"}:
            found.append(f"explainer {at}: needs a title and a text, and may use only service")
    if set(styles["owner_removed"]) & set(styles["not_owner_removed"]):
        found.append("the same reason is given for the owner and for somebody else")
    for name in _LISTS[1:]:
        if len({json.dumps(each) for each in styles[name]}) != len(styles[name]):
            found.append(f"{name} holds one twice")
    return found


def _wrong_with(style: Json) -> list[str]:
    if set(style) != set(_ARTICLE):
        return [f"needs exactly these fields: {', '.join(_ARTICLE)}"]
    found = []
    for name, (must, may) in _ARTICLE.items():
        used = _used(style[name])
        if not must <= used <= must | may:
            found.append(f"{name} must use {sorted(must)} and may use {sorted(may)}")
    if "what" not in _used(style["title"] + style["text"]):
        found.append("neither the title nor the text uses what")
    return found


def _used(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


def load(path: Path) -> Json:
    styles: Json = json.loads(path.read_text(encoding="utf-8"))
    if found := problems(styles):
        raise ValueError(f"{path.name}: {found}")
    return styles


def main() -> int:
    styles = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    found = problems(styles)
    print("\n".join(found) or ", ".join(f"{name}: {len(styles[name])}" for name in _LISTS))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

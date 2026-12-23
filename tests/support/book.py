"""The real rule file and the real 2026 policy text, as a book for one call date."""

import re
from datetime import datetime
from pathlib import Path

from deskagent.policy.book import PolicyBook, PolicySnapshot
from deskagent.policy.files import load_rule_file

POLICIES = Path(__file__).resolve().parents[2] / "data" / "policies"
NOVEMBER = datetime(2026, 11, 9, 10, 30)


def real_book(
    started_at: datetime | None = NOVEMBER, *, reword: tuple[str, str] | None = None
) -> PolicyBook:
    """`reword=(policy, section)` changes one section, so the rules citing it read as changed."""
    texts = {path.stem: path.read_text(encoding="utf-8") for path in POLICIES.glob("*.md")}
    if reword is not None:
        policy, section = reword
        heading = re.search(rf"^## {section}\..*$", texts[policy], re.MULTILINE)
        assert heading is not None
        texts[policy] = (
            texts[policy][: heading.end()]
            + "\nAn extra sentence nobody reviewed."
            + texts[policy][heading.end() :]
        )
    return PolicyBook.for_call(PolicySnapshot.from_texts(texts), load_rule_file(), started_at)

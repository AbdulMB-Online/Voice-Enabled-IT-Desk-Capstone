"""Writes deskagent/config/policy_rules.json from data/policies/ and evals/policy_set/SCENARIOS.md.

One rule for each policy section that a scenario row cites. Run it again after a policy changes,
then read the new quotes before committing the file.
"""

import json
import re
import sys
from pathlib import Path

from deskagent.policy.files import DEFAULT_RULE_FILE
from deskagent.policy.seed import seed_rule_file

ROOT = Path(__file__).resolve().parents[1]
POLICIES = ROOT / "data" / "policies"
SCENARIOS = ROOT / "evals" / "policy_set" / "SCENARIOS.md"
QUEUE = "Q-APP-FOLLOWUP"
SHORT = {
    "AUTH": "DESK-AUTH-2026",
    "ACCESS": "DESK-ACCESS-2026",
    "TRIAGE": "DESK-TRIAGE-2026",
    "RECORDS": "DESK-RECORDS-2026",
    "SECURITY": "DESK-SECURITY-2026",
    "VOICE": "DESK-VOICE-2026",
}
# Policies that replace one another. The superseded triage policy is listed so its date is known,
# but no rule ever cites it.
FAMILIES = {
    "triage": ("DESK-TRIAGE-2025", "DESK-TRIAGE-2026"),
    "auth": ("DESK-AUTH-2026",),
    "access": ("DESK-ACCESS-2026",),
    "records": ("DESK-RECORDS-2026",),
    "security": ("DESK-SECURITY-2026",),
    "voice": ("DESK-VOICE-2026",),
}
_CITATION = re.compile(rf"\b({'|'.join(SHORT)}) (\d+(?:(?:, | and )\d+)*)")


def cited_sections(text: str) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for name, numbers in _CITATION.findall(text):
        for number in re.findall(r"\d+", numbers):
            found.add((SHORT[name], number))
    return found


def main() -> int:
    texts = {path.stem: path.read_text(encoding="utf-8") for path in POLICIES.glob("*.md")}
    cited = cited_sections(SCENARIOS.read_text(encoding="utf-8"))
    data = seed_rule_file(texts, FAMILIES, cited, QUEUE)
    DEFAULT_RULE_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(cited)} rules to {DEFAULT_RULE_FILE.relative_to(ROOT)}")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())

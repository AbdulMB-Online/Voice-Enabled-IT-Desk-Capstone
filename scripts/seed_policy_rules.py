"""Writes deskagent/config/policy_rules.json from data/policies/.

One rule for each section of the newest policy in each family. Run it again after a policy
changes, then read the new quotes before committing the file.
"""

import json
import sys
from pathlib import Path

from deskagent.policy.files import DEFAULT_RULE_FILE
from deskagent.policy.seed import seed_rule_file

ROOT = Path(__file__).resolve().parents[1]
POLICIES = ROOT / "data" / "policies"
QUEUE = "Q-APP-FOLLOWUP"
SECURITY_QUEUE = "Q-SECOPS"
RECOVERY_QUEUE = "Q-IDENTITY-RECOVERY"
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


def main() -> int:
    texts = {path.stem: path.read_text(encoding="utf-8") for path in POLICIES.glob("*.md")}
    data = seed_rule_file(texts, FAMILIES, QUEUE, SECURITY_QUEUE, RECOVERY_QUEUE)
    DEFAULT_RULE_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {DEFAULT_RULE_FILE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

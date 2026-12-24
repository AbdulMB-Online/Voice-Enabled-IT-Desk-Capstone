"""Small synthetic policies and the rule file made from them, for the policy tests."""

from datetime import datetime

from deskagent.policy.sections import section_hash, split_sections

OLD_ID = "DESK-T-2025"
NEW_ID = "DESK-T-2026"
OTHER_ID = "DESK-O-2026"

OLD_TEXT = (
    "# Old triage\nPolicy ID: DESK-T-2025.\nEffective 2025-03-01. Superseded for calls "
    "on or after 2026-07-01.\n\n## 1. Matching\nLink by title.\n"
)
NEW_TEXT = (
    "# New triage\nPolicy ID: DESK-T-2026.\nEffective 2026-07-01. Supersedes DESK-T-2025.\n\n"
    "## 1. Matching\nMatch by component.\n\n## 2. Isolated\nUse the article.\n"
)
OTHER_TEXT = "# Other\nPolicy ID: DESK-O-2026.\nEffective 2026-07-01.\n\n## 1. Only\nDo it.\n"

TEXTS = {OLD_ID: OLD_TEXT, NEW_ID: NEW_TEXT, OTHER_ID: OTHER_TEXT}

BEFORE = datetime(2026, 6, 30, 23, 59, 59)
CUTOVER = datetime(2026, 7, 1, 0, 0, 0)
AFTER = datetime(2026, 11, 5, 9, 30, 0)


def rule_entry(rule_id: str, policy_id: str, section: str, texts: dict[str, str]) -> dict[str, str]:
    body = split_sections(texts[policy_id])[section]
    return {
        "rule_id": rule_id,
        "policy_id": policy_id,
        "section": section,
        "quote": body.splitlines()[1],
        "section_hash": section_hash(body),
    }


def rule_file_data(texts: dict[str, str] = TEXTS) -> dict[str, object]:
    return {
        "handoff_queue": "Q-APP-FOLLOWUP",
        "security_queue": "Q-SECOPS",
        "recovery_queue": "Q-IDENTITY-RECOVERY",
        "families": {"triage": [OLD_ID, NEW_ID], "other": [OTHER_ID]},
        "headers": {
            policy_id: section_hash(split_sections(text)["0"]) for policy_id, text in texts.items()
        },
        "sections": {
            policy_id: [key for key in split_sections(text) if key != "0"]
            for policy_id, text in texts.items()
        },
        "rules": [
            rule_entry("triage.match", NEW_ID, "1", texts),
            rule_entry("triage.isolated", NEW_ID, "2", texts),
            rule_entry("other.only", OTHER_ID, "1", texts),
        ],
    }

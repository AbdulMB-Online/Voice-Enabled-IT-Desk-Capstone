"""Loads the rule file from disk and refuses a bad one at startup."""

import json
from pathlib import Path

from pydantic import ValidationError

from deskagent.policy.rules import RuleFile

DEFAULT_RULE_FILE = Path(__file__).resolve().parents[1] / "config" / "policy_rules.json"


class RuleFileError(Exception):
    """The rule file cannot be used. The message is fixed, so it never echoes the file."""


def load_rule_file(path: Path = DEFAULT_RULE_FILE) -> RuleFile:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise RuleFileError("the policy rule file cannot be read") from error
    try:
        return RuleFile.model_validate(json.loads(raw))
    except json.JSONDecodeError:
        raise RuleFileError("the policy rule file is not valid JSON") from None
    except ValidationError:
        raise RuleFileError("the policy rule file does not fit its schema") from None

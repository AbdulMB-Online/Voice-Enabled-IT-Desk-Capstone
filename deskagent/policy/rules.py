"""The rule file: which rule rests on which section of which policy."""

from collections.abc import Mapping
from typing import Self

from pydantic import model_validator

from deskagent.contracts.base import Contract, Token


class Rule(Contract):
    rule_id: Token
    policy_id: Token
    section: Token
    quote: str
    section_hash: Token


class RuleFile(Contract):
    handoff_queue: Token
    security_queue: Token  # DESK-SECURITY-2026 section 1
    recovery_queue: Token  # DESK-SECURITY-2026 section 2
    # Policies that replace one another, by family name. A policy in no family is not selectable.
    families: Mapping[str, tuple[Token, ...]]
    # The hash of each policy's header block, which holds its effective date.
    headers: Mapping[Token, Token]
    # The section numbers each policy had when the file was made. A new or missing one blocks
    # the policy's rules, because a new section may change what an old one means.
    sections: Mapping[Token, tuple[Token, ...]]
    rules: tuple[Rule, ...]

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        members = [policy for family in self.families.values() for policy in family]
        if len(members) != len(set(members)):
            raise ValueError("a policy is in more than one family")
        if set(self.headers) != set(members):
            raise ValueError("every policy in a family needs a header hash, and no other")
        if set(self.sections) != set(members):
            raise ValueError("every policy in a family needs its section numbers, and no other")
        ids = [rule.rule_id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("a rule ID is used twice")
        if any(rule.policy_id not in members for rule in self.rules):
            raise ValueError("a rule names a policy that is in no family")
        if any(rule.section not in self.sections[rule.policy_id] for rule in self.rules):
            raise ValueError("a rule names a section that is not pinned")
        return self

    def family_of(self, policy_id: str) -> tuple[str, ...]:
        return next(family for family in self.families.values() if policy_id in family)

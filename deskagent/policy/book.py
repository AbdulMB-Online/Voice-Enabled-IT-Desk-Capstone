"""The rules that apply to one call, fixed by the call's start date."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from enum import StrEnum
from typing import Self

from deskagent.contracts import PolicyId, RuleRef
from deskagent.policy.effective import effective_date
from deskagent.policy.rules import RuleFile
from deskagent.policy.sections import HEADER, section_hash, split_sections


class BlockedBecause(StrEnum):
    NOT_IN_FORCE = "not_in_force"
    SECTION_CHANGED = "section_changed"
    HEADER_UNREADABLE = "header_unreadable"
    POLICY_UNAVAILABLE = "policy_unavailable"
    UNKNOWN_RULE = "unknown_rule"


@dataclass(frozen=True)
class BlockedRule:
    """A rule the desk must not apply. The call is handed off."""

    reason: BlockedBecause


@dataclass(frozen=True)
class PolicySnapshot:
    """Policy text as read, cut into sections. A policy that could not be read is absent."""

    sections: Mapping[str, Mapping[str, str]]

    @classmethod
    def from_texts(cls, texts: Mapping[str, str]) -> Self:
        cut: dict[str, Mapping[str, str]] = {}
        for policy_id, text in texts.items():
            try:
                cut[policy_id] = split_sections(text)
            except ValueError:
                continue  # a policy that cannot be cut up is treated as unavailable
        return cls(cut)

    @classmethod
    def unavailable(cls) -> Self:
        return cls({})


@dataclass(frozen=True)
class PolicyBook:
    snapshot: PolicySnapshot
    rules: RuleFile
    started_at: datetime | None

    @classmethod
    def for_call(
        cls, snapshot: PolicySnapshot, rules: RuleFile, started_at: datetime | None
    ) -> Self:
        return cls(snapshot, rules, started_at)

    @property
    def handoff_queue(self) -> str:
        return self.rules.handoff_queue

    @property
    def security_queue(self) -> str:
        return self.rules.security_queue

    @property
    def recovery_queue(self) -> str:
        return self.rules.recovery_queue

    def rule(self, rule_id: str) -> RuleRef | BlockedRule:
        found = next((rule for rule in self.rules.rules if rule.rule_id == rule_id), None)
        if found is None:
            return BlockedRule(BlockedBecause.UNKNOWN_RULE)
        dates = self._family_dates(self.rules.family_of(found.policy_id))
        if isinstance(dates, BlockedRule):
            return dates
        if self._in_force(dates) != found.policy_id:
            return BlockedRule(BlockedBecause.NOT_IN_FORCE)
        in_text = self.snapshot.sections[found.policy_id]
        if {key for key in in_text if key != HEADER} != set(self.rules.sections[found.policy_id]):
            return BlockedRule(BlockedBecause.SECTION_CHANGED)
        section = in_text.get(found.section)
        if section is None or section_hash(section) != found.section_hash:
            return BlockedRule(BlockedBecause.SECTION_CHANGED)
        return RuleRef(
            rule_id=found.rule_id,
            policy_id=PolicyId(found.policy_id),
            section=found.section,
            section_hash=found.section_hash,
        )

    def text_of(self, rule_id: str) -> str | BlockedRule:
        """The whole section the rule comes from, for a model to read."""
        rule = self.rule(rule_id)
        if isinstance(rule, BlockedRule):
            return rule
        return self.snapshot.sections[rule.policy_id][rule.section]

    def _family_dates(self, family: tuple[str, ...]) -> Mapping[str, date] | BlockedRule:
        """Every member must be readable and unchanged, or a newer one could be hidden."""
        dates: dict[str, date] = {}
        for policy_id in family:
            header = self.snapshot.sections.get(policy_id, {}).get(HEADER)
            if header is None:
                return BlockedRule(BlockedBecause.POLICY_UNAVAILABLE)
            if section_hash(header) != self.rules.headers[policy_id]:
                return BlockedRule(BlockedBecause.SECTION_CHANGED)
            effective = effective_date(header)
            if effective is None:
                return BlockedRule(BlockedBecause.HEADER_UNREADABLE)
            dates[policy_id] = effective
        return dates

    def _in_force(self, dates: Mapping[str, date]) -> str | None:
        if self.started_at is None:
            return None
        started = self.started_at
        current = {
            policy_id: effective
            for policy_id, effective in dates.items()
            if datetime.combine(effective, time.min) <= started
        }
        return max(current, key=lambda policy_id: current[policy_id], default=None)

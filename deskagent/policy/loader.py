"""Reads the policy text a rule file names, through the policy port."""

import logging

from deskagent.contracts import Agent, PolicyId, RequestContext
from deskagent.policy.book import PolicySnapshot
from deskagent.policy.rules import RuleFile
from deskagent.ports import PolicyReader, PortError

_logger = logging.getLogger(__name__)
_CONTEXT = RequestContext(client=Agent.TRIAGE)


async def load_snapshot(reader: PolicyReader, rules: RuleFile) -> PolicySnapshot:
    """A policy that cannot be read is left out, and its family's rules are then blocked.

    Only the policies the rule file names are read. A failure never means "unchanged".
    """
    texts: dict[str, str] = {}
    for policy_id in rules.headers:
        try:
            texts[policy_id] = (await reader.policy(_CONTEXT, PolicyId(policy_id))).text
        except PortError as error:
            _logger.warning(
                "policy text not read", extra={"policy_id": policy_id, "reason": str(error)}
            )
    return PolicySnapshot.from_texts(texts)

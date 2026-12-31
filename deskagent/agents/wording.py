"""Puts what the desk says into turns, with names and times as people say them."""

from collections.abc import Sequence
from dataclasses import dataclass

from deskagent.agents.spoken_config import Spoken
from deskagent.contracts import (
    HANDOFF_OUTCOMES,
    ActionTarget,
    AskTurn,
    CloseTurn,
    ConfirmableWrite,
    ConfirmActionTurn,
    ConfirmDetailTurn,
    EmployeeNumber,
    IncidentAction,
    InformTurn,
    Location,
    Need,
    NeedEnding,
    NoteAction,
    OfferChannelTurn,
    Outcome,
    ReportAction,
    RequestContext,
    ResourceId,
    ServiceId,
    Slot,
    TicketAction,
    TicketRef,
    TicketState,
    TicketStatus,
)
from deskagent.contracts.turns import WORD_LIMIT
from deskagent.domain.conversation.spoken import people, twelve_hour
from deskagent.ports import AgentPorts


@dataclass(frozen=True)
class SaidValue:
    spoken: str
    value: str  # what the service is told is being confirmed


class Wording:
    def __init__(self, ports: AgentPorts, spoken: Spoken) -> None:
        self._catalog = ports.catalog
        self._directory = ports.directory
        self._spoken = spoken
        self._told: set[TicketRef] = set()  # whose status this call has already said

    def ask(self, slot: Slot, *, again: bool = False) -> AskTurn:
        say = self._spoken.ask[slot]
        if again:
            say = f"{self._spoken.not_caught} {say}"
        return AskTurn(slot=slot, say=say)

    def ask_roughly(self) -> AskTurn:
        return AskTurn(slot=Slot.SCOPE, say=self._spoken.roughly)

    def keypad(self, slot: Slot) -> OfferChannelTurn:
        return OfferChannelTurn(channel="keypad", slot=slot, say=self._spoken.keypad[slot])

    def app(self) -> OfferChannelTurn:
        return OfferChannelTurn(channel="app", say=self._spoken.app_offer)

    def read_back(
        self, slot: Slot, said: SaidValue, *, again: bool = False, push: bool = False
    ) -> ConfirmDetailTurn:
        prompt = self._spoken.push_follows if push else self._spoken.read_back[slot]
        say = prompt.format(value=said.spoken)
        if again:
            say = f"{self._spoken.yes_or_no} {say}"
        return ConfirmDetailTurn(slot=slot, value=said.value, say=say)

    def did_you_mean(self, slot: Slot, said: SaidValue) -> ConfirmDetailTurn:
        say = self._spoken.did_you_mean.format(value=said.spoken)
        return ConfirmDetailTurn(slot=slot, value=said.value, say=say)

    def step(self, step: str, service: str) -> str:
        """The article's own words, then the question. It may be too long for one turn."""
        text = step.strip()
        whole = text if text.endswith((".", "!", "?")) else f"{text}."
        return self._spoken.step.give.format(step=whole, service=service)

    def step_check(self, service: str) -> str:
        return self._spoken.step.check.format(service=service)

    async def ending(
        self, context: RequestContext, needs: Sequence[NeedEnding]
    ) -> tuple[InformTurn | CloseTurn, ...]:
        """How each need ended, once for those that ended alike, then goodbye. Few turns are
        left by now, so each holds as much as fits."""
        parts = [await self._ended(context, need) for need in needs]
        said = [""]
        for part in dict.fromkeys((*parts, self._spoken.goodbye)):
            together = f"{said[-1]} {part}".strip()
            if len(together.split()) < WORD_LIMIT:
                said[-1] = together
            else:
                said.append(part)
        return (*(InformTurn(say=text) for text in said[:-1]), CloseTurn(say=said[-1]))

    async def _ended(self, context: RequestContext, need: NeedEnding) -> str:
        """What was done, and who is next. A follow-up is promised only if a queue has it."""
        status = need.ticket_status
        if status is not None and not need.handed_off and status.ticket_ref not in self._told:
            return (await self.ticket_status(context, status)).say
        said = [self._done(need)] if need.outcome not in HANDOFF_OUTCOMES else []
        if need.handed_off:
            said.append(self._passed_on(need))
        elif not said:
            said.append(self._spoken.not_passed_on)
        elif need.next_owner is not None:
            owner = await self._owner(context, need.next_owner)
            said.append(self._spoken.next_owner.format(owner=owner))
        return " ".join(said)

    def _passed_on(self, need: NeedEnding) -> str:
        if need.outcome is Outcome.SECURITY_ESCALATION:
            return self._spoken.passed_to_security
        return self._spoken.ticket_refused if need.ticket_refused else self._spoken.passed_on

    def _done(self, need: NeedEnding) -> str:
        prompt: str | None = getattr(self._spoken.ending, need.outcome.value, None)
        if prompt is None or (need.reference is None and "{" in prompt):
            return self._spoken.nothing_changed
        return prompt.format(reference=need.reference)

    async def ticket_status(self, context: RequestContext, status: TicketStatus) -> InformTurn:
        prompts = self._spoken.ticket_status
        owner = await self._owner(context, status.owner)
        prompt = prompts.get(status.state, prompts["other"])
        self._told.add(status.ticket_ref)
        return InformTurn(say=prompt.format(ticket=status.ticket_ref, owner=owner))

    async def _owner(self, context: RequestContext, key: str) -> str:
        targets = await self._catalog.routing_targets(context)
        names: dict[str, str] = {group.group_id: group.name for group in targets.groups}
        names |= {queue.queue_id: queue.name for queue in targets.queues}
        return names.get(key, self._spoken.unknown_owner)

    async def write(
        self, context: RequestContext, action: ConfirmableWrite, need: Need, *, again: bool = False
    ) -> ConfirmActionTurn:
        say = await self._question(context, action, need)
        if again:
            say = f"{self._spoken.yes_or_no} {say}"
        target = ActionTarget(action=action.confirm_action, target=action.target)
        return ConfirmActionTurn(value=target, say=say)

    async def _question(self, context: RequestContext, action: ConfirmableWrite, need: Need) -> str:
        """The action, its target, and what the caller gave that goes into the record."""
        prompts = self._spoken.write
        match action:
            case NoteAction():
                if need.deadline is None or not need.deadline.confirmed:
                    return prompts.note.format(target=action.target)
                time = twelve_hour(need.deadline.value)
                return prompts.note_by.format(target=action.target, time=time)
            case TicketAction():
                return await self._ticket(context, action, need)
            case IncidentAction():
                return prompts.incident.format(
                    target=await self._name(context, Slot.SERVICE, action.service_id),
                    site=(await self._catalog.site(context, action.site_id)).name,
                    people=people(action.affected_count),
                )
            case ReportAction():
                count = people(action.affected_count)
                if need.deadline is None or not need.deadline.confirmed:
                    return prompts.report.format(target=action.target, people=count)
                time = twelve_hour(need.deadline.value)
                return prompts.report_by.format(target=action.target, people=count, time=time)

    async def _ticket(self, context: RequestContext, action: TicketAction, need: Need) -> str:
        prompts = self._spoken.write
        workspace = need.resource is not None and need.resource.value == action.subject_id
        if workspace or action.access_level is not None:
            target = await self._name(context, Slot.RESOURCE, action.subject_id)
        else:
            target = await self._name(context, Slot.SERVICE, action.subject_id)
        if action.state is TicketState.RESOLVED_FIRST_CONTACT:
            return prompts.solved.format(target=target)
        time = twelve_hour(action.deadline) if action.deadline is not None else None
        if action.access_level is None:
            prompt = prompts.ticket if time is None else prompts.ticket_by
            return prompt.format(target=target, time=time)
        prompt = prompts.request if time is None else prompts.request_by
        return prompt.format(target=target, time=time, level=_level(action.access_level))

    async def said(self, context: RequestContext, slot: Slot, value: object) -> SaidValue:
        text = str(value)
        match slot:
            case Slot.PRINCIPAL:
                person = await self._directory.find_by_number(context, EmployeeNumber(text))
                if person is None:
                    return SaidValue(spoken=text, value=text)
                # A caller knows a colleague by name or ID, and not always by their number.
                return SaidValue(spoken=person.name, value=person.employee_id)
            case Slot.ACCESS_LEVEL:
                return SaidValue(spoken=_level(text), value=text)
            case Slot.SCOPE:
                return SaidValue(spoken=people(int(text)), value=text)
            case Slot.DEADLINE:
                return SaidValue(spoken=twelve_hour(text), value=text)
            case Slot.RESOURCE | Slot.SERVICE | Slot.LOCATION:
                name = await self._name(context, slot, value)
                return SaidValue(spoken=name, value=name)
        return SaidValue(spoken=text, value=text)

    async def _name(self, context: RequestContext, slot: Slot, value: object) -> str:
        if isinstance(value, Location):
            if value.building_id is not None:
                return (await self._catalog.building(context, value.building_id)).name
            return (await self._catalog.site(context, value.site_id)).name
        if slot is Slot.SERVICE:
            return (await self._catalog.service(context, ServiceId(str(value)))).name
        return (await self._catalog.resource(context, ResourceId(str(value)))).name


def _level(level: str) -> str:
    return level.replace("-", " ")

"""The service's ports for one live call."""

from dataclasses import replace

from deskagent.adapters.live.agreements import Agreements
from deskagent.adapters.live.caller import LiveCaller, LiveWords, Pace
from deskagent.adapters.live.names import NamingCatalog
from deskagent.adapters.live.writes import AgreedIncidents, AgreedTickets
from deskagent.observability.tracer import Tracer
from deskagent.ports import ServicePorts, Timer, VoiceLine


def live_ports(
    service: ServicePorts,
    voice: VoiceLine,
    tracer: Tracer,
    timer: Timer,
    words: LiveWords,
    pace: Pace,
) -> tuple[ServicePorts, LiveCaller]:
    """The same service, with a person on the line. Every other port is as it was."""
    agreements = Agreements()
    caller = LiveCaller(service.caller, voice, agreements, tracer, timer, words, pace)
    ports = replace(
        service,
        caller=caller,
        catalog=NamingCatalog(service.catalog, voice),
        ticket_writes=AgreedTickets(service.ticket_writes, agreements),
        incident_writes=AgreedIncidents(service.incident_writes, agreements),
    )
    return ports, caller

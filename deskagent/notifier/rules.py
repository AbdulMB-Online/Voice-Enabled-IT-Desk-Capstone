"""Which new incidents are worth an email."""

from deskagent.ports import EmailState, IncidentEmail, OpenedIncident


def email_for(incident: OpenedIncident, fewest_affected: int) -> IncidentEmail:
    enough = incident.affected_count >= fewest_affected
    state = EmailState.WAITING if enough else EmailState.NOT_NEEDED
    return IncidentEmail(incident=incident, state=state)

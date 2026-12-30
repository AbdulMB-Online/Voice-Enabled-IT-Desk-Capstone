"""What the notifier's tests share."""

from datetime import datetime

from deskagent.contracts import CallId, IncidentRef, ServiceId, SiteId
from deskagent.notifier.wording import IncidentNames
from deskagent.ports import EmailState, IncidentEmail, IncidentMessage, OpenedIncident

OPENED = OpenedIncident(
    call_id=CallId("CALL-1"),
    reference=IncidentRef("INC-9001"),
    service_id=ServiceId("SVC-1"),
    site_id=SiteId("SITE-1"),
    affected_count=12,
    reported_at=datetime(2026, 9, 3, 13, 4),
)


NAMES = IncidentNames(service="Mail", site="Harbor Point", team="Messaging")


WAITING = IncidentEmail(incident=OPENED, state=EmailState.WAITING)


SENT_AT = datetime(2026, 9, 3, 13, 20)
MESSAGE = IncidentMessage(
    site_id=SiteId("SITE-1"),
    marker="INC-9001/ab12",
    subject="Mail at Harbor Point [INC-9001/ab12]",
    body="Mail is down.\nSay <hello> & wait.",
    short="Mail is down.",
)

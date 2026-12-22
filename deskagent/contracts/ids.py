"""A type per kind of identifier, so the type checker catches mix-ups.

No format is checked: data we have not seen may number records differently. An ID a model
proposes is checked against the service's records instead.
"""

from typing import NewType

CallId = NewType("CallId", str)
EmployeeId = NewType("EmployeeId", str)
EmployeeNumber = NewType("EmployeeNumber", str)
ResourceId = NewType("ResourceId", str)
ServiceId = NewType("ServiceId", str)
SiteId = NewType("SiteId", str)
BuildingId = NewType("BuildingId", str)
DeviceId = NewType("DeviceId", str)
ComponentId = NewType("ComponentId", str)
TicketRef = NewType("TicketRef", str)
NoteId = NewType("NoteId", str)
ReportId = NewType("ReportId", str)
IncidentRef = NewType("IncidentRef", str)
ArticleId = NewType("ArticleId", str)
PolicyId = NewType("PolicyId", str)
GroupId = NewType("GroupId", str)
QueueId = NewType("QueueId", str)

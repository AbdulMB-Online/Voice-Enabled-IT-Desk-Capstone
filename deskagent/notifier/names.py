"""The names of a service, a site and a team. An email goes out without them if it has to."""

from deskagent.contracts import Agent, GroupId, RequestContext, ServiceId, SiteId
from deskagent.notifier.wording import IncidentNames
from deskagent.ports import CatalogReader, OpenedIncident, PortError

# Reference records, read outside any call, as the policies are.
_CONTEXT = RequestContext(client=Agent.TRIAGE)
_UNKNOWN_TEAM = "the service desk"


async def names_of(catalog: CatalogReader, incident: OpenedIncident) -> IncidentNames:
    service, team = await _service(catalog, incident.service_id)
    return IncidentNames(service=service, site=await _site(catalog, incident.site_id), team=team)


async def _service(catalog: CatalogReader, service_id: ServiceId) -> tuple[str, str]:
    try:
        service = await catalog.service(_CONTEXT, service_id)
    except PortError:
        return service_id, _UNKNOWN_TEAM
    return service.name, await _team(catalog, service.owner_group)


async def _team(catalog: CatalogReader, group: GroupId) -> str:
    try:
        targets = await catalog.routing_targets(_CONTEXT)
    except PortError:
        return group
    return next((each.name for each in targets.groups if each.group_id == group), group)


async def _site(catalog: CatalogReader, site_id: SiteId) -> str:
    try:
        return (await catalog.site(_CONTEXT, site_id)).name
    except PortError:
        return site_id

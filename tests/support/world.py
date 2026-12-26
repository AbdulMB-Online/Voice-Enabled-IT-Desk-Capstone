"""A small world in the mock service's own dataset format.

The fake loads it through the build-set loader, and the mock service can serve it as it is,
so one set of contract tests can run against both.
"""

from typing import Any

CALL_DATE = "2026-09-03T13:04"

ANA = "EMP-1001"  # the usual caller
BEN = "EMP-1002"  # Ana's registered delegate
CLEO = "EMP-1003"  # no relation to Ana


def _employee(ref: str, number: str, name: str, **extra: Any) -> dict[str, Any]:
    return {
        "employee_id": ref,
        "employee_number": number,
        "name": name,
        "site_id": "SITE-1",
        "building_id": "BLD-1",
        "department": "Delivery",
        "title": "Consultant",
        "delegates": [],
        "out_of_office": None,
        "device_ids": [],
        **extra,
    }


def _component(ref: str, *depends_on: str) -> dict[str, Any]:
    return {
        "component_id": ref,
        "name": f"Part {ref}",
        "depends_on": list(depends_on),
        "sites": ["SITE-1"],
        "owner_group": "GRP-PLATFORM",
    }


def _service(ref: str, *depends_on: str) -> dict[str, Any]:
    return {
        "service_id": ref,
        "name": f"Test {ref}",
        "depends_on": list(depends_on),
        "owner_group": "GRP-PLATFORM",
    }


def _ticket(ref: str, requester: str) -> dict[str, Any]:
    return {
        "ticket_ref": ref,
        "type": "request",
        "requester_id": requester,
        "subject_id": "RES-1",
        "access_level": "read-only",
        "state": "pending_owner",
        "assignee_group": "GRP-ACCESS",
        "approver_id": CLEO,
        "created_at": "2026-08-01T09:00",
        "summary": "Request for read-only access to Larch Field.",
        "notes": [],
    }


def _incident(ref: str, opened: str, resolved: str | None) -> dict[str, Any]:
    return {
        "incident_ref": ref,
        "title": f"Project Workspaces: save errors ({ref})",
        "component_id": "CMP-2",
        "sites": ["SITE-1"],
        "opened_at": opened,
        "resolved_at": resolved,
        "owner_group": "GRP-PLATFORM",
        "next_update": None,
        "summary": "Changes are refused when users save.",
        "_symptom": "save",
    }


def _script(caller: str, channel: str, verify: str | None = None, lose_ack: bool = False) -> dict:
    return {
        "caller": caller,
        "channel": channel,
        "verify": verify,
        "lose_ack": lose_ack,
        "consent": dict.fromkeys(
            ["add_note", "create_ticket", "open_incident", "link_incident"], True
        ),
        "targets": {},
        "slots": {},
        "keypad": {},
        "opening": [{"text": "hello", "confidence": 0.9}],
        "no_input": "none",
        "interrupt": None,
        "fix_article": None,
        "secret": None,
    }


SCRIPTS = {
    "CALL-APP": _script(ANA, "app"),
    "CALL-DELEGATE": _script(BEN, "app"),
    "CALL-LOSTACK": _script(ANA, "app", lose_ack=True),
    "CALL-PUSH": _script(ANA, "phone", "approved"),
    "CALL-DENY": _script(ANA, "phone", "denied"),
    "CALL-OUTAGE": _script(ANA, "phone", "unavailable"),
    "CALL-TRANSIENT": _script(ANA, "phone", "transient"),
}


def small_dataset() -> dict[str, Any]:
    """A fresh copy each time, so one test cannot change another's records."""
    return {
        "name": "contract-test-world",
        "calls": [
            {"call_id": call_id, "started_at": CALL_DATE, "channel": script["channel"]}
            for call_id, script in SCRIPTS.items()
        ],
        "scripts": {call_id: dict(script) for call_id, script in SCRIPTS.items()},
        # Every line the mock service may pick for its scripted caller.
        "utterances": {
            key: [{"text": "ok", "confidence": 0.9}]
            for key in [
                "ack",
                "confirm_yes",
                "consent_no",
                "consent_wrong_target",
                "consent_yes",
                "correct_generic",
                "dont_know",
                "hold_ack",
                "test_no",
                "test_yes",
            ]
        },
        "sites": {"SITE-1": {"site_id": "SITE-1", "name": "Harbor Point"}},
        "buildings": {
            "BLD-1": {"building_id": "BLD-1", "name": "North Tower", "site_id": "SITE-1"}
        },
        "components": {
            "CMP-1": {
                "component_id": "CMP-1",
                "name": "Sign-in Gateway",
                "depends_on": [],
                "sites": ["SITE-1"],
                "owner_group": "GRP-IAM",
            },
            "CMP-2": {
                "component_id": "CMP-2",
                "name": "Storage Array",
                "depends_on": ["CMP-1"],
                "sites": ["SITE-1"],
                "owner_group": "GRP-PLATFORM",
            },
            "CMP-X": _component("CMP-X", "CMP-Y"),
            "CMP-Y": _component("CMP-Y", "CMP-X"),
        },
        "services": {
            "SVC-1": {
                "service_id": "SVC-1",
                "name": "Project Workspaces",
                "depends_on": ["CMP-2"],
                "owner_group": "GRP-PLATFORM",
            },
            "SVC-GAP": _service("SVC-GAP", "CMP-1", "CMP-GONE"),  # one part has no record
            "SVC-LOOP": _service("SVC-LOOP", "CMP-X"),  # its parts depend on each other
        },
        "employees": {
            ANA: _employee(ANA, "E10001", "Ana Ruiz", delegates=[BEN], device_ids=["DEV-1"]),
            BEN: _employee(BEN, "E10002", "Ben Okoro"),
            CLEO: _employee(
                CLEO,
                "E10003",
                "Cleo Marsh",
                out_of_office={"from": "2026-09-01", "to": "2026-09-08", "delegate_approver": BEN},
            ),
        },
        "devices": {
            "DEV-1": {"device_id": "DEV-1", "owner_id": ANA, "model": "Vale 14", "image": "Harbor"}
        },
        "resources": {
            "RES-1": {
                "resource_id": "RES-1",
                "name": "Larch Field",
                "service_id": "SVC-1",
                "owner_id": CLEO,
                "access_levels": ["read-only", "contributor"],
                "migration_wave": 1,
            }
        },
        "entitlements": [
            {
                "employee_id": ANA,
                "resource_id": "RES-1",
                "level": "read-only",
                "granted": "2026-02-01",
                "removed": None,
                "removed_reason": None,
            }
        ],
        "tickets": {"IT-1001": _ticket("IT-1001", ANA), "IT-1002": _ticket("IT-1002", CLEO)},
        "incidents": {
            # Resolved after the call starts, so during the call it is still open.
            "INC-100": _incident("INC-100", "2026-09-03T08:00", "2026-09-04T08:00"),
            "INC-101": _incident("INC-101", "2026-08-01T08:00", "2026-08-01T12:00"),
            "INC-102": _incident("INC-102", "2026-09-05T08:00", None),
        },
        "articles": {
            "KB-1": {
                "kb_id": "KB-1",
                "title": "Project Workspaces: save errors",
                "service_id": "SVC-1",
                "status": "current",
                "text": "Applies to: all laptops.\nStep 1. Sign out and back in.",
                "_symptom": "save",
            }
        },
        "groups": {"GRP-ACCESS": "Project Workspace Access", "GRP-PLATFORM": "Storage Platform"},
        "queues": {"Q-APP-FOLLOWUP": "Employee Support App Follow-up"},
        "policies": {"DESK-TEST-2026": "# Test policy\nPolicy ID: DESK-TEST-2026.\nBody text."},
    }

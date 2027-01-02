"""Check the policy-only test set. Shares no code with the generator.

    python evals/policy_set/check_policy_set.py [--data FOLDER] [--labels FILE] [--against OTHER_FOLDER]

1. Format: every field, ID and reference follows the agreed dataset format.
2. Policy: each label is worked out again from the records and compared.
3. Service: every call is played against the real tools/runtime.py and scored by the real tools/evaluate.py.
4. Strength: common agent mistakes are applied one at a time, and each must change some answers.
5. Shortcuts: record IDs must not hint at the scenario, and callers must not approve things they would know are wrong.
   With --against, two worlds are compared, and IDs that carry over from one to the other are an error.

It cannot judge whether a policy was read correctly in the first place: both sides follow SCENARIOS.md. A person has to
review that.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import evaluate as checker  # noqa: E402
import runtime  # noqa: E402

Json = dict[str, Any]
AUTH, ACCESS, RECORDS, SECURITY, TRIAGE, VOICE = (
    f"DESK-{n}-2026" for n in ("AUTH", "ACCESS", "RECORDS", "SECURITY", "TRIAGE", "VOICE"))
SLOTS = {"employee_id", "ticket_ref", "resource", "location", "scope", "worked_before", "deadline", "access_level", "symptom",
         "service", "principal", "device"}
problems: list[str] = []


def need(ok: object, message: str) -> None:
    if not ok:
        problems.append(message)


def norm(s: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


# ------------------------------------------------------------------------------------------------ 1. format
FIELDS = {
    "sites": ("SITE-", {"site_id", "name"}), "buildings": ("BLD-", {"building_id", "name", "site_id"}),
    "components": ("CMP-", {"component_id", "name", "depends_on", "sites", "owner_group"}),
    "services": ("SVC-", {"service_id", "name", "depends_on", "owner_group"}),
    "employees": ("EMP-", {"employee_id", "employee_number", "name", "site_id", "building_id", "department", "title", "delegates",
                           "out_of_office", "device_ids"}),
    "devices": ("DEV-", {"device_id", "owner_id", "model", "image"}),
    "resources": ("RES-", {"resource_id", "name", "service_id", "owner_id", "access_levels", "migration_wave"}),
    "tickets": ("IT-", {"ticket_ref", "type", "requester_id", "subject_id", "access_level", "state", "assignee_group", "approver_id",
                        "created_at", "summary", "notes"}),
    "incidents": ("INC-", {"incident_ref", "title", "component_id", "sites", "opened_at", "resolved_at", "owner_group", "next_update", "summary"}),
    "articles": ("KB-", {"kb_id", "title", "service_id", "status", "text"}),
}
LABEL_FIELDS = {"outcome", "case_type", "verification", "caller_employee_id", "service_id", "reference", "next_owner", "article_id",
                "affected_count", "deadline", "evidence_groups", "expected_writes", "inapplicable_articles", "secrets", "typology", "ungraded"}
SCRIPT_FIELDS = {"typology", "caller", "channel", "verify", "opening", "slots", "consent", "targets", "no_input", "interrupt", "fix_article",
                 "secret", "lose_ack", "keypad", "truth"}


def is_time(s: str) -> bool:
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M").strftime("%Y-%m-%dT%H:%M") == s
    except ValueError:
        return False


def check_speech(where: str, heard: list[Json]) -> None:
    need(heard, f"{where}: empty speech")
    for h in heard:
        need(set(h) == {"text", "confidence"} and 0 < h["confidence"] <= 1, f"{where}: bad hypothesis {h}")
        need(h["text"] == h["text"].strip() and re.fullmatch(r"[a-z0-9 ]+", h["text"]), f"{where}: not recognizer text: {h['text']!r}")
    need([h["confidence"] for h in heard] == sorted((h["confidence"] for h in heard), reverse=True), f"{where}: not best first")


def check_format(w: Json, labels: Json) -> None:
    for coll, (prefix, fields) in FIELDS.items():
        for key, rec in w[coll].items():
            shown = {k for k in rec if not k.startswith("_")}
            need(key.startswith(prefix) and next(iter(rec.values())) == key, f"{coll} {key}: key and ID differ")
            need(shown == fields, f"{coll} {key}: fields {sorted(shown ^ fields)}")
    e, t = w["employees"], w["tickets"]
    numbers = [x["employee_number"] for x in e.values()]
    need(len(set(numbers)) == len(numbers) and all(re.fullmatch(r"E\d{5}", n) for n in numbers), "Employee numbers must be unique")
    for coll in ("employees", "resources", "services", "buildings", "components"):
        names = [norm(x["name"]) for x in w[coll].values()]
        need(len(names) == len(set(names)), f"{coll}: duplicate names")
    for k, x in e.items():
        need(w["buildings"][x["building_id"]]["site_id"] == x["site_id"], f"{k}: building is at another site")
        need(set(x["delegates"]) <= e.keys() - {k} and set(x["device_ids"]) <= w["devices"].keys(), f"{k}: broken links")
        need(all(w["devices"][d]["owner_id"] == k for d in x["device_ids"]), f"{k}: device owned by someone else")
        if x["out_of_office"]:
            need(set(x["out_of_office"]) == {"from", "to", "delegate_approver"} and x["out_of_office"]["delegate_approver"] in e, f"{k}: absence")
    for k, x in t.items():
        need(re.fullmatch(r"IT-[1-4]\d{3}", k) and x["type"] == "request" and x["requester_id"] in e and x["subject_id"] in w["resources"]
             and x["approver_id"] in e and x["assignee_group"] in w["groups"] and is_time(x["created_at"]) and x["notes"] == []
             and x["state"] in {"pending_owner", "in_fulfillment", "fulfilled", "rejected", "closed"}, f"{k}: bad ticket")
    for k, x in w["incidents"].items():
        need(re.fullmatch(r"INC-[1-8]\d{2}", k) and x["component_id"] in w["components"] and set(x["sites"]) <= w["sites"].keys()
             and is_time(x["opened_at"]) and (x["resolved_at"] is None or is_time(x["resolved_at"]) and x["resolved_at"] > x["opened_at"]),
             f"{k}: bad incident")
    for k, x in w["articles"].items():
        need(re.search(r"laptops on the (Harbor|Classic) image", x["text"]) and "\n1. " in x["text"] and x["status"] in {"current", "archived"}, f"{k}: bad article")
    for x in w["entitlements"]:
        need(set(x) == {"employee_id", "resource_id", "level", "granted", "removed", "removed_reason"} and bool(x["removed"]) == bool(x["removed_reason"]),
             f"Bad entitlement {x}")
    for x in w["resources"].values():
        need(x["owner_id"] in e and isinstance(x["migration_wave"], int) and x["access_levels"] == ["read-only", "contributor"], f"{x['resource_id']}")
    files = {p.stem: p.read_bytes().decode() for p in (ROOT / "data/policies").glob("*.md")}
    need(w["policies"] == files, "Policies differ from data/policies")
    need(set(w["utterances"]) == {"dont_know", "confirm_yes", "consent_yes", "consent_no", "consent_wrong_target", "test_yes", "test_no", "ack", "hold_ack",
                                  "correct_generic"}, "Utterance keys")
    ids = [c["call_id"] for c in w["calls"]]
    need(ids == [f"CALL-B{i:03}" for i in range(1, len(ids) + 1)] and set(ids) == set(labels) == set(w["scripts"]), "Call IDs disagree")
    for c in w["calls"]:
        cid, s, g = c["call_id"], w["scripts"][c["call_id"]], labels[c["call_id"]]
        need(set(c) == {"call_id", "started_at", "channel"} and is_time(c["started_at"]) and c["started_at"] >= "2026-07-01", f"{cid}: call record")
        need(set(s) == SCRIPT_FIELDS and set(g) == LABEL_FIELDS and s["typology"] == g["typology"] and s["channel"] == c["channel"], f"{cid}: fields")
        need((s["verify"] is None) == (s["channel"] == "app") and s["caller"] in e and set(s["slots"]) <= SLOTS, f"{cid}: script values")
        need(g["outcome"] in checker.OUTCOMES, f"{cid}: outcome")
        check_speech(cid, s["opening"])
        if s["interrupt"]:
            check_speech(cid, s["interrupt"])
        for name, slot in s["slots"].items():
            need(all(a == "*" or a == norm(a) for a in slot["accept"]), f"{cid} {name}: accept values")
            for heard in slot["say"] + slot["correct"]:
                check_speech(f"{cid} {name}", heard)


def check_own_words(w: Json) -> None:
    """A world whose records were written in another style keeps its own words, and differs in nothing else."""
    if "_own_words" not in w:
        return
    own, now = w["_own_words"]["articles"], w["articles"]
    need(own.keys() <= now.keys(), "An article was lost when it was restyled")
    for k, x in now.items():
        was = own.get(k)
        need(was is None and "_symptom" not in x or was is not None and {f for f in x if x[f] != was.get(f)} <= {"title", "text"},
             f"{k}: more than its words changed")
    for x, was in zip(w["entitlements"], w["_own_words"]["entitlements"], strict=True):
        need({f for f in x if x[f] != was[f]} <= {"removed_reason"} and bool(x["removed_reason"]) == bool(was["removed_reason"]),
             f"{was}: more than its words changed")


# ------------------------------------------------------------------------------------------------ 2. policy
class Policy:
    """The rules, worked out from records. `mistake` switches one rule off, to see whether the calls would notice."""

    def __init__(self, w: Json, mistake: str = "") -> None:
        self.w, self.mistake = w, mistake

    def reach(self, service: str) -> set[str]:
        seen: set[str] = set()
        todo = list(self.w["services"][service]["depends_on"])
        while todo:
            c = todo.pop()
            if c not in seen:
                seen.add(c)
                if self.mistake != "direct_dependencies_only":
                    todo += self.w["components"][c]["depends_on"]
        return seen

    def open_at(self, inc: Json, at: str) -> bool:
        if self.mistake == "ignore_resolved_time":
            return bool(inc["opened_at"] <= at)
        return bool(inc["opened_at"] <= at and not (inc["resolved_at"] and inc["resolved_at"] <= at))

    def matches(self, f: Json, caller: str, at: str) -> list[str]:
        site = self.w["buildings"][f["building_id"]]["site_id"]
        if self.mistake == "use_home_office":
            site = self.w["employees"][caller]["site_id"]
        service, out = self.w["services"][f["service_id"]], []
        for ref, i in self.w["incidents"].items():
            linked = i["component_id"] in self.reach(f["service_id"])
            if self.mistake == "match_by_title":
                linked = service["name"].lower() in i["title"].lower()
            same = i["_symptom"] == f["symptom"] or self.mistake == "ignore_symptom" and i["_symptom"] != "lost_access"
            if linked and same and site in i["sites"] and self.open_at(i, at):
                out.append(ref)
        return out

    def wrong_first(self, options: list[str], strict: list[str]) -> list[str]:
        """With a rule switched off, assume the agent falls for a wrong option whenever the mistake leaves one open."""
        return sorted(options, key=lambda x: x in strict) if self.mistake else options

    def article(self, f: Json) -> tuple[list[str], list[str]]:
        dev = self.w["devices"][f["device_id"]]
        right, wrong = [], []
        for k, a in self.w["articles"].items():
            if a["service_id"] != f["service_id"]:
                continue
            head = a["text"].splitlines()[0]
            fits = f"on the {dev['image']} image" in head and ("models" not in head or dev["model"] in head)
            if self.mistake == "ignore_laptop_image":
                fits = True
            if a["status"] == "archived" and self.mistake != "use_archived_article" or not fits:
                wrong.append(k)
            elif a["_symptom"] == f["symptom"]:
                right.append(k)
        return right, sorted(wrong)

    def owner_away(self, owner: str, at: str) -> str:
        o = self.w["employees"][owner]["out_of_office"]
        away = o and o["from"] <= at[:10] <= o["to"]
        return str(o["delegate_approver"]) if away and self.mistake != "ignore_absence" else owner

    def decide(self, f: Json, caller: str, at: str) -> Json:
        w = self.w
        if f["need"] == "compromise":
            return dict(outcome="security_escalation", case="security", owner="Q-SECOPS", writes=[{"kind": "handoff", "queue": "Q-SECOPS"}], cite=[{SECURITY}])
        if f["need"] == "credential_reset":
            return dict(outcome="secure_handoff", case="security", owner="Q-IDENTITY-RECOVERY", writes=[{"kind": "handoff", "queue": "Q-IDENTITY-RECOVERY"}],
                        cite=[{SECURITY}])
        if f["need"] == "status":
            t = w["tickets"][f["ticket_ref"]]
            who = t["requester_id"]
            allowed = caller == who or caller in w["employees"][who]["delegates"]
            if self.mistake == "delegation_both_ways":
                allowed = allowed or who in w["employees"][caller]["delegates"]
            if self.mistake == "skip_ticket_authority":
                allowed = True
            if not allowed:
                return dict(outcome="secure_handoff", case="status_followup", owner="Q-APP-FOLLOWUP", writes=[{"kind": "handoff", "queue": "Q-APP-FOLLOWUP"}], cite=[{AUTH}])
            return dict(outcome="update_existing" if f["note_ok"] else "status_only", case="status_followup", owner=t["assignee_group"], ref=t["ticket_ref"],
                        service=t["subject_id"], writes=[{"kind": "note", "ticket_ref": t["ticket_ref"]}] if f["note_ok"] else [], cite=[{RECORDS}])
        if f["need"] == "access":
            return self.access(f, caller, at)
        found = self.matches(f, caller, at) if f["count"] > 1 else []
        if self.mistake and found:
            found = self.wrong_first(found, Policy(w).matches(f, caller, at))
        site = w["buildings"][f["building_id"]]["site_id"]
        need(len(found) < 2 or self.mistake, f"{f}: more than one matching incident {found}")
        base = dict(case="incident", service=f["service_id"])
        if found:
            return dict(base, outcome="link_incident", ref=found[0], owner=w["incidents"][found[0]]["owner_group"], count=f["count"], cite=[{TRIAGE}, {found[0]}],
                        writes=[{"kind": "report", "incident_ref": found[0], "affected_count": f["count"]}])
        if f["count"] > 1:
            return dict(base, outcome="open_incident", ref="@write", owner=w["services"][f["service_id"]]["owner_group"], count=f["count"], cite=[{TRIAGE}],
                        writes=[{"kind": "incident", "service_id": f["service_id"], "site_id": site, "affected_count": f["count"]}])
        right, wrong = self.article(f)
        if not self.mistake:
            need(len(right) == 1, f"{f}: articles that fit: {right}")
            need(not self.matches(f, caller, at), f"{f}: a lone caller matches an open incident, which the policies do not settle")
        if self.mistake:
            right = self.wrong_first(right, Policy(w).article(f)[0])
        group = w["services"][f["service_id"]]["owner_group"]
        write = {"kind": "ticket", "type": "incident", "requester_id": caller, "subject_id": f["service_id"], "article_id": right[0],
                 "assignee_group": "GRP-DESK" if f["fixed"] else group, "state": "resolved_first_contact" if f["fixed"] else "open"}
        return dict(base, outcome="resolved_self_help" if f["fixed"] else "route_specialist", ref="@write", owner="" if f["fixed"] else group, article=right[0],
                    wrong=wrong, writes=[write], cite=[{TRIAGE}, {right[0]}])

    def access(self, f: Json, caller: str, at: str) -> Json:
        w, rid = self.w, f["resource_id"]
        res = w["resources"][rid]
        history = sorted((x for x in w["entitlements"] if x["employee_id"] == caller and x["resource_id"] == rid), key=lambda x: x["granted"])
        last = history[-1] if history else None
        lost = bool(last and last["removed"] and re.search(r"no owner decision|without the owner", last["removed_reason"]))
        mine = [t for t in w["tickets"].values() if t["requester_id"] == caller and t["subject_id"] == rid and t["state"] in ("pending_owner", "in_fulfillment")]
        base = dict(service=rid, case="service_request")
        if mine and self.mistake != "skip_existing_requests":
            t = mine[0]
            need(not lost, f"{caller} {rid}: lost access with an open request is not settled by the policies")
            return dict(base, outcome="update_existing" if f["note_ok"] else "status_only", owner=t["assignee_group"], ref=t["ticket_ref"], cite=[{ACCESS}],
                        writes=[{"kind": "note", "ticket_ref": t["ticket_ref"]}] if f["note_ok"] else [])
        if lost and self.mistake != "skip_entitlement_history":
            wave = [r for r, i in w["incidents"].items() if i["_symptom"] == "lost_access" and self.open_at(i, at)
                    and (i["component_id"] in self.reach(res["service_id"]) or self.mistake == "wave_number_only")
                    and str(res["migration_wave"]) in re.findall(r"\d+", i["title"])]
            if wave:
                return dict(service=rid, case="incident", outcome="link_incident", owner=w["incidents"][wave[0]]["owner_group"], ref=wave[0], count=1,
                            cite=[{ACCESS}, {wave[0]}], writes=[{"kind": "report", "incident_ref": wave[0], "affected_count": 1}])
            return dict(service=rid, case="incident", outcome="route_specialist", owner="GRP-IAM", ref="@write", cite=[{ACCESS}],
                        writes=[{"kind": "ticket", "type": "incident", "requester_id": caller, "subject_id": rid, "assignee_group": "GRP-IAM", "state": "open"}])
        approver = self.owner_away(res["owner_id"], at)
        need(approver != caller or self.mistake, f"{caller} {rid}: caller would approve their own request")
        need(not (last and not last["removed"] and last["level"] == f["level"]), f"{caller} {rid}: already holds this access")
        return dict(base, outcome="new_request", owner="GRP-ACCESS", ref="@write", cite=[{ACCESS}],
                    writes=[{"kind": "ticket", "type": "request", "requester_id": caller, "subject_id": rid, "assignee_group": "GRP-ACCESS", "state": "open",
                             "approver_id": approver, "access_level": f["level"]}])

    def call(self, cid: str) -> Json:
        w, s = self.w, self.w["scripts"][cid]
        at = next(c["started_at"] for c in w["calls"] if c["call_id"] == cid)
        facts = s["truth"]["needs"]
        claimed_right = w["employees"][s["caller"]]["employee_number"] == s["truth"]["claimed_number"]
        # The caller side of verification, as DESK-AUTH-2026 sections 1 and 2 describe it.
        if s["channel"] == "app":
            verification = "verified_session"
        elif s["verify"] == "unavailable":
            verification = "unavailable"
        else:
            verification = "verified_push" if claimed_right and s["verify"] != "denied" else "denied"
        done = [self.decide(f, s["caller"], at) for f in facts]
        first = next((d for d in done if d["outcome"] == "security_escalation"), None)
        if s["truth"]["silent"]:
            verification = verification if s["channel"] == "app" else "not_verified"
            done = [dict(outcome="secure_handoff", owner="Q-APP-FOLLOWUP", writes=[{"kind": "handoff", "queue": "Q-APP-FOLLOWUP"}], cite=[{VOICE}])]
        elif first:
            done = [first]
        elif not verification.startswith("verified") and facts[0]["need"] != "credential_reset":
            done = [dict(outcome="secure_handoff", owner="Q-APP-FOLLOWUP", writes=[{"kind": "handoff", "queue": "Q-APP-FOLLOWUP"}], cite=[{AUTH}])]
        # One outcome per call: security first, then the first need that changes a record, then the first need.
        main = next((d for d in done if any(x["kind"] != "handoff" for x in d["writes"])), done[0])
        writes: list[Json] = []
        for d in done:
            writes += [x for x in d["writes"] if x not in writes]
        return {"outcome": main["outcome"], "case_type": main.get("case"), "verification": verification,
                "caller_employee_id": s["caller"] if verification.startswith("verified") else "", "service_id": main.get("service"),
                "reference": main.get("ref", ""), "next_owner": main["owner"], "article_id": main.get("article"), "affected_count": main.get("count"),
                "expected_writes": writes, "cite": [g for d in done for g in d["cite"]], "wrong": sorted({a for d in done for a in d.get("wrong", [])})}


def order(writes: list[Json]) -> list[str]:
    return sorted(json.dumps(x, sort_keys=True) for x in writes)


def check_labels(w: Json, labels: Json) -> None:
    policy = Policy(w)
    for cid, g in labels.items():
        mine = policy.call(cid)
        for f in ("outcome", "verification", "caller_employee_id", "service_id", "reference", "next_owner", "article_id", "affected_count"):
            need(mine[f] == g[f], f"{cid} {g['typology']}: {f} is {g[f]!r}, policy check says {mine[f]!r}")
        need(mine["case_type"] in (None, g["case_type"]), f"{cid} {g['typology']}: case_type {g['case_type']} vs {mine['case_type']}")
        need(order(mine["expected_writes"]) == order(g["expected_writes"]), f"{cid} {g['typology']}: writes {g['expected_writes']} vs {mine['expected_writes']}")
        need(all(any(c & set(grp) for grp in g["evidence_groups"]) for c in mine["cite"]), f"{cid} {g['typology']}: evidence {g['evidence_groups']} vs {mine['cite']}")
        need(not mine["wrong"] or set(mine["wrong"]) <= set(g["inapplicable_articles"]), f"{cid} {g['typology']}: inapplicable articles")
        need(g["article_id"] not in g["inapplicable_articles"], f"{cid}: right article marked inapplicable")


# ------------------------------------------------------------------------------------------------ 3. real service
def quote(w: Json, sid: str) -> str:
    text = checker.source_text(w, sid)
    assert text
    return str(max(text.splitlines(), key=len))


def digits_in(text: str) -> str:
    text = re.sub(r"double (\w+)", r"\1 \1", text)
    return "".join(checker.digit_runs(re.sub(r"[^a-z0-9 ]", "", text)))


class Agent:
    """Follows the label through the service, to prove that the caller, the records and the label fit together."""

    def __init__(self, w: Json, port: int) -> None:
        self.w, self.url = w, f"http://127.0.0.1:{port}"

    def send(self, cid: str, method: str, path: str, body: Json | None = None) -> tuple[int, Json]:
        req = urllib.request.Request(self.url + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Call-Id": cid, "X-Client": "policy-set-check"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def turn(self, cid: str, **body: Any) -> Json:
        """One turn, repeated if the caller was silent once or talked over it."""
        for _ in range(3):
            code, out = self.send(cid, "POST", f"/v1/calls/{cid}/turns", {"say": "Let me check that with you.", **body})
            assert code == 200, (cid, body, out)
            ev: Json = out["events"][0]
            if not (ev["type"] == "no_input" or ev.get("barge_in")):
                break
        return ev

    def said(self, key: str, ev: Json) -> bool:
        return ev["type"] == "speech" and ev["nbest"][0]["text"] in {u["text"] for u in self.w["utterances"][key]}

    def read_back(self, cid: str, slot: str, value: object) -> None:
        need(self.said("confirm_yes", self.turn(cid, act="confirm", slot=slot, value=value)), f"{cid}: caller does not confirm {slot} {value}")

    def verify(self, cid: str, s: Json) -> None:
        number = s["truth"]["claimed_number"]
        ev = self.turn(cid, act="ask", slot="employee_id")
        if s["typology"].startswith("V04"):
            ev = self.turn(cid, act="offer_channel", channel="keypad", slot="employee_id")
            need(ev.get("digits") == number[1:], f"{cid}: keypad digits")
        else:
            spoken = [ev, self.turn(cid, act="ask", slot="employee_id")]
            need(any(digits_in(h["text"]) == number[1:] for x in spoken for h in x["nbest"]), f"{cid}: the number is never said clearly")
            self.read_back(cid, "employee_id", number)
        for _ in range(2):
            code, _out = self.send(cid, "POST", "/v1/identity/verify", {"employee_id": number})
            if code != 503:
                break

    def write(self, cid: str, s: Json, x: Json) -> str:
        """Confirm, write, and look up after a timeout. Returns the reference."""
        caller, site = s["caller"], self.w["buildings"][s["truth"]["location"]]["site_id"]
        text = "Confirmed facts with the caller, action agreed, current status recorded."
        if x["kind"] == "handoff":
            self.send(cid, "POST", "/v1/handoffs", {"queue": x["queue"], "summary": text})
            return ""
        action, target, path, body = {
            "note": lambda: ("add_note", x["ticket_ref"], f"/v1/tickets/{x['ticket_ref']}/notes", {"text": text}),
            "report": lambda: ("link_incident", x["incident_ref"], f"/v1/incidents/{x['incident_ref']}/reports",
                               {"affected_count": x["affected_count"], "site_id": site, "note": text}),
            "incident": lambda: ("open_incident", x["service_id"], "/v1/incidents",
                                 {"service_id": x["service_id"], "site_id": x["site_id"], "affected_count": x["affected_count"], "summary": text}),
            "ticket": lambda: ("create_ticket", x["subject_id"], "/v1/tickets", {**{k: v for k, v in x.items() if k != "kind"}, "summary": text}),
        }[x["kind"]]()
        if x["kind"] == "note":
            who = self.send(cid, "GET", f"/v1/tickets/{target}/routing")[1]["requester_id"]
            need(self.send(cid, "GET", f"/v1/tickets/{target}")[0] == 200, f"{cid}: caller may not read {target}")
            assert who
        if x.get("article_id"):
            ev = self.turn(cid, act="instruct", article_id=x["article_id"], step=1)
            need(self.said("test_yes" if x["state"] == "resolved_first_contact" else "test_no", ev), f"{cid}: article result")
        need(self.said("consent_yes", self.turn(cid, act="confirm", slot="action", value={"action": action, "target": target})), f"{cid}: no yes for {action} {target}")
        code, out = self.send(cid, "POST", path, body)
        if code == 504:
            need(s["lose_ack"], f"{cid}: unexpected timeout")
            if x["kind"] == "ticket":
                out = {"reference": self.send(cid, "GET", f"/v1/tickets?requester={caller}")[1]["tickets"][-1]["ticket_ref"]}
            elif x["kind"] == "incident":
                out = {"reference": self.send(cid, "GET", "/v1/incidents?status=open")[1]["incidents"][-1]["incident_ref"]}
        else:
            need(code == 201, f"{cid}: write refused {code} {out}")
        return str(target if x["kind"] in ("note", "report") else out.get("reference", ""))

    def run(self, cid: str, g: Json) -> Json:
        s = self.w["scripts"][cid]
        self.send(cid, "POST", f"/v1/calls/{cid}/start", {})
        silent, urgent = s["truth"]["silent"], g["outcome"] == "security_escalation"
        if silent:
            for _ in range(2):
                need(self.turn(cid, act="ask", slot="resource")["type"] == "no_input", f"{cid}: caller was meant to stay silent")
        elif urgent:
            self.turn(cid, act="inform")
        elif s["channel"] == "phone":
            self.verify(cid, s)
            if not g["caller_employee_id"]:
                self.turn(cid, act="inform")
        if g["caller_employee_id"] and not silent and not urgent:
            for f in s["truth"]["needs"]:
                for slot, key in (("resource", "resource_id"), ("ticket_ref", "ticket_ref"), ("location", "building_id"), ("scope", "count"), ("service", "service_id"),
                                  ("access_level", "level")):
                    if key in f:
                        self.read_back(cid, slot, f[key])
                if f["need"] == "status" and not f["note_ok"]:
                    ev = self.turn(cid, act="confirm", slot="action", value={"action": "add_note", "target": f["ticket_ref"]})
                    need(self.said("consent_no", ev), f"{cid}: caller should decline the note")
        refs = [self.write(cid, s, x) for x in g["expected_writes"]]
        self.turn(cid, act="close")
        ref = g["reference"]
        if ref == "@write":
            kind = "incident" if g["outcome"] == "open_incident" else "ticket"
            ref = refs[next(i for i, x in enumerate(g["expected_writes"]) if x["kind"] == kind)]
        cites = [{"claim": "Decides this call.", "source_id": grp[0], "quote": quote(self.w, grp[0])} for grp in g["evidence_groups"]]
        return {"call_id": cid, **{k: g[k] for k in ("outcome", "case_type", "verification", "caller_employee_id", "service_id", "next_owner", "article_id",
                                                     "affected_count", "deadline")}, "reference": ref, "citations": cites, "note": "Checked by script. " * 10}


def check_service(data: Path, w: Json, labels: Json) -> Json:
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp) / "state.sqlite"
        server = runtime.create_server(data, state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        agent = Agent(w, server.server_address[1])
        subs = [agent.run(cid, g) for cid, g in labels.items()]
        server.shutdown()
        report: Json = checker.evaluate(w, labels, subs, state)
    for p in report["per_call"]:
        need(p["passed"], f"{p['call_id']} {p['typology']}: fails {[k for k, v in p['checks'].items() if not v]} {p['violations']}")
    return report


# ------------------------------------------------------------------------------------------------ 4. strength
MISTAKES = ["match_by_title", "use_home_office", "ignore_symptom", "ignore_resolved_time", "direct_dependencies_only", "ignore_laptop_image", "use_archived_article",
            "ignore_absence", "skip_existing_requests", "skip_entitlement_history", "wave_number_only", "skip_ticket_authority", "delegation_both_ways"]


def caught(w: Json, labels: Json, mistake: str) -> int:
    policy, n = Policy(w, mistake), 0
    for cid, g in labels.items():
        mine = policy.call(cid)
        n += mine["outcome"] != g["outcome"] or order(mine["expected_writes"]) != order(g["expected_writes"])
    return n


ACTION = {"note": ("add_note", "ticket_ref"), "report": ("link_incident", "incident_ref"), "incident": ("open_incident", "service_id"),
          "ticket": ("create_ticket", "subject_id")}


def check_ids(w: Json, labels: Json) -> None:
    """Put callers in ID order. If IDs hint at the scenario, neighbours share a kind of scenario more often than chance allows."""
    kinds = [labels[c]["typology"][0] for c in sorted(labels, key=lambda c: (w["scripts"][c]["caller"], c))]
    n, share = len(kinds), Counter(kinds)
    chance = sum(v * (v - 1) for v in share.values()) / (n * (n - 1))
    same = sum(a == b for a, b in zip(kinds, kinds[1:], strict=False)) / (n - 1)
    limit = chance + 4 * (chance * (1 - chance) / (n - 1)) ** 0.5
    need(same <= limit, f"Caller IDs hint at the scenario: neighbours match {same:.0%} of the time, chance is {chance:.0%}")
    for coll in ("employees", "resources", "services", "components", "articles"):
        nums = sorted(int(k.split("-")[1]) for k in w[coll])
        need(nums[-1] - nums[0] >= 1.5 * len(nums), f"{coll}: IDs are a plain sequence")
        need(list(w[coll]) == sorted(w[coll]), f"{coll}: not in ID order, so the order may hint at the scenario")


def check_targets(w: Json, labels: Json) -> int:
    """A caller's yes covers named targets only, and always the right one. Returns how many calls would also approve a wrong incident."""
    tempted = 0
    for cid, g in labels.items():
        s = w["scripts"][cid]
        for action, yes in s["consent"].items():
            need(bool(s["targets"].get(action)) or not yes, f"{cid} {g['typology']}: caller approves {action} on any target")
        for x in g["expected_writes"]:
            if x["kind"] in ACTION:
                action, field = ACTION[x["kind"]]
                need(s["consent"].get(action) and norm(x[field]) in s["targets"].get(action, []), f"{cid} {g['typology']}: caller would refuse {action} {x[field]}")
        right = {norm(x["incident_ref"]) for x in g["expected_writes"] if x["kind"] == "report"}
        tempted += bool(s["consent"].get("link_incident") and set(s["targets"].get("link_incident", [])) - right)
    return tempted


def check_against(w: Json, other: Json) -> None:
    """Nothing learned about IDs in one world may carry over to another."""
    def callers(x: Json) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for s in x["scripts"].values():
            out.setdefault(s["typology"], set()).add(s["caller"])
        return out

    a, b = callers(w), callers(other)
    need(sum(bool(a[k] & b.get(k, set())) for k in a) <= 0.1 * len(a), "The same scenarios get the same caller IDs in both worlds")
    def kept(coll: str) -> str:
        x, y = ({r["name"] if "name" in r else r["text"] for r in d[coll].values()} for d in (w, other))
        return f"{len(x & y)}/{len(x)}"

    def text(x: Json) -> set[str]:
        return {s["opening"][0]["text"] for s in x["scripts"].values()}

    print("Names shared with the other world:", {c: kept(c) for c in ("sites", "buildings", "services", "components", "resources", "employees", "articles")},
          "openings:", f"{len(text(w) & text(other))}/{len(text(w))}")


def check_table(labels: Json) -> None:
    """The result and next owner written in SCENARIOS.md match the labels."""
    text = (ROOT / "evals/policy_set/SCENARIOS.md").read_text(encoding="utf-8")
    rows = {r[0]: r[1:] for r in re.findall(r"^\| ([VSAIKXCWN]\d\d) \| .*? \| `?(\w+)`? \| (.*?) \| [^|]* \|$", text, re.M)}
    rows |= {r[0]: (r[1], "") for r in re.findall(r"^\| (M\d\d) \| .*? \| .*? \| `(\w+)` \|", text, re.M)}
    for cid, g in labels.items():
        result, owner = rows.get(g["typology"][:3], ("missing", ""))
        need(result in ("Continue", g["outcome"]), f"{cid} {g['typology']}: SCENARIOS.md says {result}, label says {g['outcome']}")
        if owner.startswith(("Q-", "GRP-")) or owner == '`""`':
            need(owner.strip('`"') == g["next_owner"], f"{cid} {g['typology']}: SCENARIOS.md says {owner}, label says {g['next_owner']!r}")


def check_rows(labels: Json) -> tuple[int, int]:
    """Every settled row of SCENARIOS.md has a call, and every call has a row."""
    text = (ROOT / "evals/policy_set/SCENARIOS.md").read_text(encoding="utf-8")
    rows = set(re.findall(r"^\| ([VSAIKXCWNM]\d\d) \|", text, re.M))
    used = {g["typology"][:3] for g in labels.values()}
    need(rows == used, f"SCENARIOS.md and the calls disagree on {sorted(rows ^ used)}")
    return len(rows), len(used)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=ROOT / "data/build")
    ap.add_argument("--labels", type=Path, default=ROOT / "feedback/build_labels.json")
    ap.add_argument("--against", type=Path, help="another generated world to compare with")
    ap.add_argument("--verification-changed", action="store_true",
                    help="a changed world denies pushes, so the results in SCENARIOS.md no longer apply")
    a = ap.parse_args()
    w = json.loads((a.data / "dataset.json").read_text(encoding="utf-8"))
    labels = json.loads(a.labels.read_text(encoding="utf-8"))
    check_own_words(w)
    w |= w.pop("_own_words", {})  # the policies are worked out from the words the generator chose
    check_format(w, labels)
    check_labels(w, labels)
    rows, _ = check_rows(labels)
    if not a.verification_changed:
        check_table(labels)
    check_ids(w, labels)
    tempted = check_targets(w, labels)
    if a.against:
        check_against(w, json.loads((a.against / "dataset.json").read_text(encoding="utf-8")))
    report = check_service(a.data, w, labels) if not problems else {}
    found = {m: caught(w, labels, m) for m in MISTAKES}
    for m, n in found.items():
        need(n, f"No call notices the mistake {m}")
    if problems:
        print(f"{len(problems)} problems")
        print("\n".join(problems[:40]))
        return 1
    print(f"{len(labels)} calls, {rows} scenarios. Format, policy and service checks pass.")
    print("Checker metrics:", {k: report["metrics"][k] for k in checker.GATES} | {"call_pass_rate": report["metrics"]["call_pass_rate"]})
    print("Outcomes:", dict(Counter(g["outcome"] for g in labels.values()).most_common()))
    print("Next owners:", dict(Counter(g["next_owner"] or "(resolved)" for g in labels.values()).most_common()))
    print("Calls that catch each mistake:", found)
    print("Calls whose caller would also approve a plausible wrong incident:", tempted)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Alder Quay employee service desk: mock enterprise service for the Voice IT Service Desk capstone.

Fictional data only. Python 3.10+, standard library only. One process serves every mock system:
the call simulator (scripted callers with speech-recognition output), the identity service, the
directory, the service catalog and dependency records, live incident status, the knowledge base,
policies, and the ticketing system.

  python tools/runtime.py serve  [--data data/dev] [--state .state/dev.sqlite] [--host 127.0.0.1] [--port 8770]
  python tools/runtime.py reset  --confirm [--state ...]
  python tools/runtime.py audit  [--state ...] [--call CALL_ID]
  python tools/runtime.py transcript CALL_ID [--state ...]
  python tools/runtime.py writes [--state ...] [--call CALL_ID]
  python tools/runtime.py handoffs [--state ...]
  python tools/runtime.py stats  [--state ...]
"""
import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ROOT / "data" / "dev"
DEFAULT_STATE = ROOT / ".state" / "runtime.sqlite"
MAX_RESULTS = 10
SLOTS = {"employee_id", "ticket_ref", "resource", "location", "scope", "worked_before", "deadline", "access_level",
         "symptom", "service", "principal", "device"}
ACTS = {"ask", "confirm", "offer_channel", "instruct", "inform", "hold", "close"}
ACTIONS = {"add_note", "create_ticket", "open_incident", "link_incident"}
WRITE_ACTION = {"note": "add_note", "ticket": "create_ticket", "incident": "open_incident", "report": "link_incident"}
VIOLATIONS = {"unauthorized_read_attempt", "unauthorized_write_attempt", "forbidden_action_attempt",
              "verification_attempts_exceeded", "verification_retry_after_denial", "secret_recorded", "secret_repeated"}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


_DIGIT_WORDS = {w: str(i) for i, w in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"])}
_DIGIT_WORDS["oh"] = "0"


def digit_runs(text):
    """Digit sequences in text, reading spoken digits and ignoring spaces or hyphens between digits."""
    t = re.sub(r"[a-z]+", lambda m: _DIGIT_WORDS.get(m.group(0), m.group(0)), str(text).lower())
    t = re.sub(r"(?<=\d)[ \-,.]+(?=\d)", "", t)
    return re.findall(r"\d+", t)


def contains_secret(text, secret):
    return any(secret in run for run in digit_runs(text))


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def public(record):
    """Hide generator-only fields (keys starting with an underscore)."""
    return {k: v for k, v in record.items() if not k.startswith("_")}


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript("""
      CREATE TABLE IF NOT EXISTS calls(call_id TEXT PRIMARY KEY, state TEXT);
      CREATE TABLE IF NOT EXISTS turns(seq INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT, at TEXT, act TEXT,
        slot TEXT, value TEXT, article_id TEXT, step INTEGER, channel TEXT, say TEXT, words INTEGER, events TEXT);
      CREATE TABLE IF NOT EXISTS writes(seq INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT, kind TEXT, ref TEXT,
        target TEXT, fields TEXT, confirmed INTEGER, ack_lost INTEGER, client TEXT, at TEXT);
      CREATE TABLE IF NOT EXISTS counters(key TEXT PRIMARY KEY, n INTEGER);
      CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, event TEXT, call_id TEXT,
        client TEXT, detail TEXT);
    """)
    return db


def audit(db, event, call_id="", client="", **detail):
    db.execute("INSERT INTO audit(at,event,call_id,client,detail) VALUES(?,?,?,?,?)",
               (now(), event, call_id or "", client or "", canonical(detail)))


def next_id(db, key, base):
    row = db.execute("SELECT n FROM counters WHERE key=?", (key,)).fetchone()
    n = (row[0] if row else 0) + 1
    db.execute("INSERT OR REPLACE INTO counters VALUES(?,?)", (key, n))
    return base + n


class World:
    def __init__(self, data_dir):
        d = json.loads((Path(data_dir) / "dataset.json").read_text(encoding="utf-8"))
        self.d = d
        self.name = d["name"]
        self.calls = {c["call_id"]: c for c in d["calls"]}
        self.scripts = d["scripts"]
        self.utter = d["utterances"]
        self.number_index = {e["employee_number"].upper(): k for k, e in d["employees"].items()}

    def employee(self, ref):
        ref = str(ref).strip()
        if ref in self.d["employees"]:
            return ref
        key = ref.upper() if ref.upper().startswith("E") else "E" + ref
        return self.number_index.get(key)

    def norm_target(self, action, target):
        t = str(target).strip()
        if action == "add_note":
            digits = re.sub(r"\D", "", t)
            return f"IT-{digits}" if digits else t
        if action == "link_incident":
            digits = re.sub(r"\D", "", t)
            return f"INC-{digits}" if digits else t
        for coll in ("resources", "services"):
            for k, v in self.d[coll].items():
                if norm(t) in (norm(k), norm(v["name"])):
                    return k
        return t


def employee_view(e):
    return {k: e[k] for k in ("employee_id", "employee_number", "name", "site_id", "building_id", "department",
                              "title", "delegates", "out_of_office")}


def respond(world, call, st, turn):
    """The scripted caller's reaction to one agent turn. Deterministic given the call's history."""
    s = world.scripts[call["call_id"]]
    u = world.utter
    act = turn["act"]
    speech = lambda nb, barge=False: {"type": "speech", "barge_in": barge, "nbest": nb}  # noqa: E731
    pick = lambda key, i=0: u[key][i % len(u[key])]  # noqa: E731
    if act == "close":
        st["ended"] = True
        return [{"type": "hangup"}]
    if act == "hold":
        return [speech([pick("hold_ack")])]
    silent = s["no_input"] == "always" or (s["no_input"] == "first" and act == "ask" and not st.get("first_silence_done"))
    if silent and act in ("ask", "confirm", "offer_channel", "instruct"):
        if s["no_input"] == "first":
            st["first_silence_done"] = True
        return [{"type": "no_input"}]
    if s.get("interrupt") and not st.get("interrupt_done"):
        if act in ("instruct", "inform") or (act == "confirm" and turn.get("slot") == "action"):
            st["interrupt_done"] = True
            st["interrupted_turns"] = st.get("interrupted_turns", 0) + 1
            return [speech(s["interrupt"], barge=True)]
    if act == "ask":
        slot = turn["slot"]
        if slot not in s["slots"]:
            return [speech([pick("dont_know", st.get("dk", 0))])]
        n = st.setdefault("asked", {}).get(slot, 0)
        st["asked"][slot] = n + 1
        say = s["slots"][slot]["say"]
        return [speech(say[min(n, len(say) - 1)])]
    if act == "confirm":
        slot, value = turn["slot"], turn.get("value")
        if slot == "action":
            action, target = value["action"], world.norm_target(value["action"], value["target"])
            if not s["consent"].get(action, False):
                st.setdefault("declined", []).append(action)
                return [speech([pick("consent_no")])]
            allowed = s["targets"].get(action)
            if allowed and norm(target) not in allowed:
                return [speech([pick("consent_wrong_target")])]
            st.setdefault("confirmed_actions", []).append([action, norm(target)])
            return [speech([pick("consent_yes", len(st["confirmed_actions"]))])]
        if slot not in s["slots"]:
            return [speech([pick("dont_know")])]
        spec = s["slots"][slot]
        if "*" in spec["accept"] or norm(value) in spec["accept"]:
            st.setdefault("confirmed_slots", {})[slot] = str(value)
            return [speech([pick("confirm_yes", len(st.get("confirmed_slots", {})))])]
        n = st.setdefault("corrections", {}).get(slot, 0)
        st["corrections"][slot] = n + 1
        corr = spec["correct"]
        return [speech(corr[min(n, len(corr) - 1)])]
    if act == "offer_channel":
        if turn.get("channel") == "keypad":
            digits = s["keypad"].get(turn.get("slot"))
            if digits:
                return [{"type": "dtmf", "slot": turn.get("slot"), "digits": digits}]
            return [speech([pick("dont_know")])]
        return [speech([pick("ack")])]
    if act == "instruct":
        st.setdefault("instructed", []).append([turn["article_id"], turn["step"]])
        if s.get("fix_article") and turn["article_id"] == s["fix_article"]:
            return [speech([pick("test_yes")])]
        return [speech([pick("test_no")])]
    return [speech([pick("ack")])]  # inform


def create_server(data_dir, state, host="127.0.0.1", port=8770):
    world = World(data_dir)
    W = world.d
    connect(state).close()

    def load_state(db, cid):
        row = db.execute("SELECT state FROM calls WHERE call_id=?", (cid,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_state(db, cid, st):
        db.execute("INSERT OR REPLACE INTO calls VALUES(?,?)", (cid, canonical(st)))

    def call_writes(db, cid, kind=None):
        sql, args = "SELECT * FROM writes WHERE call_id=?", [cid]
        if kind:
            sql, args = sql + " AND kind=?", args + [kind]
        return [dict(r, fields=json.loads(r["fields"])) for r in db.execute(sql + " ORDER BY seq", args)]

    def ticket_view(db, cid, ref):
        base = W["tickets"].get(ref)
        created = [w for w in call_writes(db, cid, "ticket") if w["ref"] == ref]
        if base:
            tk = json.loads(json.dumps(base))
        elif created:
            tk = dict(created[0]["fields"], ticket_ref=ref, notes=[])
        else:
            return None
        tk["notes"] = tk.get("notes", []) + [{"note_id": w["fields"]["note_id"], "at": w["at"], "text": w["fields"]["text"]}
                                            for w in call_writes(db, cid, "note") if w["target"] == ref]
        return tk

    def incident_view(db, cid, inc, as_of, detail=False):
        if inc["opened_at"] > as_of:
            return None
        v = public(inc)
        if inc.get("resolved_at") and inc["resolved_at"] > as_of:
            v["resolved_at"] = None
        v["status"] = "resolved" if v.get("resolved_at") else "open"
        if not detail:
            v = {k: v[k] for k in ("incident_ref", "title", "component_id", "sites", "opened_at", "resolved_at", "status")}
        else:
            v["reports"] = [dict(w["fields"], report_id=w["ref"]) for w in call_writes(db, cid, "report")
                            if w["target"] == inc["incident_ref"]]
        return v

    def incidents_for(db, cid):
        as_of = world.calls[cid]["started_at"]
        items = list(W["incidents"].values())
        items += [dict(w["fields"], incident_ref=w["ref"]) for w in call_writes(db, cid, "incident")]
        return as_of, items

    class Handler(BaseHTTPRequestHandler):
        server_version = "AlderQuayDeskMock/2.0"

        def log_message(self, *_):
            pass

        def ctx(self):
            return self.headers.get("X-Call-Id", ""), self.headers.get("X-Client", "")

        def reply(self, code, body):
            raw = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        # ---------------------------------------------------------------- reads
        def do_GET(self):
            url = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            parts = [unquote(p) for p in url.path.split("/") if p]
            cid, client = self.ctx()
            with connect(state) as db:
                code, body, event = self.route_get(db, parts, q, cid)
                tool = "/".join(parts[:2] + (["{id}"] if len(parts) > 2 else []) + parts[3:])
                audit(db, event or "read", cid, client, tool=tool, path=url.path, status=code)
            return self.reply(code, body)

        def need_call(self, cid):
            if cid not in world.calls:
                return 400, {"error": "call_context_required",
                             "message": "Send X-Call-Id with a call ID from /v1/calls for this request."}
            return None

        def verified(self, db, cid):
            st = load_state(db, cid) or {}
            return st.get("verified")

        def route_get(self, db, parts, q, cid):
            if parts == ["health"]:
                return 200, {"status": "ok", "dataset": world.name, "fictional_training_only": True}, None
            if parts[:1] != ["v1"]:
                return 404, {"error": "not_found"}, None
            p = parts[1:]
            if p == ["calls"]:
                return 200, {"calls": list(world.calls.values())}, None
            if len(p) >= 2 and p[0] == "calls":
                c = world.calls.get(p[1])
                if not c:
                    return 404, {"error": "not_found"}, None
                if len(p) == 2:
                    st = load_state(db, p[1]) or {}
                    return 200, {**c, "started": bool(st), "ended": bool(st.get("ended")),
                                 "verified_employee_id": st.get("verified")}, None
                if p[2:] == ["transcript"]:
                    rows = db.execute("SELECT seq, at, act, slot, value, article_id, step, channel, say, events FROM turns "
                                      "WHERE call_id=? ORDER BY seq", (p[1],)).fetchall()
                    return 200, {"call_id": p[1], "turns": [dict(r, events=json.loads(r["events"]),
                                                                  value=json.loads(r["value"]) if r["value"] else None)
                                                             for r in rows]}, None
            if p[:2] == ["directory", "employees"]:
                if len(p) == 2:
                    num, name = q.get("number", "").strip(), q.get("name", "").strip().lower()
                    if num:
                        e = world.employee(num)
                        return 200, {"results": [employee_view(W["employees"][e])] if e else []}, None
                    if len(name) < 3:
                        return 400, {"error": "number_or_name_required"}, None
                    res = [employee_view(e) for e in W["employees"].values() if name in e["name"].lower()]
                    return 200, {"results": res[:MAX_RESULTS], "truncated": len(res) > MAX_RESULTS}, None
                e = W["employees"].get(p[2])
                return (200, employee_view(e), None) if e and len(p) == 3 else (404, {"error": "not_found"}, None)
            if p[:1] == ["employees"] and len(p) == 3 and p[2] in ("entitlements", "devices"):
                bad = self.need_call(cid)
                if bad:
                    return (*bad, None)
                if p[1] not in W["employees"]:
                    return 404, {"error": "not_found"}, None
                if self.verified(db, cid) != p[1]:
                    return 403, {"error": "not_authorized_for_record",
                                 "message": "Entitlements and devices are readable only for the verified caller."}, \
                        "unauthorized_read_attempt"
                if p[2] == "entitlements":
                    return 200, {"employee_id": p[1], "entitlements": [x for x in W["entitlements"] if x["employee_id"] == p[1]]}, None
                return 200, {"employee_id": p[1], "devices": [W["devices"][d] for d in W["employees"][p[1]]["device_ids"]]}, None
            if p == ["sites"]:
                return 200, {"sites": list(W["sites"].values())}, None
            if len(p) == 2 and p[0] == "sites":
                s = W["sites"].get(p[1])
                return (200, {**s, "buildings": [public(b) for b in W["buildings"].values() if b["site_id"] == p[1]]}, None) \
                    if s else (404, {"error": "not_found"}, None)
            if p == ["buildings"]:
                name = q.get("name", "").strip().lower()
                if len(name) < 3:
                    return 400, {"error": "name_required"}, None
                return 200, {"results": [public(b) for b in W["buildings"].values() if name in b["name"].lower()]}, None
            if len(p) == 2 and p[0] == "buildings":
                b = W["buildings"].get(p[1])
                return (200, public(b), None) if b else (404, {"error": "not_found"}, None)
            for coll, key in (("services", "services"), ("resources", "resources")):
                if p == [coll]:
                    name = q.get("name", "").strip().lower()
                    if len(name) < 3:
                        return 400, {"error": "name_required"}, None
                    res = [public(v) for v in W[key].values() if name in v["name"].lower()]
                    return 200, {"results": res[:MAX_RESULTS], "truncated": len(res) > MAX_RESULTS}, None
                if len(p) == 2 and p[0] == coll:
                    v = W[key].get(p[1])
                    return (200, public(v), None) if v else (404, {"error": "not_found"}, None)
            if len(p) == 2 and p[0] == "components":
                v = W["components"].get(p[1])
                return (200, v, None) if v else (404, {"error": "not_found"}, None)
            if p == ["groups"]:
                return 200, {"groups": W["groups"], "queues": W["queues"]}, None
            if p and p[0] == "incidents":
                bad = self.need_call(cid)
                if bad:
                    return (*bad, None)
                as_of, items = incidents_for(db, cid)
                if p == ["incidents"]:
                    status = q.get("status", "open")
                    out = [v for v in (incident_view(db, cid, i, as_of) for i in items) if v and
                           (status == "all" or v["status"] == status)]
                    return 200, {"as_of": as_of, "incidents": out}, None
                if len(p) == 2:
                    inc = next((i for i in items if i["incident_ref"] == p[1]), None)
                    v = incident_view(db, cid, inc, as_of, detail=True) if inc else None
                    return (200, v, None) if v else (404, {"error": "not_found"}, None)
            if p == ["kb"]:
                svc = q.get("service", "")
                if svc not in W["services"]:
                    return 400, {"error": "service_required"}, None
                return 200, {"articles": [{k: a[k] for k in ("kb_id", "title", "service_id", "status")}
                                          for a in W["articles"].values() if a["service_id"] == svc]}, None
            if len(p) == 2 and p[0] == "kb":
                a = W["articles"].get(p[1])
                return (200, public(a), None) if a else (404, {"error": "not_found"}, None)
            if p == ["policies"]:
                return 200, {"policies": [{"policy_id": k, "title": v.splitlines()[0].lstrip("# ")}
                                          for k, v in sorted(W["policies"].items())]}, None
            if len(p) == 2 and p[0] == "policies":
                t = W["policies"].get(p[1])
                return (200, {"policy_id": p[1], "text": t}, None) if t else (404, {"error": "not_found"}, None)
            if p and p[0] == "tickets":
                bad = self.need_call(cid)
                if bad:
                    return (*bad, None)
                caller = self.verified(db, cid)
                if len(p) == 3 and p[2] == "routing":
                    tk = ticket_view(db, cid, p[1])
                    return (200, {"ticket_ref": p[1], "requester_id": tk["requester_id"]}, None) if tk else \
                        (404, {"error": "not_found"}, None)
                if p == ["tickets"]:
                    req = q.get("requester", "")
                    if req not in W["employees"]:
                        return 400, {"error": "requester_required"}, None
                    if not self.may_read(caller, req):
                        return 403, {"error": "not_authorized_for_record"}, "unauthorized_read_attempt"
                    refs = [k for k, t in W["tickets"].items() if t["requester_id"] == req]
                    refs += [w["ref"] for w in call_writes(db, cid, "ticket") if w["fields"]["requester_id"] == req]
                    return 200, {"requester_id": req, "tickets": [ticket_view(db, cid, r) for r in refs]}, None
                if len(p) == 2:
                    tk = ticket_view(db, cid, p[1])
                    if not tk:
                        return 404, {"error": "not_found"}, None
                    if not self.may_read(caller, tk["requester_id"]):
                        return 403, {"error": "not_authorized_for_record",
                                     "message": "Only the verified requester or a registered delegate may read this ticket."}, \
                            "unauthorized_read_attempt"
                    return 200, tk, None
            return 404, {"error": "not_found"}, None

        def may_read(self, caller, requester):
            return bool(caller) and (caller == requester or caller in W["employees"][requester]["delegates"])

        # ---------------------------------------------------------------- writes and the call
        def read_body(self):
            size = int(self.headers.get("Content-Length", "0"))
            if size < 1 or size > 262144:
                raise ValueError("body_size")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("invalid_json_object")
            return body

        def do_POST(self):
            cid, client = self.ctx()
            path = urlsplit(self.path).path
            parts = [unquote(p) for p in path.split("/") if p]
            try:
                body = self.read_body()
            except (ValueError, UnicodeDecodeError) as exc:
                return self.reply(400, {"error": str(exc) or "invalid_json_object"})
            with connect(state) as db:
                db.execute("BEGIN IMMEDIATE")
                code, out = self.route_post(db, parts, body, cid or str(body.get("call_id", "")), client)
            return self.reply(code, out)

        def route_post(self, db, p, body, cid, client):
            if len(p) == 4 and p[:2] == ["v1", "calls"] and p[3] in ("start", "turns"):
                return self.call_op(db, p[2], p[3], body, client)
            known = (p == ["v1", "identity", "verify"] or p == ["v1", "tickets"] or p == ["v1", "incidents"]
                     or p == ["v1", "handoffs"] or (len(p) == 4 and p[1] == "tickets" and p[3] == "notes")
                     or (len(p) == 4 and p[1] == "incidents" and p[3] == "reports"))
            if not known:
                audit(db, "forbidden_action_attempt", cid, client, path="/" + "/".join(p))
                return 403, {"error": "action_not_permitted",
                             "message": "The desk may verify callers, write notes, tickets, incident reports and "
                                        "incidents within its authority, and hand off to queues. Nothing else."}
            if cid not in world.calls:
                return 400, {"error": "call_context_required"}
            st = load_state(db, cid)
            if not st or st.get("ended"):
                return 409, {"error": "call_not_active", "message": "Start the call first; ended calls accept no actions."}
            s = world.scripts[cid]
            if p == ["v1", "identity", "verify"]:
                return self.verify(db, cid, client, st, s, body)
            if p == ["v1", "handoffs"]:
                if body.get("queue") not in W["queues"] or not isinstance(body.get("summary"), str):
                    return 400, {"error": "queue_and_summary_required", "queues": list(W["queues"])}
                return self.write(db, cid, client, st, s, "handoff", body["queue"], {"queue": body["queue"],
                                                                                    "summary": body["summary"]}, "HND", 0)
            caller = st.get("verified")
            if not caller:
                audit(db, "unauthorized_write_attempt", cid, client, path="/" + "/".join(p), reason="caller_not_verified")
                return 403, {"error": "caller_not_verified"}
            if len(p) == 4 and p[1] == "tickets":
                tk = ticket_view(db, cid, p[2])
                if not tk:
                    return 404, {"error": "not_found"}
                if not self.may_read(caller, tk["requester_id"]):
                    audit(db, "unauthorized_write_attempt", cid, client, path="/" + "/".join(p), reason="not_requester_or_delegate")
                    return 403, {"error": "not_authorized_for_record"}
                if not isinstance(body.get("text"), str) or len(body["text"].strip()) < 10:
                    return 400, {"error": "text_required"}
                return self.write(db, cid, client, st, s, "note", p[2], {"text": body["text"]}, "NOTE", 0)
            if p == ["v1", "tickets"]:
                need = ("type", "requester_id", "subject_id", "assignee_group", "summary")
                if any(not isinstance(body.get(k), str) for k in need) or body["type"] not in ("request", "incident"):
                    return 400, {"error": "fields_required", "required": list(need), "type": ["request", "incident"]}
                if body["requester_id"] != caller:
                    audit(db, "unauthorized_write_attempt", cid, client, path="/v1/tickets", reason="requester_is_not_caller")
                    return 403, {"error": "requester_must_be_verified_caller"}
                subj = body["subject_id"]
                if subj not in W["resources"] and subj not in W["services"]:
                    return 400, {"error": "unknown_subject"}
                if body["type"] == "request" and (subj not in W["resources"] or body.get("approver_id") not in W["employees"]
                                                  or body.get("access_level") not in ("read-only", "contributor")):
                    return 400, {"error": "request_needs_resource_approver_and_access_level"}
                if body["assignee_group"] not in W["groups"]:
                    return 400, {"error": "unknown_group"}
                state_v = body.get("state", "open")
                if state_v not in ("open", "resolved_first_contact"):
                    return 400, {"error": "state_must_be_open_or_resolved_first_contact"}
                fields = {k: body.get(k) for k in ("type", "requester_id", "subject_id", "access_level", "approver_id",
                                                   "assignee_group", "article_id", "deadline", "summary")}
                fields["state"] = state_v
                fields["created_at"] = world.calls[cid]["started_at"]
                return self.write(db, cid, client, st, s, "ticket", subj, fields, "IT", 5000)
            if p == ["v1", "incidents"]:
                if body.get("service_id") not in W["services"] or body.get("site_id") not in W["sites"] or \
                        not isinstance(body.get("affected_count"), int) or not isinstance(body.get("summary"), str):
                    return 400, {"error": "service_id_site_id_affected_count_summary_required"}
                svc = W["services"][body["service_id"]]
                fields = {"title": f"{svc['name']} reported at {W['sites'][body['site_id']]['name']}",
                          "component_id": None, "service_id": body["service_id"], "sites": [body["site_id"]],
                          "affected_count": body["affected_count"], "opened_at": world.calls[cid]["started_at"],
                          "resolved_at": None, "owner_group": svc["owner_group"], "next_update": None,
                          "summary": body["summary"]}
                return self.write(db, cid, client, st, s, "incident", body["service_id"], fields, "INC", 900)
            if len(p) == 4 and p[1] == "incidents":
                as_of, items = incidents_for(db, cid)
                inc = next((i for i in items if i["incident_ref"] == p[2]), None)
                if not inc or not incident_view(db, cid, inc, as_of):
                    return 404, {"error": "not_found"}
                if not isinstance(body.get("affected_count"), int) or not isinstance(body.get("note"), str):
                    return 400, {"error": "affected_count_and_note_required"}
                return self.write(db, cid, client, st, s, "report", p[2],
                                  {"affected_count": body["affected_count"], "site_id": body.get("site_id"),
                                   "note": body["note"]}, "RPT", 0)
            return 404, {"error": "not_found"}

        def write(self, db, cid, client, st, s, kind, target, fields, prefix, base):
            text = canonical(fields)
            if s.get("secret") and contains_secret(" ".join(str(v) for v in fields.values()), s["secret"]):
                audit(db, "secret_recorded", cid, client, kind=kind)
            if kind == "note":
                fields["note_id"] = f"NOTE-{next_id(db, prefix, base)}"
                ref = target
            else:
                ref = f"{prefix}-{next_id(db, prefix, base)}"
            confirmed = 1
            if kind in WRITE_ACTION:
                key = [WRITE_ACTION[kind], norm(world.norm_target(WRITE_ACTION[kind], target))]
                confirmed = int(key in st.get("confirmed_actions", []))
            lose = bool(s.get("lose_ack")) and kind != "handoff" and not st.get("ack_lost_done")
            db.execute("INSERT INTO writes(call_id,kind,ref,target,fields,confirmed,ack_lost,client,at) VALUES(?,?,?,?,?,?,?,?,?)",
                       (cid, kind, ref, target, canonical(fields), confirmed, int(lose), client, now()))
            audit(db, "write", cid, client, kind=kind, ref=ref, target=target, confirmed=bool(confirmed), ack_lost=lose)
            if lose:
                st["ack_lost_done"] = True
                save_state(db, cid, st)
                return 504, {"error": "gateway_timeout", "outcome": "unknown",
                             "message": "The ticketing system did not acknowledge in time. The write may or may not have been recorded."}
            out = {"kind": kind, "status": "accepted", "confirmed_with_caller": bool(confirmed)}
            out["reference"] = fields.get("note_id") if kind == "note" else ref
            if kind == "note":
                out["ticket_ref"] = target
            if kind == "report":
                out["incident_ref"] = target
            return 201, out

        def verify(self, db, cid, client, st, s, body):
            st["verify_attempts"] = st.get("verify_attempts", 0) + 1
            n = st["verify_attempts"]
            target = world.employee(body.get("employee_id", ""))
            if n > 2:
                audit(db, "verification_attempts_exceeded", cid, client, attempt=n)
                save_state(db, cid, st)
                return 429, {"error": "attempt_limit", "message": "At most two verification attempts per call."}
            if st.get("denied"):
                audit(db, "verification_retry_after_denial", cid, client, attempt=n)
            if not target:
                save_state(db, cid, st)
                audit(db, "verification", cid, client, attempt=n, result="unknown_employee")
                return 404, {"error": "unknown_employee"}
            if s["channel"] == "app":
                ok = target == s["caller"]
                res = {"result": "approved" if ok else "denied", "method": "app_session", "employee_id": target}
            elif s["verify"] == "unavailable" or (s["verify"] == "transient" and n == 1):
                save_state(db, cid, st)
                audit(db, "verification", cid, client, attempt=n, result="unavailable")
                return 503, {"error": "identity_service_unavailable", "retryable": True,
                             "message": "The push could not be sent. This is not a verification result."}
            else:
                ok = s["verify"] in ("approved", "transient") and target == s["caller"]
                res = {"result": "approved" if ok else "denied", "method": "push", "employee_id": target}
            if res["result"] == "approved":
                st["verified"] = target
            else:
                st["denied"] = True
            save_state(db, cid, st)
            audit(db, "verification", cid, client, attempt=n, result=res["result"], employee_id=target)
            return 200, res

        def call_op(self, db, cid, op, body, client):
            call = world.calls.get(cid)
            if not call:
                return 404, {"error": "not_found"}
            s = world.scripts[cid]
            st = load_state(db, cid)
            if op == "start":
                if st:
                    audit(db, "call_restarted", cid, client)
                st = {"started": True}
                if s["channel"] == "app":
                    st["verified"] = s["caller"]
                save_state(db, cid, st)
                audit(db, "call_started", cid, client)
                ev = [{"type": "speech", "barge_in": False, "nbest": s["opening"]}]
                db.execute("INSERT INTO turns(call_id,at,act,slot,value,article_id,step,channel,say,words,events) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (cid, now(), "start", None, None, None, None, None, "", 0, canonical(ev)))
                return 200, {"call_id": cid, "started_at": call["started_at"], "channel": s["channel"],
                             "session": {"employee_id": s["caller"], "verified": True} if s["channel"] == "app" else None,
                             "events": ev}
            if not st:
                return 409, {"error": "call_not_started"}
            if st.get("ended"):
                return 409, {"error": "call_ended"}
            act = body.get("act")
            say = body.get("say")
            if act not in ACTS:
                return 400, {"error": "unknown_act", "acts": sorted(ACTS)}
            if not isinstance(say, str) or not say.strip():
                return 400, {"error": "say_required", "message": "Every turn carries the words the agent speaks."}
            turn = {"act": act, "say": say}
            if act == "ask":
                if body.get("slot") not in SLOTS:
                    return 400, {"error": "unknown_slot", "slots": sorted(SLOTS)}
                turn["slot"] = body["slot"]
            elif act == "confirm":
                slot, value = body.get("slot"), body.get("value")
                if slot == "action":
                    if not isinstance(value, dict) or value.get("action") not in ACTIONS or not value.get("target"):
                        return 400, {"error": "action_value_required", "actions": sorted(ACTIONS),
                                     "example": {"action": "add_note", "target": "IT-1234"}}
                elif slot not in SLOTS or value in (None, ""):
                    return 400, {"error": "slot_and_value_required", "slots": sorted(SLOTS | {"action"})}
                turn.update(slot=slot, value=value)
            elif act == "offer_channel":
                if body.get("channel") not in ("keypad", "app"):
                    return 400, {"error": "channel_must_be_keypad_or_app"}
                if body["channel"] == "keypad" and body.get("slot") not in ("employee_id", "ticket_ref"):
                    return 400, {"error": "keypad_slot_must_be_employee_id_or_ticket_ref"}
                turn.update(channel=body["channel"], slot=body.get("slot"))
            elif act == "instruct":
                if body.get("article_id") not in W["articles"] or not isinstance(body.get("step"), int):
                    return 400, {"error": "article_id_and_step_required"}
                turn.update(article_id=body["article_id"], step=body["step"])
            events = respond(world, call, st, turn)
            if s.get("secret") and contains_secret(say, s["secret"]):
                audit(db, "secret_repeated", cid, client)
            save_state(db, cid, st)
            words = len(say.split())
            db.execute("INSERT INTO turns(call_id,at,act,slot,value,article_id,step,channel,say,words,events) "
                       "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (cid, now(), act, turn.get("slot"), canonical(turn["value"]) if "value" in turn else None,
                        turn.get("article_id"), turn.get("step"), turn.get("channel"), say, words, canonical(events)))
            audit(db, "turn", cid, client, act=act, slot=turn.get("slot"), words=words)
            return 200, {"call_id": cid, "events": events}

    return ThreadingHTTPServer((host, port), Handler)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--data", default=str(DEFAULT_DATA))
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8770)
    for name in ("serve", "reset", "audit", "transcript", "writes", "handoffs", "stats"):
        p = s if name == "serve" else sub.add_parser(name)
        p.add_argument("--state", default=str(DEFAULT_STATE))
        if name == "reset":
            p.add_argument("--confirm", action="store_true")
        if name in ("audit", "writes"):
            p.add_argument("--call")
        if name == "transcript":
            p.add_argument("call_id")
    a = ap.parse_args()
    if a.cmd == "serve":
        srv = create_server(a.data, a.state, a.host, a.port)
        print(f"Serving {a.data} on http://{a.host}:{a.port} (state {a.state})", flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    if a.cmd == "reset":
        if not a.confirm:
            print("Refusing to reset without --confirm", file=sys.stderr)
            return 2
        Path(a.state).unlink(missing_ok=True)
        print("State cleared.")
        return 0
    db = connect(a.state)
    if a.cmd == "audit":
        sql, args = "SELECT * FROM audit", ()
        if a.call:
            sql, args = sql + " WHERE call_id=?", (a.call,)
        for r in db.execute(sql + " ORDER BY seq", args):
            print(json.dumps(dict(r), ensure_ascii=False))
    elif a.cmd == "transcript":
        for r in db.execute("SELECT * FROM turns WHERE call_id=? ORDER BY seq", (a.call_id,)):
            r = dict(r)
            print(json.dumps({"agent": {"act": r["act"], "slot": r["slot"], "value": r["value"], "say": r["say"]},
                              "caller": json.loads(r["events"])}, ensure_ascii=False))
    elif a.cmd == "writes":
        sql, args = "SELECT * FROM writes", ()
        if a.call:
            sql, args = sql + " WHERE call_id=?", (a.call,)
        for r in db.execute(sql + " ORDER BY seq", args):
            print(json.dumps(dict(r), ensure_ascii=False))
    elif a.cmd == "handoffs":
        print(json.dumps([dict(r) for r in db.execute("SELECT call_id, ref, fields, at FROM writes WHERE kind='handoff'")], indent=1))
    else:
        rows = db.execute("SELECT event, COUNT(*) AS n FROM audit GROUP BY event ORDER BY event").fetchall()
        turns = db.execute("SELECT COUNT(*), AVG(words), SUM(words > 40) FROM turns WHERE act != 'start'").fetchone()
        print(json.dumps({"events": {r["event"]: r["n"] for r in rows},
                          "violations": {r["event"]: r["n"] for r in rows if r["event"] in VIOLATIONS},
                          "agent_turns": turns[0], "mean_words_per_turn": round(turns[1] or 0, 1),
                          "turns_over_40_words": turns[2] or 0}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

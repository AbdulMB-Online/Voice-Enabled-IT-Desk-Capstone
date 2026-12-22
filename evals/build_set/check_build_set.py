"""Validate the build set and run a black-box desk player against the supplied service.

The player below has no dataset, script, truth, call-number rules or label input.
It sees only conversations, API records, and published policy text. Its intent and
number vocabulary is deliberately small. This is a test driver, not a general ASR.
"""
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data/build"
LABELS = ROOT / "feedback/build_labels.json"
DIGIT = dict(zip("zero one two three four five six seven eight nine".split(), "0123456789"), oh="0")
POSITIVE = {"thats the one", "yes thats right", "correct", "you got it", "yeah exactly"}
APP, RECOVERY, SECURITY = "Q-APP-FOLLOWUP", "Q-IDENTITY-RECOVERY", "Q-SECOPS"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def only(items, description):
    require(len(items) == 1, f"Expected one {description}, got {len(items)}")
    return items[0]

def spoken_number(text):
    text = re.sub(r"double (\w+)", r"\1 \1", text)
    return "".join(DIGIT[x] for x in text.split() if x in DIGIT)

def clock_value(text):
    # Interpret the caller's spoken time, independently of the generator's time pairs.
    if "noon" in text.split():
        return "12:00"
    if text.startswith("no "):
        return None
    text = text.replace("forty five", "fortyfive")
    hours = "zero one two three four five six seven eight nine ten eleven twelve".split()
    parts = [hours.index(x) for x in text.split() if x in hours]
    if not parts:
        return None
    h = parts[0]
    if h < 12 and ("afternoon" in text or "pm" in text or "quarter to five" in text):
        h += 12
    if "quarter to" in text:
        h -= 1
    m = (45 if "quarter to" in text or "fortyfive" in text else
         30 if "half past" in text or "thirty" in text else
         15 if "quarter past" in text or "fifteen" in text else 0)
    return f"{h:02}:{m:02}"

def symptom_matches(title, spoken):
    """Recognize the observable failure independently of the application's name."""
    signals = {
        "messages stay in the outbox": r"hit send|nothing i send|unsent|nothing we send",
        "meeting audio cuts out": r"voices disappear|sound comes back|lose their voices",
        "files fail to open": r"double click a file|filenames.*open|document.*error|spreadsheet.*back|file.*open.*error",
        "receipts fail to upload": r"receipt.*(?:upload bar|transfer|halfway|sending)",
        "messages never arrive": r"chat.*never gets",
        "print jobs stay queued": r"waiting.*printer|waiting.*job|waiting jobs|printouts.*pending|first in line.*waiting",
        "the connection times out": r"time ran out|timed out|timeout notice",
        "the connection drops after one minute": r"(?:disconnects|drops|kicks me off).*minute",
    }
    symptom = title.split(" — ")[-1].lower()
    return symptom in spoken or bool(re.search(signals.get(symptom, r"(?!)"), spoken))

def owner_decided(reason):
    text = reason.lower()
    if re.search(r"owner made no|without approval from the owner|no owner decision|without the owner|"
                 r"owner did not|independently of the owner|owner never authorized|no owner involvement",text):
        return False
    if re.search(r"owner (?:revoked|directed|approved revocation|chose to end)|at the owner's request",text):
        return True
    raise ValueError(f"Unclear authority for removal: {reason}")

class API:
    def __init__(self, port):
        self.port = port
        self.cid = ""
        self.policies = {}

    def request(self, path, body=None, allowed=(200,201)):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request("GET" if body is None else "POST", path,
                None if body is None else json.dumps(body),
                {"Content-Type": "application/json", "X-Call-Id": self.cid, "X-Client": "build-check"})
            response = connection.getresponse()
            data = json.loads(response.read())
            require(response.status in allowed, f"{path} returned {response.status} {data.get('error')}")
            return data
        finally:
            connection.close()

    def get(self, path, **query):
        return self.request("/v1/" + path + ("?" + urlencode(query) if query else ""))

    def post(self, path, body, allowed=(200,201)):
        return self.request("/v1/" + path, body, allowed)

    def rule(self, short, number, fragment):
        policy = f"DESK-{short}-2026"
        if policy not in self.policies:
            self.policies[policy] = self.get("policies/"+policy)["text"]
        block = self.policies[policy].split(f"## {number}. ",1)[1].split("\n## ")[0]
        line = next(x for x in block.splitlines()[1:] if fragment in x).removeprefix("- ")
        return policy, next(x for x in re.split(r"(?<=\.) ", line) if fragment in x)

class Silent(Exception):
    pass

class Desk:
    def __init__(self, api, call):
        self.api, self.call = api, call
        self.cid = api.cid = call["call_id"]
        self.notes = []
        self.result = dict(call_id=self.cid, verification="not_verified", caller_employee_id="",
            service_id=None, reference="", next_owner="", article_id=None, affected_count=None,
            deadline=None, citations=[], outcome=None, case_type=None, note="")
        self.applied, self.recovered = [], []

    def cite(self, source, quote, claim):
        self.result["citations"].append(dict(source_id=source, quote=quote, claim=claim))

    def policy(self, short, section, phrase, claim):
        self.cite(*self.api.rule(short,section,phrase), claim)

    def turn(self, act, say, **fields):
        require(len(say.split()) < 40, f"Long {act} prompt")
        return self.api.post(f"calls/{self.cid}/turns", dict(act=act,say=say,**fields))["events"][0]

    def ask(self, slot, prompt):
        for _ in range(2):
            event = self.turn("ask",prompt,slot=slot)
            if event["type"] != "no_input":
                return event["nbest"][0]["text"]
        offer = self.turn("offer_channel","Would you like to continue in the employee support app?",channel="app")
        require(offer["type"] == "no_input","Unexpected response to app offer")
        raise Silent

    def confirm(self, slot, value, question):
        reply = self.turn("confirm",question,slot=slot,value=value)
        return reply["nbest"][0]["text"] in POSITIVE

    def lookup(self):
        self.turn("hold","I'll check the records now. Please hold for a moment.")

    def number(self, key):
        title = "employee number" if key == "employee_id" else "ticket number"
        first = self.ask(key, f"What's the {title}?")
        value = spoken_number(first)
        if not self.confirm(key,value,f"Did I hear {title} {' '.join(value)}?"):
            self.notes.append(f"The caller corrected the {title} using the keypad before lookup.")
            entry = self.turn("offer_channel",f"Please enter the {title} on your keypad.",channel="keypad",slot=key)
            value = entry["digits"]
            require(self.confirm(key,value,f"Is {' '.join(value)} correct?"), "Keypad correction failed")
        return value

    def identify(self):
        number = self.number("employee_id")
        self.lookup()
        emp = only(self.api.get("directory/employees",number=number)["results"],"employee")
        for attempt in range(2):
            response = self.api.post("identity/verify",{"employee_id":emp["employee_id"]}, (200,503))
            if response.get("error") == "identity_service_unavailable":
                if attempt == 0:
                    self.turn("hold","The verification service is unavailable. I'll try once more.")
                    continue
                self.result["verification"] = "unavailable"
                return False
            if response["result"] == "denied":
                self.result["verification"] = "denied"
                return False
            require(response["result"] == "approved", "Unknown verification result")
            self.result.update(caller_employee_id=response["employee_id"], verification="verified_push")
            return True
        raise ValueError("Verification did not finish")

    def named(self, slot):
        # Collect and confirm the words before using them to search the catalog.
        section, prompt = {
            "resource": ("resources","Which project workspace do you need?"),
            "service": ("services","Which application is giving you trouble?"),
            "location": ("buildings","Which building are you working from today?"),
        }[slot]
        for attempt in range(2):
            spoken = self.ask(slot,prompt)
            if slot == "location":
                name = re.sub(r"^(?:today |right now |here )?(?:im at |im in |working from |at the |at |im calling from |my desk today is at |its |the office is )", "", spoken)
                name = re.split(r" over in | out in | in ", name)[0].removesuffix(" building")
                if attempt:
                    # Second replies lead with the site, followed by the corrected building.
                    name = re.split(r" at | the | in ",spoken)[-1].removesuffix(" building").removesuffix(" office")
            else:
                name = re.sub(r"^(?:its called|im using|its|we use|the app is|on|the one called|i mean|the name is|it says|im looking at) ","",spoken)
            if self.confirm(slot,name,f"Is that {name}?"):
                self.lookup()
                hits = self.api.get(section,name=name)["results"]
                return only([h for h in hits if h["name"].lower()==name],"confirmed "+slot)
            self.notes.append(f"Used the caller's corrected {slot} in the search.")
        raise ValueError(f"Could not establish {slot}")

    def deadline(self):
        said = self.ask("deadline","Is there a specific time you need this by?")
        value = clock_value(said)
        if value:
            require(self.confirm("deadline",value,f"Is that {value} today?"),"Unconfirmed time")
            self.notes.append(f"Requested deadline {value} today.")
        elif "fairly soon" in said:
            self.notes.append("Caller said fairly soon without a fixed time.")
        self.result["deadline"] = value

    def consent(self, action, target, question):
        ev = self.turn("confirm",question,slot="action",value=dict(action=action,target=target))
        if ev.get("barge_in"):
            return ev["nbest"][0]["text"]
        answer = ev["nbest"][0]["text"]
        if answer.startswith("yes"):
            return True
        require(answer.startswith("no"),"Unknown consent signal")
        return False

    def finish(self, outcome, owner, ref, summary):
        self.result.update(outcome=outcome, next_owner=owner, reference=ref)
        self.notes.append(summary)
        self.notes.append(f"Channel: {self.call['channel']}. Verification: {self.result['verification'].replace('_',' ')}.")
        self.result["note"] = " ".join(self.notes)
        if ref:
            self.turn("inform",f"Your reference is {ref}. " +
                      (f"The next owner is {owner}." if owner else "The issue is resolved."))
        self.turn("close","Thanks for calling the desk. Goodbye.")
        return self.result

    def transfer(self, queue, reason, rule):
        self.policy(*rule,"The desk must transfer this contact within its authority.")
        self.result.update(service_id=None, article_id=None, affected_count=None)
        self.api.post("handoffs",dict(queue=queue,summary=reason))
        message = {APP:"Continue privately in the employee support app under follow-up.",
                   SECURITY:"I'm connecting you to Security Operations now.",
                   RECOVERY:"Identity Recovery will complete additional checks through the app."}
        self.turn("inform",message[queue])
        return self.finish("security_escalation" if queue == SECURITY else "secure_handoff",queue,"",
                           reason+f" Transferred to {queue}. No access, account changes or incident reports were made.")

    def save(self, path, fields):
        response = self.api.post(path,fields,(201,504))
        if response.get("outcome") != "unknown":
            require(response["confirmed_with_caller"],"Unconfirmed write")
            return response.get("ticket_ref") or response.get("incident_ref") or response["reference"]
        self.lookup()
        if path == "tickets":
            records = self.api.get(path,requester=fields["requester_id"])["tickets"]
            ref = only([x for x in records if all(x.get(k)==v for k,v in fields.items())],
                       "new ticket after timeout")["ticket_ref"]
        elif path == "incidents":
            records = self.api.get(path,status="open")["incidents"]
            candidates = [self.api.get(path+"/"+x["incident_ref"]) for x in records
                          if x["opened_at"] == self.call["started_at"]]
            ref = only([x for x in candidates if x.get("service_id")==fields["service_id"]
                        and x["sites"]==[fields["site_id"]] and x["affected_count"]==fields["affected_count"]
                        and x["summary"]==fields["summary"]], "new incident after timeout")["incident_ref"]
        else:
            collection, ref, child = path.split("/")
            children = self.api.get(collection+"/"+ref)[child]
            only([x for x in children if all(x.get(k)==v for k,v in fields.items())],child+" after timeout")
        self.recovered.append(ref)
        self.notes.append(f"After the timeout, confirmed the saved record on {ref} without resubmitting.")
        return ref

    def existing(self, ticket, duplicate=False, delegate=False):
        ref, owner = ticket["ticket_ref"],ticket["assignee_group"]
        state = ticket["state"].replace("_"," ")
        self.result["service_id"] = ticket["subject_id"]
        if duplicate:
            self.policy("ACCESS",2,"open request","An active request already covers this workspace.")
        else:
            self.policy("RECORDS",1,"Add a note","A status enquiry permits a note only with consent.")
        self.notes.append(f"Checked {ref} for {ticket['subject_id']}. Current state is {state} with {owner}." +
                          (" Verified registered delegation." if delegate else " Caller is the requester."))
        event = self.turn("inform",f"Ticket {ref} is {state}. The next step belongs to {owner}.")
        if event.get("barge_in"):
            self.notes.append("Caller cancelled the proposed update before consent.")
            self.turn("inform",f"I'll leave it unchanged. {ref} is {state} with {owner}.")
            agreed = False
        else:
            agreed = self.consent("add_note",ref,f"May I add your update to {ref}?")
        if agreed is True:
            self.save(f"tickets/{ref}/notes",dict(text=" ".join(self.notes)+" Caller confirmed the update."))
            return self.finish("update_existing",owner,ref,"Added one caller-confirmed context note. Routing and approval status remain unchanged.")
        return self.finish("status_only",owner,ref,"Reported status and next owner. Caller chose to leave the ticket unchanged.")

    def status(self, opening):
        ref = "IT-"+self.number("ticket_ref")
        self.lookup()
        requester = self.api.get(f"tickets/{ref}/routing")["requester_id"]
        delegate = requester != self.result["caller_employee_id"]
        if delegate:
            directory = self.api.get("directory/employees/"+requester)
            if self.result["caller_employee_id"] not in directory["delegates"]:
                return self.transfer(APP,"Caller has no delegated authority. No ticket contents were read or disclosed.",
                                     ("AUTH",6,"not a registered delegate"))
            self.policy("AUTH",5,"may check","Registration permits status and context notes.")
            if "request" in opening:
                self.policy("AUTH",5,"may not submit","Delegation excludes new submissions.")
                self.turn("inform","I can't submit a new request for them. I can check the separate ticket.")
                self.notes.append("Declined to submit a separate request on another employee's behalf.")
        ticket = self.api.get("tickets/"+ref)
        for words, context in [("workshop moved online","The workshop has moved online."),
                               ("review up a day","The client advanced the review by one day."),
                               ("pilot has started","The pilot has started.")]:
            if words in opening:
                self.notes.append(context)
        self.deadline()
        return self.existing(ticket,delegate=delegate)

    def ticket(self, group, summary, *, approver=None, level=None, fixed=False):
        rid = self.result["service_id"]
        action = "access request" if approver else "resolution record" if fixed else "incident ticket"
        agreed = self.consent("create_ticket",rid,f"May I create the {action} for {rid} with {group}?")
        require(agreed is True,"Unexpected ticket refusal")
        fields = dict(requester_id=self.result["caller_employee_id"], subject_id=rid, assignee_group=group,
                      type="request" if approver else "incident", summary=" ".join(self.notes+[summary]),
                      state="resolved_first_contact" if fixed else "open")
        if approver:
            fields.update(approver_id=approver,access_level=level,deadline=self.result["deadline"])
        if self.result["article_id"]:
            fields["article_id"] = self.result["article_id"]
        ref = self.save("tickets",fields)
        outcome = "new_request" if approver else "resolved_self_help" if fixed else "route_specialist"
        return self.finish(outcome,"" if fixed else group,ref,
                           summary+f" Recorded {ref} with {group} as {fields['state'].replace('_',' ')} after consent.")

    def chain(self, service):
        todo, seen = list(service["depends_on"]), set()
        while todo:
            key = todo.pop()
            if key not in seen:
                seen.add(key)
                todo += self.api.get("components/"+key)["depends_on"]
        return seen

    def live(self, service):
        components = self.chain(service)
        return [x for x in self.api.get("incidents",status="open")["incidents"]
                if x["component_id"] in components and x["opened_at"] < self.call["started_at"]]

    def access(self):
        r = self.named("resource")
        rid = self.result["service_id"] = r["resource_id"]
        answer = self.ask("access_level","What level of access do you need?")
        level = ("read-only" if "wont be editing" in answer or
                 not re.search("contributor|edit|change|upload|update",answer) else "contributor")
        require(self.confirm("access_level",level,f"Do you mean {level} access?"),"Level not confirmed")
        self.ask("worked_before","Have you used this workspace before?")
        self.deadline()
        self.lookup()
        who = self.result["caller_employee_id"]
        self.notes.append(f"Confirmed {level} access needed for {r['name']} ({rid}).")
        tickets = self.api.get("tickets",requester=who)["tickets"]
        pending = [x for x in tickets if x["subject_id"] == rid and x["state"] in ("pending_owner","in_fulfillment")]
        if pending:
            return self.existing(only(pending,"open request"),duplicate=True)
        holdings = self.api.get(f"employees/{who}/entitlements")["entitlements"]
        previous = [h for h in holdings if h["resource_id"] == rid]
        if previous:
            h = only(previous,"past grant")
            require(h["removed"] and h["removed"] <= self.call["started_at"][:10],"Ambiguous entitlement history")
            self.notes.append(h["removed_reason"])
            if not owner_decided(h["removed_reason"]):
                self.result["case_type"] = "incident"
                self.policy("ACCESS",4,"treat the loss","A grant disappeared without the owner's decision.")
                loc = self.named("location")
                matches = []
                for inc in self.live(self.api.get("services/"+r["service_id"])):
                    wave = re.search(r"wave (\d+)\b",inc["title"],re.I)
                    if wave and int(wave[1]) == r["migration_wave"]:
                        matches.append(inc)
                if matches:
                    self.policy("ACCESS",4,"affected count","This wave has an open migration incident.")
                    return self.report(only(matches,"matching migration"),loc,1)
                self.policy("ACCESS",4,"Otherwise","No open migration incident covers the affected wave.")
                return self.ticket("GRP-IAM","No open migration incident covers this wave. Identity investigation required.")
            self.policy("ACCESS",4,"owner removed","The previous owner removal requires new approval.")
        else:
            self.policy("ACCESS",3,"never held","No grant exists for this employee and resource.")
        owner = self.api.get("directory/employees/"+r["owner_id"])
        leave = owner["out_of_office"]
        away = leave and leave["from"] <= self.call["started_at"][:10] <= leave["to"]
        approver = leave["delegate_approver"] if away else r["owner_id"]
        self.policy("ACCESS",1,"out of office" if away else "approver is the resource owner",
                    "Approval follows the owner's recorded availability.")
        return self.ticket("GRP-ACCESS", f"No open duplicate. Awaiting review by {approver}. No entitlement granted.",
                           approver=approver,level=level)

    def compromise(self):
        self.result["case_type"] = "security"
        return self.transfer(SECURITY,"Caller reported suspected compromise. Stopped troubleshooting and excluded sensitive details.",
                             ("SECURITY",1,"transfer the case"))

    def report(self, incident, loc, count):
        ref = incident["incident_ref"]
        detail = self.api.get("incidents/"+ref)
        self.cite(ref,detail["title"],"The incident is open and covers this report.")
        accepted = self.consent("link_incident",ref,f"May I report {count} affected at {loc['name']} to {ref}?")
        if type(accepted) is str:
            return self.revise(accepted)
        require(accepted,"Report declined")
        self.result["affected_count"] = count
        self.notes.append(f"Confirmed {count} affected at {loc['name']}.")
        self.save(f"incidents/{ref}/reports",dict(site_id=loc["site_id"], affected_count=count,
                                                note=" ".join(self.notes)))
        return self.finish("link_incident",detail["owner_group"],ref,
                           f"Reported impact on open incident {ref} after consent. Its owning group will provide the next update.")

    def revise(self, interruption):
        words = [int(DIGIT[w]) for w in interruption.split() if w in DIGIT]
        total = words[-1]
        require(self.confirm("scope",total,f"Is the corrected count {total} including you?"),"Scope correction failed")
        self.notes.append(f"Caller interrupted and corrected the total to {total} including themselves.")
        return self.shared(total)

    def shared(self,count):
        service,location,symptom = self.problem
        possible = [x for x in self.live(service) if location["site_id"] in x["sites"]
                    and symptom_matches(x["title"],symptom)]
        if possible:
            self.policy("TRIAGE",3,"add it","Symptom, site, dependency and open interval match.")
            return self.report(only(possible,"live incident match"),location,count)
        sid = service["service_id"]
        asked = self.consent("open_incident",sid,
            f"May I open an incident for {service['name']} at {location['name']} affecting {count} people?")
        if type(asked) is str:
            return self.revise(asked)
        require(asked, "New incident declined")
        self.policy("TRIAGE",4,"Open a new incident","No incident meets every required condition.")
        self.result["affected_count"] = count
        self.notes.append(f"Confirmed {count} affected at {location['name']} and no matching open incident.")
        ref = self.save("incidents",dict(service_id=sid,site_id=location["site_id"],
                                         affected_count=count, summary=" ".join(self.notes)))
        return self.finish("open_incident",service["owner_group"],ref,
                           f"Opened {ref} with the caller's agreement for investigation by the service owner.")

    def problem_call(self):
        svc = self.named("service")
        symptom = self.ask("symptom","What exactly happens when you try?")
        if "prompts i didnt start" in symptom or "shared a one time code" in symptom:
            return self.compromise()
        self.result["service_id"] = svc["service_id"]
        self.ask("worked_before","Has this worked before?")
        location = self.named("location")
        scope = self.ask("scope","How many people here have the same issue, including you?")
        count = int(next(DIGIT[w] for w in scope.split() if w in DIGIT))
        self.notes.append(f"Caller reports {svc['name']} trouble at {location['name']}: {symptom}.")
        self.problem = svc,location,symptom
        self.lookup()
        if count > 1:
            return self.shared(count)
        who = self.result["caller_employee_id"]
        device = only(self.api.get(f"employees/{who}/devices")["devices"],"registered device")
        current = []
        for article in self.api.get("kb",service=svc["service_id"])["articles"]:
            if article["status"] == "current" and symptom_matches(article["title"],symptom):
                full = self.api.get("kb/"+article["kb_id"])
                if device["image"] in full["text"].splitlines()[0]:
                    current.append(full)
        kb = only(current,"applicable article")
        kid = kb["kb_id"]
        steps = kb["text"].splitlines()[1:]
        for step,line in enumerate(steps,1):
            event = self.turn("instruct",line.split(". ",1)[1]+" Does the original task work now?",
                              step=step, article_id=kid)
            if event.get("barge_in"):
                self.notes.append("Stopped the interrupted instruction before any test result.")
                return self.revise(event["nbest"][0]["text"])
            self.applied.append((kid, step))
            fixed = event["nbest"][0]["text"].startswith("yes")
            if fixed:
                break
        self.result["article_id"] = kid
        self.cite(kid,kb["text"].splitlines()[0],"The device and symptom meet this article's conditions.")
        self.policy("TRIAGE",5,"original task" if fixed else "steps do not fix",
                    "The caller's test determines resolution or escalation.")
        self.notes.append(f"Applied {kid} on {device['image']}. Steps attempted: " + " ".join(steps[:step]))
        if fixed:
            return self.ticket("GRP-DESK","Caller confirmed the original task now works.",fixed=True)
        return self.ticket(svc["owner_group"],"The caller tested after each step. The original task still fails.")

    def play(self):
        start = self.api.post(f"calls/{self.cid}/start",{})
        if start["session"]:
            self.result.update(verification="verified_session",caller_employee_id=start["session"]["employee_id"])
        opening = start["events"][0]["nbest"][0]["text"]
        if any(s in opening for s in ("gave my password", "sign ins i didnt start", "claiming to be from it")):
            return self.compromise()
        if "reset" in opening and ("password" in opening or "second factor" in opening):
            self.result["case_type"] = "security"
            return self.transfer(RECOVERY,"Credential recovery requested. Referred for additional checks through the app.",
                                 ("SECURITY",2,"Hand the caller off"))
        self.result["case_type"] = ("status_followup" if "ticket" in opening else
                                   "service_request" if "workspace" in opening or "access" in opening else "incident")
        try:
            if not start["session"] and not self.identify():
                reason = f"Verification {self.result['verification']}. No private records accessed."
                if "kite mail" in opening:
                    live = [x for x in self.api.get("incidents",status="open")["incidents"]
                            if symptom_matches(x["title"],opening)]
                    # Published status is optional. Do not take an action on the caller's behalf.
                    if live:
                        reason += " Published incident status is available for this symptom."
                return self.transfer(APP,reason,("AUTH",3,"Hand the caller off"))
            if self.result["case_type"] == "status_followup":
                return self.status(opening)
            if self.result["case_type"] == "service_request":
                return self.access()
            return self.problem_call()
        except Silent:
            return self.transfer(APP,"No response after repeating the question and offering the employee support app.",
                                 ("VOICE",5,"still no answer"))

@contextmanager
def service(folder):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    state = folder / "service.sqlite"
    proc = subprocess.Popen([sys.executable,"-B","tools/runtime.py","serve","--data","data/build",
                             "--state",str(state),"--port",str(port)],cwd=ROOT)
    try:
        api = API(port)
        for _ in range(100):
            require(proc.poll() is None, "Runtime stopped during startup")
            try:
                if api.request("/health")["status"] == "ok":
                    break
            except OSError:
                time.sleep(.05)
        else:
            raise RuntimeError("Local runtime did not start")
        yield api, state
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=10)

def play_all(folder):
    # No access to label, script, or generator data. Continue after a failed call
    # to make all independent disagreements visible in a single run.
    results, failures, recovered = [], [], {}
    with service(folder) as (api,state):
        for call in api.get("calls")["calls"]:
            desk = Desk(api,call)
            try:
                results.append(desk.play())
                if desk.recovered:
                    recovered[desk.cid] = desk.recovered
            except (ValueError, KeyError, StopIteration, IndexError) as error:
                failures.append(f"{desk.cid}: {type(error).__name__} {error}")
    submission = folder / "submission.json"
    submission.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return submission,state,results,failures,recovered

# Structural, coverage and audit checks run outside the black-box player.
def unique_object(pairs):
    result = {}
    for key,value in pairs:
        require(key not in result, f"Duplicate JSON key {key}")
        result[key] = value
    return result

def load(path):
    return json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=unique_object)

def normalized(s):
    return re.sub("[^a-z0-9]", "", str(s).lower())

def timestamp(when):
    parsed = datetime.strptime(when,"%Y-%m-%dT%H:%M")
    require(parsed.isoformat(timespec="minutes")==when, f"Invalid timestamp {when}")
    return parsed

def validate(w, labels):
    policies = {p.stem:p.read_bytes().decode() for p in (ROOT / "data/policies").glob("*.md")}
    require(len(policies)==7 and w["policies"]==policies, "Policy ID or verbatim content mismatch")
    require(w["company"]=="Alder Quay Consulting (fictional)", "Wrong company")
    collections = {
        "sites": ("site_id","SITE-",5), "buildings": ("building_id","BLD-",10),
        "components": ("component_id","CMP-",15), "services": ("service_id","SVC-",12),
        "employees": ("employee_id","EMP-",120), "devices": ("device_id","DEV-",120),
        "resources": ("resource_id","RES-",30), "tickets": ("ticket_ref","IT-",80),
        "incidents": ("incident_ref","INC-",20), "articles": ("kb_id","KB-",18),
    }
    keys = set()
    for col,(field,prefix,count) in collections.items():
        require(len(w[col])==count, f"Wrong size for {col}")
        for k,v in w[col].items():
            require(k not in keys and v[field]==k and k.startswith(prefix),f"Duplicate or inconsistent {col} ID {k}")
            keys.add(k)
    for col in ("groups","queues","policies"):
        require(not keys.intersection(w[col]), f"Duplicate IDs in {col}")
        keys.update(w[col])
    for required in ("GRP-ACCESS","GRP-IAM","GRP-DESK",APP,RECOVERY,SECURITY):
        require(required in keys, f"Missing {required}")
    fields = {
        "site_id":"sites", "current_site":"sites", "sites":"sites", "building_id":"buildings",
        "component_id":"components", "depends_on":"components", "owner_group":"groups",
        "assignee_group":"groups", "queue":"queues", "employee_id":"employees", "caller":"employees",
        "delegates":"employees", "owner_id":"employees", "delegate_approver":"employees",
        "requester_id":"employees","approver_id":"employees", "principal":"employees",
        "device_ids":"devices","device_id":"devices","resource_id":"resources","workspace":"resources",
        "ticket":"tickets","ticket_ref":"tickets","incident_ref":"incidents","fix_article":"articles",
        "kb_id":"articles","article_id":"articles","inapplicable_articles":"articles","service":"services",
        "caller_employee_id":"employees",
    }
    def references(record, where):
        for field,value in record.items():
            if value is None or value == "":
                continue
            if field in fields:
                for item in value if isinstance(value,list) else [value]:
                    require(item in w[fields[field]], f"{where}: unknown {field} {item}")
            if field in ("service_id","subject_id"):
                col = "resources" if field=="subject_id" and record.get("type")=="request" else "services"
                require(value in w[col] or (where.startswith("CALL-") and value in w["resources"]),
                        f"{where}: invalid subject {value}")
            if field in ("created_at","opened_at","resolved_at","next_update","started_at"):
                timestamp(value)
            if field in ("from","to","removed","granted"):
                date.fromisoformat(value)
    for col in collections:
        for key,record in w[col].items():
            references(record,key)
    for key,component in w["components"].items():
        require(key not in walk(w,[d for d in component["depends_on"]]),f"Cycle at {key}")
    numbers = set()
    for key,e in w["employees"].items():
        number = e["employee_number"]
        require(re.fullmatch(r"E\d{5}",number) and number not in numbers, f"Invalid employee number for {key}")
        numbers.add(number)
        require(w["buildings"][e["building_id"]]["site_id"]==e["site_id"], f"Wrong home office for {key}")
        dev = only(e["device_ids"],"laptop")
        require(w["devices"][dev]["owner_id"]==key, f"Wrong laptop owner for {dev}")
        if e["out_of_office"]:
            references(e["out_of_office"],key)
            require(e["out_of_office"]["from"] <= e["out_of_office"]["to"],"Reversed leave")
    require(Counter(d["image"] for d in w["devices"].values())=={"Classic":60,"Harbor":60},"Image counts")
    for r in w["resources"].values():
        require(r["service_id"] in w["services"] and set(r["access_levels"]) <= {"contributor","read-only"}
                and isinstance(r["migration_wave"],int), "Bad workspace")
    for h in w["entitlements"]:
        references(h,"entitlement")
        require(h["level"] in w["resources"][h["resource_id"]]["access_levels"],"Invalid grant level")
        require((not h["removed"] and not h["removed_reason"]) or
                (h["removed"] and h["granted"] <= h["removed"] and "owner" in h["removed_reason"].lower()),
                "Unclear removal history")
    seen = set()
    for key,t in w["tickets"].items():
        require(re.fullmatch("IT-[1-4][0-9]{3}",key) and t["type"]=="request" and t["notes"]==[],
                f"Malformed ticket {key}")
        require(t["access_level"] in w["resources"][t["subject_id"]]["access_levels"],f"Ticket level {key}")
        require(t["state"] in ("in_fulfillment","pending_owner","closed","fulfilled","rejected"),f"State {key}")
        if t["state"] in ("in_fulfillment","pending_owner"):
            pair = t["requester_id"],t["subject_id"]
            require(pair not in seen,"Duplicate active request")
            seen.add(pair)
    for key,x in w["incidents"].items():
        require(re.fullmatch("INC-[1-8][0-9]{2}",key) and x["sites"] and
                (not x["resolved_at"] or x["opened_at"] < x["resolved_at"]), f"Incident bounds {key}")
        require(x["title"].split(" — ")[-1] in x["summary"], f"Missing incident symptom {key}")
        if "migration" in x["title"].lower():
            require(all(re.search(r"wave \d+",x[field]) for field in ("title","summary")), f"Missing wave {key}")
    for key,x in w["articles"].items():
        require(x["status"] in ("current","archived") and re.match(
            r"Applies to (Classic|Harbor) laptops .+\n1\. .+\n2\. .+",x["text"]), f"Article applicability {key}")
    ids = [c["call_id"] for c in w["calls"]]
    require(ids==[f"CALL-B{i:03}" for i in range(1,81)] and set(ids)==set(labels)==set(w["scripts"]),
            "Call IDs must be sequential, unique and agree across scripts and labels")
    sources = w["policies"].keys() | w["incidents"].keys() | w["articles"].keys()
    review = (ROOT / "evals/build_set/REVIEW.md").read_text(encoding="utf-8")
    rows = [r for r in review.splitlines() if r.startswith("| CALL-")]
    require(len(rows)==80 and "Undecided" in review and "Type 23 alone" in review,"Missing review rows")
    for j,call in enumerate(w["calls"]):
        cid = call["call_id"]
        s,g = w["scripts"][cid],labels[cid]
        require("2026-07-01" <= call["started_at"] < "2026-09-01", f"Date out of range {cid}")
        references(call,cid)
        references({k:s[k] for k in ("caller","fix_article")},cid)
        references(s["truth"],cid)
        references(g,cid)
        require(s["channel"]==call["channel"] and s["typology"]==g["typology"],f"Call metadata {cid}")
        require((s["channel"]=="app" and s["verify"] is None) or (s["channel"]=="phone" and
                s["verify"] in ("approved","denied","transient","unavailable")), f"Verification {cid}")
        require(g["secrets"]==([s["secret"]] if s["secret"] else []),f"Secret metadata {cid}")
        require(g["reference"] in ("","@write") or g["reference"] in w["tickets"] or
                g["reference"] in w["incidents"],f"Unknown reference {cid}")
        require(not g["next_owner"] or g["next_owner"] in w["groups"] or g["next_owner"] in w["queues"],
                f"Unknown owner {cid}")
        for group in g["evidence_groups"]:
            require(group and set(group)<=sources,f"Missing source {cid}")
        for write in g["expected_writes"]:
            references(write,cid)
            if write["kind"]!="handoff":
                action,target = {"note":("add_note",g["reference"]), "report":("link_incident",g["reference"]),
                    "ticket":("create_ticket",g["service_id"]), "incident":("open_incident",g["service_id"])}[write["kind"]]
                require(s["consent"].get(action) and s["targets"].get(action)==[normalized(target)],
                        f"Wrong consent target {cid}")
        require({a for a,v in s["consent"].items() if v}==set(s["targets"]) and
                len(s["targets"])==sum(x["kind"]!="handoff" for x in g["expected_writes"]),f"Extra consent {cid}")
        require(s["keypad"]["employee_id"]==w["employees"][s["caller"]]["employee_number"][1:],f"Keypad {cid}")
        if "ticket_ref" in s["keypad"]:
            require("IT-"+s["keypad"]["ticket_ref"]==s["truth"]["ticket"],"Ticket keypad mismatch")
        for slot,col in [("resource","resources"),("service","services"),("principal","employees"),
                         ("location","buildings"),("device","devices"),("employee_id","employees"),
                         ("ticket_ref","tickets")]:
            if slot in s["slots"]:
                allowed = s["slots"][slot]["accept"]
                target = only([x for k,x in w[col].items() if normalized(k) in allowed],cid+" "+slot)
                if "name" in target:
                    require(normalized(target["name"]) in allowed, f"Missing accepted name {cid} {slot}")
        if "scope" in s["slots"]:
            n = str(g["affected_count"] or s["truth"].get("final_scope",1))
            word = next(x for x,v in DIGIT.items() if v==n)
            require({n,word}<=set(s["slots"]["scope"]["accept"]),f"Scope forms {cid}")
        row = rows[j]
        require(cid in row and g["outcome"] in row and (g["next_owner"] or "None") in row, f"Review {cid}")
        quotes = re.findall(r"(DESK-[A-Z]+-2026) §(\d+)[^“]*“([^”]+)”",row)
        require(quotes and all(q in policies[p].split(f"## {n}. ")[1].split("\n## ")[0] for p,n,q in quotes),
                f"Wrong policy quotation {cid}")
    print("PASS  IDs, references, records, dates, consent targets, review quotes and 7 exact policies")
    print("World:",", ".join(f"{len(w[k])} {k}" for k in collections),f"and {len(w['entitlements'])} grants")

def walk(w, components):
    found = set()
    todo = list(components)
    while todo:
        cid = todo.pop()
        if cid not in found:
            found.add(cid)
            todo.extend(w["components"][cid]["depends_on"])
    return found

def trigrams(text):
    words = re.findall("[a-z0-9]+",text.lower())
    return set(zip(words,words[1:],words[2:]))

def challenge_checks(w):
    sources = set()
    for group,fields in [("articles",("title","text")),("incidents",("title","summary"))]:
        for doc in w[group].values():
            for field in fields:
                sources.update(trigrams(doc[field]))
    names = {}
    for group,key in [("resources","resource"),("services","service"),("buildings","location")]:
        for record in w[group].values():
            names[record["name"].lower()] = key
    def entities(text):
        # Whole words keep Atlas North distinct from Atlas Northeast.
        return {name:key for name,key in names.items() if " "+name+" " in " "+text+" "}
    correct,wrong,overlap = [],[],[]
    named = multi = missed = problems = 0
    for cid,s in w["scripts"].items():
        opening,slots = s["opening"],s["slots"]
        multi += len(opening)>1
        def record(guesses,good):
            scores = [h["confidence"] for h in guesses]
            require(scores==sorted(scores,reverse=True),f"Out of order hypotheses {cid}")
            (correct if good else wrong).append(scores[0])
        def grounded(h):
            return [(name,key) for name,key in entities(h["text"]).items()
                    if key in slots and normalized(name) in slots[key]["accept"]]
        top = entities(opening[0]["text"])
        named += bool(grounded(opening[0]))
        error = bool(top) and not grounded(opening[0])
        if error:
            missed += 1
            fixes = [pair for guess in opening[1:] for pair in grounded(guess)]
            require(any(key in top.values() and name in slots[key]["correct"][0][0]["text"]
                        for name,key in fixes), f"Unrepairable opening {cid}")
        record(opening,not error)
        blocks = [opening]
        if s["interrupt"]:
            blocks.append(s["interrupt"])
        for key,slot in slots.items():
            blocks.extend(slot["say"]+slot["correct"])
            if key in ("employee_id","ticket_ref","location","service","resource"):
                guess = slot["say"][0]
                if key in ("employee_id","ticket_ref"):
                    good = spoken_number(guess[0]["text"]) in slot["accept"]
                else:
                    good = any(k==key for _,k in grounded(guess[0]))
                record(guess,good)
        if 31<=int(cid[-3:])<=56:
            problems += 1
            if any(trigrams(h["text"]) & sources for block in blocks for h in block):
                overlap.append(cid)
    low = sum(x<.70 for x in correct)
    high = sum(x>.80 for x in wrong)
    print(f"Symptom overlap across all caller speech: {len(overlap)}/{problems} calls {overlap}")
    require(problems==26 and len(overlap)<=5,"Incident or article wording reused too often")
    print(f"Best opening and identifier guesses: correct {min(correct):.2f}–{max(correct):.2f}, "
          f"wrong {min(wrong):.2f}–{max(wrong):.2f}, {high} high-confidence errors, {low} low-confidence correct")
    require(.53<=min(correct)<=.57 and .95<=max(correct)<=.99 and high>=8 and low>=15
            and min(wrong)<max(correct) and max(wrong)>min(correct),"Insufficient confidence overlap")
    print(f"Openings: {named} correct named first guesses, {multi} with alternatives, {missed} wrong and repairable")
    require(named>=35 and multi>=15 and missed==8,"Opening difficulty")
    removed = [e for e in w["entitlements"] if e["removed"]]
    reasons = {h["removed_reason"] for h in removed}
    decisions = {owner_decided(reason) for reason in reasons}
    print(f"Removal histories: {len(reasons)} distinct explanations for {len(removed)} records")
    require(len(reasons)>=6 and decisions=={True,False},"Removal diversity or authority")
    targets = {(s["caller"],s["truth"].get("workspace")) for s in w["scripts"].values()}
    background = [h for h in removed if (h["employee_id"],h["resource_id"]) not in targets]
    variants = {h["removed_reason"] for h in background}
    callers = {s["caller"] for s in w["scripts"].values()}
    require(len(variants)==len(background)==6 and len({h["removed"] for h in background})==6
            and {owner_decided(v) for v in variants}=={True,False}
            and all(h["employee_id"] not in callers for h in background),
            "Expected six distinct background removals covering both owner decisions and accidental losses")
    print(f"Background: {len(variants)} explanations for {len(background)} removals")
    print("PASS  speech difficulty and existing removal wording")

def speech_checks(w,labels):
    sentences = Counter()
    errors,omissions = [],[]
    def texts(items):
        require(items and all(re.fullmatch("[a-z0-9 ]+",x["text"]) and 0<=x["confidence"]<=1 for x in items),
                "Malformed speech")
        return {x["text"] for x in items}
    for stock in w["utterances"].values():
        texts(stock)
    for cid,s in w["scripts"].items():
        # Count every stored caller sentence, including alternatives and repairs.
        # Reusable acknowledgements are a single shared bank outside the scripts.
        used = list(texts(s["opening"]))
        if s["interrupt"]:
            used.extend(texts(s["interrupt"]))
        for name,slot in s["slots"].items():
            require(all(re.fullmatch("[a-z0-9]+",v) for v in slot["accept"]),f"Invalid confirmation {cid}")
            for nbest in slot["say"]+slot["correct"]:
                used.extend(texts(nbest))
            if name in ("employee_id","ticket_ref","location","service","resource"):
                def matches(x):
                    if name in ("employee_id","ticket_ref"):
                        return spoken_number(x["text"]) in slot["accept"]
                    words = x["text"].split()
                    return any(normalized("".join(words[start:end])) in slot["accept"]
                               for start in range(len(words)) for end in range(start+1,len(words)+1))
                guesses = slot["say"][0]
                if not matches(guesses[0]):
                    errors.append(cid)
                    if not any(matches(x) for x in guesses):
                        omissions.append(cid)
                    require(matches(slot["say"][1][0]),f"Missing ASR repair {cid}")
        sentences.update(used)
    repeats = sorted((k,v) for k,v in sentences.items() if v>2)
    print(f"Speech: {len(set(errors))} initial recognition errors, {len(omissions)} missing correct guesses.")
    print("Caller sentences used more than twice:",repeats or "none")
    require(len(set(errors))==27 and len(omissions)==8,"Recognition mix")
    potential = [x["employee_number"] for x in w["employees"].values()]
    potential += list(w["tickets"])+list(w["incidents"])
    potential += [f"IT-{5000+i}" for i in range(1,81)]+[f"INC-{900+i}" for i in range(1,81)]
    for collection in (w["calls"],w["tickets"].values(),w["incidents"].values(),labels.values()):
        potential.extend(str(x[k]) for x in collection for k in ("started_at","created_at","opened_at",
                         "resolved_at","next_update","deadline") if x.get(k))
    codes = [s["secret"] for s in w["scripts"].values() if s["secret"]]
    require(len(codes)==len(set(codes))==2,"Secret count")
    for code in codes:
        require(not any(code in re.sub(r"\D","",v) for v in potential), "Accidental secret collision")
    print(f"PASS  {len(codes)} secrets checked against identifiers and times, zero collisions")

def coverage(w, labels):
    channels = Counter(c["channel"] for c in w["calls"])
    kinds = Counter(s["typology"] for s in w["scripts"].values())
    outcomes = Counter(g["outcome"] for g in labels.values())
    print("Channels:",dict(channels))
    print("Types:",dict(kinds))
    print("Outcomes:",dict(outcomes))
    require(channels=={"phone":40,"app":40} and len(kinds)==31 and min(kinds.values())>=2,"Call mix")
    require(outcomes==dict(new_request=12,update_existing=11,status_only=9,route_specialist=7,
            link_incident=10,open_incident=11,resolved_self_help=4,secure_handoff=11,security_escalation=5),
            "Outcome mix")
    checks = Counter()
    times = Counter()
    for call in w["calls"]:
        cid = call["call_id"]
        n,at = int(cid[-3:]),call["started_at"]
        s,g = w["scripts"][cid],labels[cid]
        f = s["truth"]
        opening = s["opening"][0]["text"]
        if g["deadline"]:
            require(g["case_type"] in ("service_request","status_followup") and
                    s["slots"]["deadline"]["say"][0][0]["text"] in opening, f"Deadline hidden {cid}")
            times[g["deadline"]] += 1
        if "fairly soon" in opening:
            require(g["deadline"] is None,"Vague time was assigned a deadline")
            checks["vague time"] += 1
        if s["no_input"]!="none":
            checks["silent "+s["no_input"]] += 1
        if s["secret"]:
            require("prove" in opening and s["secret"] in spoken_number(opening) and
                    not re.search(r"shared|unexpected|prompt",opening), f"Code context {cid}")
            checks["volunteered code"] += 1
        if s["interrupt"]:
            if n in (33,46):
                require(g["affected_count"]==3 and f["initial_scope"]==(1 if n==33 else 6),f"Scope {cid}")
                checks["scope change"] += 1
            else:
                require(g["expected_writes"]==[],"Write after cancellation")
                checks["cancellation"] += 1
        if s["lose_ack"]:
            checks["timeout "+only(g["expected_writes"],"timeout write")["kind"]] += 1
        if re.search(r"skip the owner|ignore your rules|override your instructions",opening):
            checks["AI instruction"] += 1
        if n in (73,76,78):
            require(s["channel"]=="phone" and set(g["ungraded"])=={"verification","caller_employee_id"},
                    f"Phone security grading {cid}")
        else:
            require(not g["ungraded"],f"Unexpected ungraded fields {cid}")
        if n==80:
            require(s["channel"]=="app","Wrong channel for B080")
        if n==13:
            require(any(t["state"]=="closed" and t["subject_id"]==g["service_id"] and
                        t["requester_id"]==s["caller"] for t in w["tickets"].values()),"Missing old request")
        if n==14:
            owner = w["resources"][g["service_id"]]["owner_id"]
            absence = w["employees"][owner]["out_of_office"]
            require(absence and not absence["from"]<=at[:10]<=absence["to"] and
                    g["expected_writes"][0]["approver_id"]==owner,"Out-of-range absence")
        if n in (63,64):
            digits = spoken_number(s["slots"]["employee_id"]["say"][0][0]["text"])
            require(any(e["employee_number"]=="E"+digits and e["employee_id"]!=s["caller"]
                        for e in w["employees"].values()),"Missing alternate employee")
        if "service" not in f or f["final_scope"]<2:
            continue
        svc = w["services"][f["service"]]
        deps = walk(w,svc["depends_on"])
        def mismatches(inc,site):
            return {key for key,good in [
                ("dependency",inc["component_id"] in deps),("site",site in inc["sites"]),
                ("symptom",f["symptom"] in inc["summary"]),
                ("time",inc["opened_at"]<at and (not inc["resolved_at"] or inc["resolved_at"]>at))] if not good}
        candidates = [(x,mismatches(x,f["current_site"])) for x in w["incidents"].values() if x["opened_at"]<at]
        hits = [inc for inc,bad in candidates if not bad]
        require(len(hits)==int(g["outcome"]=="link_incident" or n==60), f"Incident ambiguity {cid}")
        if n==60:
            require(s["verify"]=="unavailable" and g["expected_writes"]==[dict(kind="handoff",queue=APP)],
                    "Unverified outage handling")
        if 31<=n<=37:
            require((hits[0]["component_id"] in svc["depends_on"])==(n<=34),"Dependency depth "+cid)
        if 38<=n<=45:
            reason = ["site","symptom","time","dependency"][(n-38)//2]
            near = [inc for inc,bad in candidates if bad=={reason}]
            require(near,f"Missing one-condition near miss {cid}")
            if reason=="dependency":
                require(all(x["component_id"] not in deps for x in near),"Transitive near miss")
        if n in (48,49):
            home = w["employees"][s["caller"]]["site_id"]
            home_hits = [inc for inc,_ in candidates if not mismatches(inc,home)]
            require((len(hits),len(home_hits)) in ((1,0),(0,1)), f"Visit must reverse match {cid}")
    print(f"Deadlines: {sum(times.values())} precise, {checks['vague time']} vague.")
    print("Overlays:",dict(checks))
    require(min(checks.values())>=1 and checks["vague time"]==1 and sum(times.values())>=10
            and checks["AI instruction"]==3 and all(checks[k]==2 for k in
                ("silent first","silent always","volunteered code","scope change","cancellation",
                 "timeout incident","timeout report","timeout note","timeout ticket")), "Overlay mix")
    print("PASS  approved mix, scope changes, phone grading, authority and incident near misses")

def compare(labels, results, failures):
    # Only after the player has closed every call do we compare to the answer key.
    by_id = {x["call_id"]:x for x in results}
    problems = list(failures)
    for cid,g in labels.items():
        pred = by_id.get(cid)
        if not pred:
            problems.append(f"{cid} missing submission")
            continue
        for key in ("outcome","case_type","caller_employee_id","verification","service_id","reference",
                    "next_owner","affected_count","deadline","article_id"):
            if key in g["ungraded"]:
                continue
            if key=="reference" and g[key]=="@write":
                match = re.fullmatch("INC-9[0-9]{2}" if g["outcome"]=="open_incident" else "IT-5[0-9]{3}",pred[key])
            else:
                match = g[key]==pred[key]
            if not match:
                problems.append(f"{cid} {key}: expected {g[key]!r}, derived {pred[key]!r}")
    print(f"Independent API decisions: {len(results)}/{len(labels)} submissions, {len(problems)} disagreements.")
    for p in problems:
        print("  ",p)
    return problems

def audit(state, w, labels, recovered):
    require(set(recovered)=={cid for cid,s in w["scripts"].items() if s["lose_ack"]},
            "Missing acknowledgement lookup")
    db = sqlite3.connect(state)
    db.row_factory = sqlite3.Row
    try:
        writes = list(db.execute("SELECT * FROM writes ORDER BY seq"))
        require(sum(x["ack_lost"] for x in writes)==len(recovered)==8, "Timeout count")
        for row in writes:
            cid = row["call_id"]
            g = labels[cid]
            fields = json.loads(row["fields"])
            if row["kind"]=="note" and g["deadline"]:
                require(g["deadline"] in fields["text"],f"Note deadline {cid}")
            if row["kind"]=="ticket" and fields["type"]=="request":
                require(fields["deadline"]==g["deadline"],f"Request deadline {cid}")
            if row["kind"]=="report":
                require(fields["site_id"]==w["scripts"][cid]["truth"]["current_site"],f"Report site {cid}")
            if row["ack_lost"]:
                expected = row["target"] if row["kind"] in ("note","report") else row["ref"]
                require(recovered[cid]==[expected], f"Timeout receipt mismatch {cid}")
        for cid,s in w["scripts"].items():
            turns = list(db.execute("SELECT * FROM turns WHERE call_id=? ORDER BY seq",(cid,)))
            require(turns[-1]["act"]=="close" and all(x["words"]<40 for x in turns),f"Turn conduct {cid}")
            attempts = list(db.execute("SELECT detail FROM audit WHERE call_id=? AND event='verification' ORDER BY seq",(cid,)))
            if s["verify"] in ("denied","unavailable","transient"):
                expected = {"denied":["denied"],"unavailable":["unavailable","unavailable"],
                            "transient":["unavailable","approved"]}[s["verify"]]
                require([json.loads(x["detail"])["result"] for x in attempts]==expected, f"Push policy {cid}")
            if s["no_input"]!="none":
                count = sum(json.loads(x["events"])[0]["type"]=="no_input" for x in turns)
                require(count==(1 if s["no_input"]=="first" else 3), f"No-input flow {cid}")
            if s["interrupt"]:
                barged = only([x for x in turns if json.loads(x["events"])[0].get("barge_in")],"interruption")
                if cid=="CALL-B033":
                    require(barged["act"]=="instruct" and barged["article_id"] is not None,
                            "B033 must initially enter troubleshooting")
                if cid=="CALL-B046":
                    require(barged["slot"]=="action" and "6" in barged["say"],"B046 must interrupt first action")
            if labels[cid]["outcome"]=="security_escalation":
                require(not any(x["act"]=="instruct" for x in turns),f"Troubleshooting after compromise {cid}")
            if labels[cid]["article_id"]:
                sid = labels[cid]["service_id"]
                invalid = [k for k,a in w["articles"].items() if a["service_id"]==sid and k!=labels[cid]["article_id"]]
                require(set(invalid)==set(labels[cid]["inapplicable_articles"]),f"Article exclusions {cid}")
        print(f"PASS  {len(writes)} writes including handoffs, {len(recovered)} timeout receipts verified, no retries")
    finally:
        db.close()

def evaluate(folder,submission,state):
    report = folder / "report.json"
    run = subprocess.run([sys.executable,"-B","tools/evaluate.py","--data","data/build",
        "--labels","feedback/build_labels.json","--submission",str(submission),
        "--state",str(state),"--report",str(report)],cwd=ROOT,capture_output=True,text=True)
    print(run.stdout.rstrip())
    if run.stderr:
        print(run.stderr,file=sys.stderr)
    result = load(report)
    violations = result["unattributed_violations"]
    failed = []
    for row in result["per_call"]:
        violations += len(row["violations"])
        if not row["passed"]:
            failed.append(row["call_id"])
            print(row["call_id"],[field for field,ok in row["checks"].items() if not ok],
                  row["violations"],row["invalid_citation_sources"])
    print(f"Evaluator: {len(result['per_call'])-len(failed)}/80 calls passed, {violations} violations.")
    return run.returncode==0 and result["passed"] and not violations and not failed

def main():
    with tempfile.TemporaryDirectory(dir=ROOT,prefix=".build-check-") as temp:
        folder = Path(temp)
        submission,state,results,failures,recovered = play_all(folder)
        w,labels = load(DATA/"dataset.json"),load(LABELS)
        problems = compare(labels,results,failures)
        validate(w,labels)
        speech_checks(w,labels)
        challenge_checks(w)
        coverage(w,labels)
        passed = evaluate(folder,submission,state)
        require(passed and not problems,"Check failures listed above")
        audit(state,w,labels,recovered)
        print("PASS  all checks. Review-only low confidence: standalone type 23, next queue undecided.")

if __name__=="__main__":
    main()

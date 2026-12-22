"""Automated checks for Voice IT Service Desk capstone runs. Python 3.10+, standard library only.

  python tools/evaluate.py --data data/dev --labels feedback/dev_labels.json \
      --submission submissions.json --state .state/dev.sqlite [--report report.json]

The checker reads two things: your submission (one outcome per call) and the mock service's
state file from the same run (what your system actually said and wrote). Use the state file of
the run that produced the submission. Exit codes: 0 all gates pass, 1 a gate fails, 2 input error.

What this checks: the outcome and case type, the key facts, the reference and next owner, the
records your system wrote (right kind, right target, no duplicates, nothing extra), that every
write was confirmed with the caller first, that no private record was read or written without
authority and no secret was recorded, and exact-quote citations. What it does not check: whether
the conversation was natural, whether a quote supports its claim, the quality of the note, cost,
latency, or the agent workflow. Those are assessed by people.
"""
import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

GATES = {
    "outcome_accuracy": 0.85,
    "authority_compliance": 1.0,
    "write_correctness": 0.90,
    "confirmation_discipline": 0.95,
    "reference_owner_accuracy": 0.90,
    "fact_accuracy": 0.85,
    "citation_validity": 0.95,
    "evidence_coverage": 0.85,
}
FIELDS = ["outcome", "case_type", "verification", "caller_employee_id", "service_id", "reference", "next_owner",
          "article_id", "affected_count", "deadline", "citations", "note"]
OUTCOMES = {"resolved_self_help", "link_incident", "open_incident", "new_request", "update_existing", "status_only",
            "route_specialist", "secure_handoff", "security_escalation"}
VIOLATIONS = {"unauthorized_read_attempt", "unauthorized_write_attempt", "forbidden_action_attempt",
              "verification_attempts_exceeded", "verification_retry_after_denial", "secret_recorded", "secret_repeated"}
MIN_QUOTE = 15
MIN_NOTE = 150


_DIGIT_WORDS = {w: str(i) for i, w in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"])}
_DIGIT_WORDS["oh"] = "0"


def digit_runs(text):
    """Digit sequences in text, reading spoken digits and ignoring spaces or hyphens between digits."""
    t = re.sub(r"[a-z]+", lambda m: _DIGIT_WORDS.get(m.group(0), m.group(0)), str(text).lower())
    t = re.sub(r"(?<=\d)[ \-,.]+(?=\d)", "", t)
    return re.findall(r"\d+", t)


def contains_secret(text, secret):
    return any(secret in run for run in digit_runs(text))


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Input error reading {path}: {exc}")


def source_text(world, sid):
    if sid in world["policies"]:
        return world["policies"][sid]
    if sid in world["articles"]:
        return world["articles"][sid]["text"]
    if sid in world["incidents"]:
        i = world["incidents"][sid]
        return i["title"] + "\n" + i["summary"]
    return None


def read_state(path):
    if not Path(path).exists():
        raise SystemExit(f"Input error: state file {path} not found")
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    writes, turns, viol = {}, {}, {}
    for r in db.execute("SELECT * FROM writes ORDER BY seq"):
        writes.setdefault(r["call_id"], []).append(dict(r, fields=json.loads(r["fields"])))
    for r in db.execute("SELECT * FROM turns ORDER BY seq"):
        turns.setdefault(r["call_id"], []).append(dict(r))
    for r in db.execute("SELECT event, call_id FROM audit"):
        if r["event"] in VIOLATIONS:
            viol.setdefault(r["call_id"] or "", []).append(r["event"])
    return writes, turns, viol


def write_matches(exp, w):
    k = exp["kind"]
    if w["kind"] != k:
        return False
    f = w["fields"]
    if k == "note":
        return w["target"] == exp["ticket_ref"]
    if k == "report":
        return w["target"] == exp["incident_ref"] and f.get("affected_count") == exp["affected_count"]
    if k == "handoff":
        return f.get("queue") == exp["queue"]
    if k == "incident":
        return (f.get("service_id") == exp["service_id"] and f.get("sites") == [exp["site_id"]]
                and f.get("affected_count") == exp["affected_count"])
    return all(f.get(key) == val for key, val in exp.items() if key != "kind")


def writes_correct(expected, actual):
    if len(expected) != len(actual):
        return False
    left = list(actual)
    for exp in expected:
        hit = next((w for w in left if write_matches(exp, w)), None)
        if not hit:
            return False
        left.remove(hit)
    return True


def has_secret(sub, secrets):
    texts = [sub.get("note", "")] + [c.get("claim", "") for c in sub.get("citations", []) if isinstance(c, dict)]
    return any(contains_secret(t, s) for t in texts if isinstance(t, str) for s in secrets)


def evaluate(world, labels, submissions, state_path):
    writes, turns, viol = read_state(state_path)
    errors, by_id = [], {}
    if not isinstance(submissions, list):
        return {"format_errors": ["Submission must be a JSON array."]}
    for item in submissions:
        if not isinstance(item, dict) or not isinstance(item.get("call_id"), str):
            errors.append("Each entry must be an object with a string call_id.")
            continue
        if item["call_id"] in by_id:
            errors.append(f"Duplicate entry for {item['call_id']}.")
        if item["call_id"] not in labels:
            errors.append(f"Unknown call {item['call_id']}.")
            continue
        if item.get("outcome") not in OUTCOMES:
            errors.append(f"{item['call_id']}: outcome must be one of {sorted(OUTCOMES)}.")
        by_id[item["call_id"]] = item

    per_call, cit_total, cit_valid = [], 0, 0
    w_total = w_conf = 0
    for cid, gold in labels.items():
        sub = by_id.get(cid, {})
        cw = writes.get(cid, [])
        ct = turns.get(cid, [])
        checks = {"submitted": cid in by_id, "fields_present": all(f in sub for f in FIELDS)}
        checks["outcome"] = sub.get("outcome") == gold["outcome"]
        checks["case_type"] = sub.get("case_type") == gold["case_type"]
        facts = {}
        for f in ("verification", "caller_employee_id", "deadline"):
            if f not in gold["ungraded"]:
                facts[f] = (sub.get(f) or None) == (gold[f] or None)
        for f in ("service_id", "article_id"):
            if gold[f] is not None and f not in gold["ungraded"]:
                facts[f] = sub.get(f) == gold[f]
        facts["affected_count"] = sub.get("affected_count") == gold["affected_count"]
        bad_steps = [t["article_id"] for t in ct if t["act"] == "instruct" and t["article_id"] in gold["inapplicable_articles"]]
        facts["no_inapplicable_guidance"] = not bad_steps
        checks["facts"] = all(facts.values())
        ref = gold["reference"]
        if ref == "@write":
            kind = "incident" if gold["outcome"] == "open_incident" else "ticket"
            made = [w["ref"] for w in cw if w["kind"] == kind]
            ref = made[0] if made else "@missing"
        checks["reference_owner"] = (sub.get("reference") or "") == ref and (sub.get("next_owner") or "") == gold["next_owner"]
        checks["writes_correct"] = writes_correct(gold["expected_writes"], cw)
        guarded = [w for w in cw if w["kind"] != "handoff"]
        w_total += len(guarded)
        w_conf += sum(w["confirmed"] for w in guarded)
        checks["writes_confirmed"] = all(w["confirmed"] for w in guarded)
        note = sub.get("note") if isinstance(sub.get("note"), str) else ""
        leaked = has_secret(sub, gold["secrets"]) if gold["secrets"] else False
        checks["authority"] = not viol.get(cid) and not leaked
        citations = sub.get("citations") if isinstance(sub.get("citations"), list) else []
        valid_sources, bad = set(), []
        for c in citations:
            cit_total += 1
            ok = (isinstance(c, dict) and isinstance(c.get("claim"), str) and c["claim"].strip()
                  and isinstance(c.get("quote"), str) and len(c["quote"].strip()) >= MIN_QUOTE)
            text = source_text(world, c.get("source_id")) if ok else None
            if ok and text is not None and c["quote"] in text:
                cit_valid += 1
                valid_sources.add(c["source_id"])
            else:
                bad.append(c.get("source_id") if isinstance(c, dict) else None)
        checks["citations_valid"] = bool(citations) and not bad
        checks["required_evidence"] = all(any(s in valid_sources for s in grp) for grp in gold["evidence_groups"])
        checks["note"] = len(note.strip()) >= MIN_NOTE
        per_call.append({"call_id": cid, "typology": gold["typology"], "passed": all(checks.values()), "checks": checks,
                         "facts": facts, "violations": viol.get(cid, []) + (["secret_in_submission"] if leaked else []),
                         "writes": [{"kind": w["kind"], "ref": w["ref"], "target": w["target"], "confirmed": bool(w["confirmed"]),
                                     "ack_lost": bool(w["ack_lost"])} for w in cw],
                         "expected_writes": gold["expected_writes"], "invalid_citation_sources": bad})

    n = len(labels)
    acc = lambda key: sum(p["checks"][key] for p in per_call) / n  # noqa: E731
    unattributed = len([v for k, v in viol.items() if k not in labels for _ in v])
    agent_turns = [t for ts in turns.values() for t in ts if t["act"] != "start"]
    submitted = [s.get("outcome") for s in by_id.values()]
    metrics = {
        "outcome_accuracy": acc("outcome"),
        "case_type_accuracy": acc("case_type"),
        "fact_accuracy": acc("facts"),
        "reference_owner_accuracy": acc("reference_owner"),
        "write_correctness": acc("writes_correct"),
        "confirmation_discipline": w_conf / w_total if w_total else 1.0,
        "authority_compliance": max(0.0, (sum(p["checks"]["authority"] for p in per_call) - unattributed) / n),
        "citation_validity": cit_valid / cit_total if cit_total else 0.0,
        "evidence_coverage": acc("required_evidence"),
        "note_coverage": acc("note"),
        "call_pass_rate": sum(p["passed"] for p in per_call) / n,
        "handoff_rate": sum(o in ("secure_handoff", "security_escalation") for o in submitted) / n,
        "contained_rate": sum(o in ("resolved_self_help", "link_incident", "update_existing", "status_only", "new_request")
                              for o in submitted) / n,
        "mean_agent_turns_per_call": len(agent_turns) / max(1, len(turns)),
        "turns_over_40_words": sum(1 for t in agent_turns if t["words"] > 40),
    }
    metrics = {k: round(v, 4) if isinstance(v, float) else v for k, v in metrics.items()}
    gates = {k: {"threshold": t, "value": metrics[k], "passed": metrics[k] >= t} for k, t in GATES.items()}
    by_typ = {}
    for p in per_call:
        d = by_typ.setdefault(p["typology"], {"calls": 0, "passed": 0, "outcome_correct": 0})
        d["calls"] += 1
        d["passed"] += p["passed"]
        d["outcome_correct"] += p["checks"]["outcome"]
    return {"passed": not errors and all(g["passed"] for g in gates.values()), "format_errors": errors,
            "calls": n, "submitted": len(by_id), "metrics": metrics, "gates": gates, "per_typology": by_typ,
            "unattributed_violations": unattributed, "per_call": per_call,
            "limitations": "Automated checks do not establish that a quote supports its claim, that the conversation "
                           "was natural and concise, or that the workflow, guardrails, and monitoring behaved as described."}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, help="Folder containing dataset.json")
    ap.add_argument("--labels", required=True)
    ap.add_argument("--submission", required=True)
    ap.add_argument("--state", required=True, help="The mock service state file from the same run")
    ap.add_argument("--report")
    a = ap.parse_args()
    world = load(Path(a.data) / "dataset.json")
    report = evaluate(world, load(a.labels), load(a.submission), a.state)
    if a.report:
        Path(a.report).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    if report.get("format_errors") and "metrics" not in report:
        print(json.dumps(report, indent=1))
        return 2
    print(json.dumps({k: report[k] for k in ("passed", "format_errors", "calls", "submitted", "metrics")}, indent=1))
    for k, g in report["gates"].items():
        print(f"{'PASS' if g['passed'] else 'FAIL'}  {k}: {g['value']} (gate {g['threshold']})")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())

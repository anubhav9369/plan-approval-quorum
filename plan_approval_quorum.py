#!/usr/bin/env python3
"""Check whether each step of an inspectable plan has met its approval quorum.

A single "approve" is enough for a reversible step, but an irreversible
step should need more than one pair of eyes. This tool reads a plan
(each step may declare a `quorum`, `required_roles` and who proposed it)
and an approval trace (JSONL decision events), and reports per step:

- how many *distinct* approvers count (the same person approving twice
  still counts once),
- whether a standing rejection vetoes the step,
- which required roles are still missing an approver,
- approvals that do not count: self-approvals by the step's proposer,
  and approvals given before the step was last sent back for refinement
  (a refine resets the count; the changed step needs fresh eyes).

Verdict: QUORUM_MET / BLOCKED / PENDING.
Exit codes: 0 quorum met, 1 blocked, 2 pending, 3 invalid input.

Part of the trustworthy-agentic-AI series for BITS-RMIT project
BRJP26100123 (explainability and human-in-the-loop control).
"""
import argparse
import json
import sys

APPROVE = {"approve", "approved", "approval"}
REJECT = {"reject", "rejected", "rejection"}
REFINE = {"refine", "refined", "refinement", "changes_requested"}


class InvalidInput(Exception):
    pass


def load_plan(path):
    try:
        with open(path, encoding="utf-8") as f:
            plan = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise InvalidInput(f"cannot read plan {path}: {e}")
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        raise InvalidInput("plan must have a non-empty 'steps' list")
    seen = set()
    for step in steps:
        if not isinstance(step, dict) or not step.get("id"):
            raise InvalidInput("every step needs an 'id'")
        if step["id"] in seen:
            raise InvalidInput(f"duplicate step id: {step['id']}")
        seen.add(step["id"])
        quorum = step.get("quorum", 2 if step.get("irreversible") else 1)
        if not isinstance(quorum, int) or isinstance(quorum, bool) or quorum < 1:
            raise InvalidInput(f"step {step['id']}: quorum must be a positive integer")
        step["quorum"] = quorum
        roles = step.get("required_roles", [])
        if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
            raise InvalidInput(f"step {step['id']}: required_roles must be a list of strings")
    return plan


def load_trace(path):
    events = []
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError as e:
        raise InvalidInput(f"cannot read trace {path}: {e}")
    for lineno, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as e:
            raise InvalidInput(f"trace line {lineno}: invalid JSON ({e})")
        if not isinstance(event, dict) or not event.get("step_id") or not event.get("kind"):
            raise InvalidInput(f"trace line {lineno}: needs step_id and kind")
        events.append(event)
    events.sort(key=lambda e: str(e.get("ts", "")))
    return events


def evaluate(plan, events):
    steps = {s["id"]: s for s in plan["steps"]}
    warnings = []
    # Per step: last refine position, then each actor's latest stance after it.
    state = {sid: {"epoch": -1, "stances": {}, "ignored": []} for sid in steps}
    for idx, event in enumerate(events):
        kind = str(event["kind"]).lower()
        sid = event["step_id"]
        if sid not in steps:
            if kind in APPROVE | REJECT | REFINE:
                warnings.append(f"decision for step '{sid}' which is not in the plan")
            continue
        if kind in REFINE:
            st = state[sid]
            stale = [a for a, s in st["stances"].items() if s["kind"] == "approve"]
            if stale:
                st["ignored"].append(
                    f"{len(stale)} approval(s) before the last refine no longer count "
                    f"({', '.join(sorted(stale))})")
            st["epoch"] = idx
            st["stances"] = {}
        elif kind in APPROVE or kind in REJECT:
            actor = event.get("actor")
            if not actor:
                warnings.append(f"step {sid}: anonymous {kind} does not count")
                continue
            state[sid]["stances"][actor] = {
                "kind": "approve" if kind in APPROVE else "reject",
                "role": event.get("role"),
                "ts": event.get("ts"),
            }

    report_steps = []
    for step in plan["steps"]:
        sid = step["id"]
        st = state[sid]
        approvers, vetoes, ignored = [], [], list(st["ignored"])
        for actor, stance in sorted(st["stances"].items()):
            if stance["kind"] == "reject":
                vetoes.append(actor)
            elif step.get("proposed_by") and actor == step["proposed_by"]:
                ignored.append(f"self-approval by proposer '{actor}' does not count")
            else:
                approvers.append({"actor": actor, "role": stance["role"]})
        covered_roles = {a["role"] for a in approvers if a["role"]}
        missing_roles = [r for r in step.get("required_roles", []) if r not in covered_roles]
        if vetoes:
            status = "BLOCKED"
        elif len(approvers) >= step["quorum"] and not missing_roles:
            status = "QUORUM_MET"
        else:
            status = "PENDING"
        report_steps.append({
            "id": sid,
            "title": step.get("title", ""),
            "irreversible": bool(step.get("irreversible")),
            "quorum": step["quorum"],
            "approvals": len(approvers),
            "approvers": approvers,
            "vetoes": vetoes,
            "missing_roles": missing_roles,
            "ignored": ignored,
            "status": status,
        })

    if any(s["status"] == "BLOCKED" for s in report_steps):
        verdict = "BLOCKED"
    elif all(s["status"] == "QUORUM_MET" for s in report_steps):
        verdict = "QUORUM_MET"
    else:
        verdict = "PENDING"
    return {"plan_id": plan.get("plan_id"), "title": plan.get("title", ""),
            "verdict": verdict, "steps": report_steps, "warnings": warnings}


def render(report):
    lines = [f"# Approval quorum — {report['title'] or report['plan_id'] or 'plan'}",
             "", f"Verdict: **{report['verdict']}**", ""]
    for s in report["steps"]:
        mark = {"QUORUM_MET": "✅", "BLOCKED": "⛔", "PENDING": "⏳"}[s["status"]]
        who = ", ".join(a["actor"] + (f" ({a['role']})" if a["role"] else "")
                        for a in s["approvers"]) or "none yet"
        lines.append(f"- {mark} `{s['id']}` {s['title']} — {s['approvals']}/{s['quorum']} "
                     f"approvals ({who})")
        if s["vetoes"]:
            lines.append(f"  - vetoed by: {', '.join(s['vetoes'])}")
        if s["missing_roles"]:
            lines.append(f"  - still needs an approver with role: {', '.join(s['missing_roles'])}")
        for note in s["ignored"]:
            lines.append(f"  - ignored: {note}")
    for w in report["warnings"]:
        lines.append(f"- ⚠️ {w}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("plan")
    parser.add_argument("trace")
    parser.add_argument("--json", action="store_true", help="emit the report as JSON")
    parser.add_argument("--out", help="also write the Markdown report to this path")
    args = parser.parse_args(argv)
    try:
        report = evaluate(load_plan(args.plan), load_trace(args.trace))
    except InvalidInput as e:
        print(f"invalid input: {e}", file=sys.stderr)
        return 3
    text = render(report)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    print(json.dumps(report, indent=2) if args.json else text, end="" if not args.json else "\n")
    return {"QUORUM_MET": 0, "BLOCKED": 1, "PENDING": 2}[report["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())

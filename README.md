# plan-approval-quorum

Check whether each step of an inspectable plan has met its **approval
quorum** — how many distinct people must say yes before the step may
run, and whether the approval trace actually contains that many.

Part of the trustworthy-agentic-AI series for BITS-RMIT project
BRJP26100123 (explainability and human-in-the-loop control). One
approval is fine for a reversible step; an irreversible one deserves
more than one pair of eyes.

## Usage

```bash
python3 plan_approval_quorum.py examples/plan.json examples/trace.jsonl
python3 plan_approval_quorum.py examples/plan.json examples/trace.jsonl --json
python3 plan_approval_quorum.py examples/plan.json examples/trace.jsonl --out quorum.md
```

## How it decides

- Each step declares a `quorum` (default 1, or 2 when the step is
  `irreversible`) and optionally `required_roles` — roles that must
  each have at least one approver, e.g. `finance` on a refund.
- Approvals count per **distinct actor**: the same person approving
  twice still counts once. An actor's latest stance wins, so an
  approver who later rejects becomes a veto, and a rejecter who later
  approves lifts their own veto.
- A standing rejection **vetoes** the step (`BLOCKED`), however many
  approvals it has.
- A `refine` event resets the step: approvals given before it were for
  the old version and no longer count.
- **Self-approval does not count**: an approval by the step's
  `proposed_by` actor is listed as ignored, never silently dropped.
  Anonymous decisions do not count either.
- Verdict: `QUORUM_MET` when every step has its quorum and roles,
  `BLOCKED` when any step is vetoed, otherwise `PENDING`.
- Exit codes: `0` quorum met, `1` blocked, `2` pending, `3` invalid input.

## Example

`examples/` holds a three-step refund plan. Step `s3` (send the
refund) is irreversible, needs 2 approvals including a `finance`
approver, and was proposed by the agent — so the agent's own approval
is ignored, one human approval is not enough, and the report says
`PENDING` with the missing role named. See `examples/quorum.md`.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

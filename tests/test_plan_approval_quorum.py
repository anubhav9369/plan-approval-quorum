import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import plan_approval_quorum as q


def plan(steps):
    for s in steps:
        s.setdefault("quorum", 2 if s.get("irreversible") else 1)
    return {"plan_id": "t", "title": "T", "steps": steps}


def ev(step, kind, actor=None, role=None, ts="2026-12-15T09:00:00+05:30"):
    e = {"ts": ts, "step_id": step, "kind": kind}
    if actor:
        e["actor"] = actor
    if role:
        e["role"] = role
    return e


class QuorumTests(unittest.TestCase):
    def test_single_approval_meets_default_quorum(self):
        r = q.evaluate(plan([{"id": "s1"}]), [ev("s1", "approve", "a")])
        self.assertEqual(r["verdict"], "QUORUM_MET")

    def test_irreversible_defaults_to_quorum_two(self):
        r = q.evaluate(plan([{"id": "s1", "irreversible": True}]),
                       [ev("s1", "approve", "a")])
        self.assertEqual(r["steps"][0]["quorum"], 2)
        self.assertEqual(r["verdict"], "PENDING")

    def test_same_actor_twice_counts_once(self):
        r = q.evaluate(plan([{"id": "s1", "quorum": 2}]),
                       [ev("s1", "approve", "a"), ev("s1", "approve", "a")])
        self.assertEqual(r["steps"][0]["approvals"], 1)
        self.assertEqual(r["verdict"], "PENDING")

    def test_two_distinct_actors_meet_quorum(self):
        r = q.evaluate(plan([{"id": "s1", "quorum": 2}]),
                       [ev("s1", "approve", "a"), ev("s1", "approve", "b")])
        self.assertEqual(r["verdict"], "QUORUM_MET")

    def test_rejection_vetoes_despite_quorum(self):
        r = q.evaluate(plan([{"id": "s1", "quorum": 2}]),
                       [ev("s1", "approve", "a"), ev("s1", "approve", "b"),
                        ev("s1", "reject", "c")])
        self.assertEqual(r["verdict"], "BLOCKED")
        self.assertEqual(r["steps"][0]["vetoes"], ["c"])

    def test_rejecter_who_later_approves_lifts_veto(self):
        r = q.evaluate(plan([{"id": "s1"}]),
                       [ev("s1", "reject", "a", ts="2026-12-15T09:00:00+05:30"),
                        ev("s1", "approve", "a", ts="2026-12-15T10:00:00+05:30")])
        self.assertEqual(r["verdict"], "QUORUM_MET")

    def test_refine_resets_earlier_approvals(self):
        r = q.evaluate(plan([{"id": "s1", "quorum": 2}]),
                       [ev("s1", "approve", "a"), ev("s1", "approve", "b"),
                        ev("s1", "refine", "a"), ev("s1", "approve", "a")])
        self.assertEqual(r["steps"][0]["approvals"], 1)
        self.assertEqual(r["verdict"], "PENDING")
        self.assertTrue(any("refine" in n for n in r["steps"][0]["ignored"]))

    def test_self_approval_does_not_count(self):
        r = q.evaluate(plan([{"id": "s1", "proposed_by": "agent"}]),
                       [ev("s1", "approve", "agent")])
        self.assertEqual(r["steps"][0]["approvals"], 0)
        self.assertEqual(r["verdict"], "PENDING")
        self.assertTrue(any("self-approval" in n for n in r["steps"][0]["ignored"]))

    def test_required_role_missing_keeps_pending(self):
        r = q.evaluate(plan([{"id": "s1", "quorum": 2, "required_roles": ["finance"]}]),
                       [ev("s1", "approve", "a"), ev("s1", "approve", "b", role="support")])
        self.assertEqual(r["steps"][0]["missing_roles"], ["finance"])
        self.assertEqual(r["verdict"], "PENDING")

    def test_required_role_covered(self):
        r = q.evaluate(plan([{"id": "s1", "quorum": 2, "required_roles": ["finance"]}]),
                       [ev("s1", "approve", "a"), ev("s1", "approve", "b", role="finance")])
        self.assertEqual(r["verdict"], "QUORUM_MET")

    def test_anonymous_and_unknown_step_warn(self):
        r = q.evaluate(plan([{"id": "s1"}]),
                       [ev("s1", "approve"), ev("sX", "approve", "a")])
        self.assertEqual(r["steps"][0]["approvals"], 0)
        self.assertEqual(len(r["warnings"]), 2)

    def test_invalid_inputs_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "bad.json")
            with open(bad, "w") as f:
                json.dump({"steps": [{"id": "s1", "quorum": 0}]}, f)
            with self.assertRaises(q.InvalidInput):
                q.load_plan(bad)
            good_plan = os.path.join(d, "plan.json")
            trace = os.path.join(d, "trace.jsonl")
            with open(good_plan, "w") as f:
                json.dump({"steps": [{"id": "s1"}]}, f)
            with open(trace, "w") as f:
                f.write('{"step_id": "s1", "kind": "approve", "actor": "a"}\n')
            self.assertEqual(q.main([good_plan, trace, "--json"]), 0)
            self.assertEqual(q.main([bad, trace]), 3)


if __name__ == "__main__":
    unittest.main()

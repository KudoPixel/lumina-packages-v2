"""Scheduling invariants for independently published recipes."""
import sys
import time
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from scheduler import schedule


class FakeGitHub:
    def __init__(self, outcomes=None, rejected=()):
        self.outcomes = outcomes or {}
        self.rejected = set(rejected)
        self.runs = {}
        self.dispatched = []
        self.cancelled = []
        self.peak = 0

    def dispatch(self, node, key):
        self.dispatched.append(node)
        if node in self.rejected:
            raise RuntimeError("dispatch rejected")
        run_id = len(self.dispatched)
        self.runs[run_id] = node
        self.peak = max(self.peak, len(self.runs))
        return run_id

    def results(self, ids):
        result = {}
        for run_id in list(ids):
            node = self.runs.pop(run_id)
            result[run_id] = {"status": "completed",
                              "conclusion": self.outcomes.get(node, "success")}
        return result

    def outstanding(self, current_only=False):
        return dict(self.runs)

    def cancel(self, run_id):
        self.cancelled.append(run_id)


class SchedulerTests(unittest.TestCase):
    def run_plan(self, dependencies, client, limit=12):
        tasks = dict.fromkeys(dependencies, "key")
        return schedule(tasks, dependencies, client, time.monotonic() + 30,
                        limit=limit, pause=lambda _: None)

    def test_dependencies_wait_for_publication(self):
        base, dependent = ("arm", "z-base"), ("arm", "a-dependent")
        client = FakeGitHub()
        result = self.run_plan({base: set(), dependent: {base}}, client)
        self.assertEqual(client.dispatched, [base, dependent])
        self.assertEqual(result, {base: "success", dependent: "success"})

    def test_failed_dependency_does_not_block_independent_recipe(self):
        base, dep, leaf, other = (("arm", n) for n in ("base", "dep", "leaf", "other"))
        client = FakeGitHub({base: "failure"})
        result = self.run_plan({base: set(), dep: {base}, leaf: {dep}, other: set()}, client)
        self.assertEqual(set(client.dispatched), {base, other})
        self.assertEqual(result, {base: "failure", dep: "blocked", leaf: "blocked",
                                  other: "success"})

    def test_dispatch_failure_is_isolated(self):
        base, dep, other = (("arm", n) for n in ("base", "dep", "other"))
        client = FakeGitHub(rejected={base})
        result = self.run_plan({base: set(), dep: {base}, other: set()}, client)
        self.assertEqual(result[base], "dispatch_failed")
        self.assertEqual(result[dep], "blocked")
        self.assertEqual(result[other], "success")

    def test_bounded_parallelism_across_profiles(self):
        nodes = {(profile, str(n)): set() for profile in ("arm", "x86") for n in range(5)}
        client = FakeGitHub()
        result = self.run_plan(nodes, client, limit=3)
        self.assertEqual(len(result), 10)
        self.assertEqual(client.peak, 3)

    def test_empty_plan(self):
        self.assertEqual(self.run_plan({}, FakeGitHub()), {})

    def test_cycle_is_rejected(self):
        a, b = ("arm", "a"), ("arm", "b")
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.run_plan({a: {b}, b: {a}}, FakeGitHub())

    def test_unselected_dependency_is_rejected(self):
        a, b = ("arm", "a"), ("arm", "b")
        with self.assertRaisesRegex(ValueError, "unselected"):
            self.run_plan({a: {b}}, FakeGitHub())

    def test_expired_scheduler_cancels_active_runs(self):
        a = ("arm", "a")
        client = FakeGitHub()
        with self.assertRaises(TimeoutError):
            schedule({a: "key"}, {a: set()}, client, time.monotonic() + 0.1,
                     pause=lambda _: time.sleep(0.2))
        self.assertEqual(client.cancelled, [1])


if __name__ == "__main__":
    unittest.main()

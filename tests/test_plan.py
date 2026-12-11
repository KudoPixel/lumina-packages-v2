"""Publication planning invariants."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from plan import build_selection, recovery_selection, publication_state, package_caches, cache_key


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.graph = {"base": [], "failed": [], "ready": [],
                      "dependent": ["base"], "blocked": ["failed"]}
        self.pending = dict.fromkeys(self.graph, True)

    def test_normal_build_scope(self):
        self.assertEqual(build_selection(self.pending, self.graph, {"base"}, True),
                         {"base", "dependent"})

    def test_named_dispatch(self):
        self.assertEqual(build_selection(self.pending, self.graph, {"dependent"}, False),
                         {"base", "dependent"})

    def test_recovery_does_not_schedule_failed_dependencies(self):
        self.assertEqual(recovery_selection(self.pending, self.graph, set(),
                                           {"ready", "blocked"}), {"ready"})

    def test_recovery_dependency_chain(self):
        self.assertEqual(recovery_selection(self.pending, self.graph, set(),
                                           {"base", "dependent"}), {"base", "dependent"})

    def test_recovery_waits_for_selected_build(self):
        self.assertEqual(recovery_selection(self.pending, self.graph, {"base"},
                                           {"dependent"}), {"dependent"})

    def test_published_dependency_and_recipe(self):
        self.pending["base"] = False
        self.assertEqual(recovery_selection(self.pending, self.graph, set(),
                                           {"base", "dependent"}), {"dependent"})
        self.assertEqual(build_selection(self.pending, self.graph, {"base"}, True), set())

    def test_release_states(self):
        files = ["a.pkg.tar.zst", "b.pkg.tar.zst"]
        assets = {name + suffix for name in files for suffix in ("", ".sig")}
        self.assertEqual(publication_state(files, assets, set(files)), (False, True))
        self.assertEqual(publication_state(files, assets, {files[0]}), (True, True))
        self.assertEqual(publication_state(files, assets - {files[1] + ".sig"}, set(files)),
                         (True, False))

    @patch.dict("os.environ", {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_REF": "refs/heads/main"})
    @patch("plan.api_get")
    def test_cache_listing_pagination_and_scope(self, get):
        key = cache_key("android-aarch64", "ready", "digest")
        first = [{"key": key + str(i), "ref": "refs/heads/main", "size_in_bytes": 1}
                 for i in range(100)]
        second = [{"key": key, "ref": "refs/heads/main", "size_in_bytes": 1},
                  {"key": "other", "ref": "refs/heads/other", "size_in_bytes": 1},
                  {"key": "empty", "ref": "refs/heads/main", "size_in_bytes": 0}]
        get.side_effect = [{"actions_caches": first}, {"actions_caches": second}]
        self.assertEqual(package_caches("android-aarch64"),
                         {item["key"] for item in first} | {key})
        self.assertEqual(get.call_count, 2)
        self.assertIn("page=2", get.call_args.args[0])


if __name__ == "__main__":
    unittest.main()

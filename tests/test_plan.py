"""Publication planning invariants."""
import sys
import json
import hashlib
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from plan import build_selection, recovery_selection, publication_state, package_caches, cache_key
import build_state
from recipes import supports_profile
from plan import publication_graph


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.graph = {"base": [], "failed": [], "ready": [],
                      "dependent": ["base"], "blocked": ["failed"]}
        self.pending = dict.fromkeys(self.graph, True)

    def test_supported_profiles(self):
        recipe = {"profiles": ["android-aarch64", "android-x86_64"]}
        self.assertTrue(supports_profile(recipe, "android-x86_64"))
        self.assertFalse(supports_profile(recipe, "android-armv7a"))
        self.assertTrue(supports_profile({"profile": "android-aarch64"}, "android-aarch64"))

    def test_initial_publication_requires_bootstrap(self):
        graph = publication_graph({"pacman": [], "base": [], "dependent": ["base"]})
        pending = dict.fromkeys(graph, True)
        self.assertEqual(build_selection(pending, graph, {"dependent"}, False),
                         {"pacman", "base", "dependent"})
        pending["pacman"] = False
        self.assertEqual(build_selection(pending, graph, {"base"}, False), {"base"})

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


class ReceiptTests(unittest.TestCase):
    def test_orphan_state_and_receipt_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / "remote.git"
            repo = root / "repo"
            subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
            subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(remote)],
                           check=True)
            with patch.object(build_state, "ROOT", repo):
                head = build_state.ensure_state()
                self.assertEqual(build_state.git("rev-list", "--parents", "-n", "1", head), head)
                self.assertEqual(build_state.successful_builds("android-aarch64"), {})
                build_state.record_success("android-aarch64", "ready", "a" * 64)
                build_state.record_success("android-aarch64", "other", "b" * 64)
                build_state.record_success("android-aarch64", "ready", "c" * 64)
                latest = build_state.fetch_state()
                build_state.record_success("android-aarch64", "ready", "a" * 64)
                self.assertEqual(build_state.fetch_state(), latest)
                self.assertEqual(build_state.successful_builds("android-aarch64"),
                                 {"ready": {"a" * 64, "c" * 64}, "other": {"b" * 64}})
                self.assertEqual(build_state.successful_builds("android-x86_64"), {})
                self.assertEqual(build_state.git("ls-tree", "-r", "--name-only", latest).splitlines(),
                                 ["android-aarch64/other.json", "android-aarch64/ready.json"])

    def test_split_candidate_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = {"arch": "aarch64"}
            recipe = {"name": "base", "version": "1", "pkgrel": 1,
                      "outputs": ["base", {"name": "extra"}]}
            (root / "profiles").mkdir()
            (root / "packages/base").mkdir(parents=True)
            (root / "profiles/android-aarch64.json").write_text(json.dumps(profile))
            (root / "packages/base/recipe.json").write_text(json.dumps(recipe))
            dist = root / "dist"
            dist.mkdir()
            from recipes import outputs, filename
            meta = outputs(recipe)["extra"]
            name = filename(meta, profile)
            data = b"package contents"
            digest = hashlib.sha256(data).hexdigest()
            (dist / name).write_bytes(data)
            (dist / "SHA256SUMS").write_text(digest + "  " + name + "\n")
            info = {"recipe": meta, "profile": profile, "build_key": "a" * 64, "sha256": digest}
            metadata = dist / (name + ".json")
            metadata.write_text(json.dumps(info))
            base = filename(outputs(recipe)["base"], profile)
            assets = {base, base + ".sig"}
            with patch.object(build_state, "ROOT", root):
                self.assertTrue(build_state.validate_candidate("android-aarch64", "base",
                                                               "a" * 64, dist, assets))
                info["recipe"] = {**meta, "pkgbase": "unrelated"}
                metadata.write_text(json.dumps(info))
                with self.assertRaises(ValueError):
                    build_state.validate_candidate("android-aarch64", "base", "a" * 64, dist, assets)

    def test_receipt_identity(self):
        raw = json.dumps({"schema": 1, "profile": "android-aarch64",
                          "recipe": "ready", "build_keys": ["a" * 64]})
        self.assertEqual(build_state.decode_receipt(raw, "android-aarch64", "ready"), {"a" * 64})
        with self.assertRaises(ValueError):
            build_state.decode_receipt(raw, "android-aarch64", "other")
        with self.assertRaises(ValueError):
            build_state.receipt_path("../other", "ready")


if __name__ == "__main__":
    unittest.main()

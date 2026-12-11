import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from generate import generate
from repository import packages_from_indexes


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.digest = "a" * 64

    def desc(self, name, dependencies=()):
        filename = f"{name}-1.0-1-aarch64.pkg.tar.zst"
        fields = {"NAME": [name], "VERSION": ["1.0-1"], "FILENAME": [filename],
                  "SHA256SUM": [self.digest], "ARCH": ["aarch64"],
                  "CSIZE": ["10"], "ISIZE": ["20"], "BUILDDATE": ["1700000000"],
                  "DESC": ["Example <package>"], "DEPENDS": dependencies}
        return "".join(f"%{k}%\n" + "\n".join(v) + "\n\n" for k, v in fields.items())

    def index(self, name, records, with_files=False):
        path = self.root / name
        with tarfile.open(path, "w:gz") as archive:
            for package, deps in records:
                members = {"desc": self.desc(package, deps)}
                if with_files:
                    members["files"] = "%FILES%\nbin/" + package + "\n\n"
                for key, value in members.items():
                    data = value.encode()
                    info = tarfile.TarInfo(f"{package}-1.0-1/{key}")
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
        return path

    def assets(self, records):
        result = {}
        for name, _ in records:
            filename = f"{name}-1.0-1-aarch64.pkg.tar.zst"
            result[filename] = {"size": 10, "digest": "sha256:" + self.digest,
                                "browser_download_url": "https://github.com/example/" + filename}
            result[filename + ".sig"] = {"browser_download_url": "https://github.com/example/" + filename + ".sig"}
        return result

    def test_snapshot_and_render(self):
        records = [("libc++", ()), ("tool", ("libc++>=1.0",))]
        db = self.index("db", records)
        files = self.index("files", records, True)
        packages = packages_from_indexes(db, files, "aarch64", self.assets(records))
        out = self.root / "site"
        generate(packages, out, "https://example.github.io/lumina", "example/lumina",
                 {"google-site-verification": "example-token", "msvalidate.01": "bing-token"})
        lookup = json.loads((out / "api/v1/packages/aarch64/libc++.json").read_text())
        self.assertEqual(lookup["required_by"], ["tool"])
        self.assertEqual(lookup["path"], "packages/aarch64/libc%2B%2B/")
        self.assertEqual((out / "packages/aarch64/tool/files/list.txt").read_text(), "bin/tool\n")
        html = (out / "packages/aarch64/tool/index.html").read_text()
        self.assertIn("Example &lt;package&gt;", html)
        self.assertIn("/lumina/packages/aarch64/libc%2B%2B/", html)
        self.assertIn("https://example.github.io/lumina/packages/aarch64/tool/", html)
        self.assertEqual(len(json.loads((out / "api/v1/search-index.json").read_text())), 2)
        self.assertTrue((out / "docs/api/index.html").is_file())
        self.assertIn("<title>tool for Android (aarch64) | Lumina Packages</title>", html)
        self.assertIn("Android (Bionic)", html)
        self.assertIn('property="og:url"', html)
        self.assertIn('/lumina/assets/favicon.svg', html)
        data = json.loads(html.split('<script type="application/ld+json">', 1)[1].split("</script>", 1)[0])
        self.assertEqual(data["@context"], "https://schema.org")
        work = next(node for node in data["@graph"] if node["@type"] == "CreativeWork")
        self.assertEqual(work["description"], "Example <package>")
        self.assertEqual(work["version"], "1.0-1")
        self.assertIn(r"\u003cpackage\u003e", html)
        home = (out / "index.html").read_text()
        self.assertIn('name="google-site-verification" content="example-token"', home)
        self.assertIn('name="msvalidate.01" content="bing-token"', home)
        self.assertNotIn("google-site-verification", html)
        self.assertFalse((out / "robots.txt").exists())
        self.assertIn("https://example.github.io/lumina/packages/aarch64/libc%2B%2B/",
                      (out / "sitemap.xml").read_text())
        self.assertIn('content="noindex"', (out / "404.html").read_text())
        self.assertNotIn('application/ld+json', (out / "404.html").read_text())

    def test_host_root_robots(self):
        records = [("tool", ())]
        packages = packages_from_indexes(self.index("db", records),
                                         self.index("files", records, True),
                                         "aarch64", self.assets(records))
        out = self.root / "root-site"
        generate(packages, out, "https://example.org/", "example/lumina")
        self.assertIn("Sitemap: https://example.org/sitemap.xml", (out / "robots.txt").read_text())
        self.assertNotIn("google-site-verification", (out / "index.html").read_text())

    def test_mismatched_indexes(self):
        records = [("tool", ())]
        db = self.index("db", records)
        files = self.index("files", [("other", ())], True)
        with self.assertRaises(ValueError):
            packages_from_indexes(db, files, "aarch64", self.assets(records))

    def test_missing_signature(self):
        records = [("tool", ())]
        assets = self.assets(records)
        del assets["tool-1.0-1-aarch64.pkg.tar.zst.sig"]
        with self.assertRaises(ValueError):
            packages_from_indexes(self.index("db", records),
                                  self.index("files", records, True), "aarch64", assets)


if __name__ == "__main__":
    unittest.main()

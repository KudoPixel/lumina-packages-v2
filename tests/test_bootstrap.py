"""Bootstrap publication invariants."""
import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
with patch.dict(os.environ, {"GITHUB_REPOSITORY": "example/lumina"}):
    import publish


class BootstrapTests(unittest.TestCase):
    def index(self, directory, records):
        path = directory / "lumina.db"
        with tarfile.open(path, "w:gz") as archive:
            for number, fields in enumerate(records):
                raw = "".join(f"%{key}%\n{value}\n\n" for key, value in fields.items()).encode()
                member = tarfile.TarInfo(f"{number}/desc")
                member.size = len(raw)
                archive.addfile(member, io.BytesIO(raw))
        return path

    def record(self, name, data, arch="x86_64"):
        return {"NAME": name, "VERSION": "1-1", "ARCH": arch,
                "FILENAME": f"{name}-1-1-{arch}.pkg.tar.zst",
                "SHA256SUM": hashlib.sha256(data).hexdigest()}

    def test_index_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = self.record("pacman", b"package")
            path = self.index(Path(tmp), [record])
            self.assertEqual(publish.bootstrap_index(path, "x86_64")["pacman"],
                             (record["FILENAME"], record["SHA256SUM"], "1-1", "x86_64"))

    def test_invalid_index_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            for changes in ({"ARCH": "aarch64"}, {"SHA256SUM": "invalid"},
                            {"FILENAME": "../pacman.pkg.tar.zst"}):
                record = self.record("pacman", b"package")
                record.update(changes)
                with self.assertRaises(ValueError):
                    publish.bootstrap_index(self.index(Path(tmp), [record]), "x86_64")

    def test_bootstrap_only_leaves_packages_and_indexes_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = {"pacman": b"pacman", "libalpm": b"library", "unrelated": b"other"}
            records = [self.record(name, payload) for name, payload in data.items()]
            db = self.index(root, records).read_bytes()
            blobs = {"lumina.db": db, "lumina.db.sig": b"signature",
                     "lumina-signing.asc": b"key", "lumina-bootstrap.tar.zst": b"old",
                     "lumina-bootstrap.tar.zst.sig": b"old signature"}
            for record in records:
                name = record["FILENAME"]
                blobs[name] = data[record["NAME"]]
                blobs[name + ".sig"] = b"signature"
            original = dict(blobs)
            downloaded = []

            def assets(*args):
                return {name: {"id": name, "state": "uploaded"} for name in blobs}

            def download(repo, release, listed, path):
                downloaded.append(path.name)
                path.write_bytes(blobs[path.name])
                return path

            def create(arch, resolve, key, scratch, index):
                self.assertEqual(resolve("pacman").read_bytes(), data["pacman"])
                self.assertEqual(resolve("libalpm").read_bytes(), data["libalpm"])
                archive = index / publish.BOOTSTRAP
                archive.write_bytes(b"gzip bootstrap")
                archive.with_name(archive.name + ".sig").write_bytes(b"signature")
                return archive

            def gh(*args):
                if args[:2] == ("release", "upload"):
                    path = args[3]
                    blobs[path.name] = path.read_bytes()
                elif args[:3] == ("api", "--method", "DELETE"):
                    del blobs[args[3].split("/")[-1]]
                else:
                    self.fail("Unexpected publication command")

            with patch.object(publish, "release_by_tag", return_value={"id": 1}), \
                 patch.object(publish, "list_assets", side_effect=assets), \
                 patch.object(publish, "download_named_asset", side_effect=download), \
                 patch.object(publish, "verify"), \
                 patch.object(publish, "public_key"), \
                 patch.object(publish, "metadata", side_effect=lambda p: {
                     "pkgname": p.name.rsplit("-", 3)[0], "pkgver": "1-1", "arch": "x86_64"}), \
                 patch.object(publish, "create_bootstrap", side_effect=create), \
                 patch.object(publish, "gh", side_effect=gh):
                publish.publish_bootstrap("x86_64", "key", root)
            self.assertNotIn(records[2]["FILENAME"], downloaded)
            self.assertEqual(blobs[publish.BOOTSTRAP], b"gzip bootstrap")
            self.assertIn(publish.BOOTSTRAP + ".sig", blobs)
            for name, payload in original.items():
                if name.startswith("lumina-bootstrap.tar.zst"):
                    self.assertNotIn(name, blobs)
                else:
                    self.assertEqual(blobs[name], payload)


if __name__ == "__main__":
    unittest.main()

"""Read a consistent, signed Pacman repository snapshot."""
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from release_io import download_asset, list_assets, release_by_tag

NAME = re.compile(r"[a-z0-9][a-z0-9._+@-]*")
HEX = re.compile(r"[a-f0-9]{64}")
FINGERPRINT = re.compile(r"(?:[A-F0-9]{40}|[A-F0-9]{64})")
INDEX = ("lumina.db", "lumina.db.sig", "lumina.files", "lumina.files.sig",
         "lumina-signing.asc")


def sections(raw):
    result = {}
    field = None
    for line in raw.decode("utf-8").splitlines():
        if re.fullmatch(r"%[A-Z0-9_]+%", line):
            field = line[1:-1]
            if field in result:
                raise ValueError("Duplicate database field: " + field)
            result[field] = []
        elif line:
            if field is None:
                raise ValueError("Unexpected database field value")
            result[field].append(line)
        else:
            field = None
    return result


def read_index(path, with_files=False):
    entries = {}
    lists = {}
    with tarfile.open(path, "r:*") as archive:
        for member in archive:
            if not member.isfile():
                continue
            parts = member.name.removeprefix("./").split("/")
            if len(parts) != 2 or parts[1] not in ("desc", "files"):
                continue
            target = entries if parts[1] == "desc" else lists
            if parts[0] in target:
                raise ValueError("Duplicate index member: " + member.name)
            with archive.extractfile(member) as stream:
                target[parts[0]] = sections(stream.read())
    if not entries:
        raise ValueError("Empty repository index")
    if with_files and set(entries) != set(lists):
        raise ValueError("Incomplete file index")
    return entries, lists


def one(fields, name, default=None):
    values = fields.get(name, [])
    if not values and default is not None:
        return default
    if len(values) != 1:
        raise ValueError("Invalid scalar field: " + name)
    return values[0]


def identity(fields):
    return tuple(one(fields, key) for key in ("NAME", "VERSION", "FILENAME", "SHA256SUM"))


def packages_from_indexes(db, file_db, arch, assets):
    entries, _ = read_index(db)
    file_entries, lists = read_index(file_db, with_files=True)
    if set(entries) != set(file_entries):
        raise ValueError("Database and file index describe different packages")
    packages = []
    seen = set()
    for directory, fields in entries.items():
        name, version, filename, digest = identity(fields)
        if identity(file_entries[directory]) != (name, version, filename, digest):
            raise ValueError("Database and file index identity mismatch: " + name)
        package_arch = one(fields, "ARCH")
        if (not NAME.fullmatch(name) or name in (".", "..") or name in seen
                or package_arch not in (arch, "any") or not HEX.fullmatch(digest)
                or filename != f"{name}-{version.split(':')[-1]}-{package_arch}.pkg.tar.zst"
                or "/" in filename or "\\" in filename):
            raise ValueError("Invalid package identity: " + name)
        seen.add(name)
        download_size = int(one(fields, "CSIZE"))
        installed_size = int(one(fields, "ISIZE"))
        asset = assets.get(filename)
        signature = assets.get(filename + ".sig")
        if (not asset or not signature or asset["size"] != download_size
                or download_size <= 0 or installed_size < 0
                or (asset.get("digest") and asset["digest"] != "sha256:" + digest)):
            raise ValueError("Missing or inconsistent release asset: " + filename)
        base = one(fields, "BASE", name)
        if not NAME.fullmatch(base):
            raise ValueError("Invalid package base: " + base)
        packages.append({
            "name": name, "base": base, "version": version,
            "architecture": package_arch, "repository_architecture": arch,
            "description": one(fields, "DESC", ""), "upstream": one(fields, "URL", ""),
            "licenses": fields.get("LICENSE", []), "dependencies": fields.get("DEPENDS", []),
            "optional_dependencies": fields.get("OPTDEPENDS", []),
            "provides": fields.get("PROVIDES", []), "conflicts": fields.get("CONFLICTS", []),
            "replaces": fields.get("REPLACES", []),
            "download_size": download_size, "installed_size": installed_size,
            "build_date": int(one(fields, "BUILDDATE")),
            "sha256": digest, "filename": filename,
            "download_url": asset["browser_download_url"],
            "signature_url": signature["browser_download_url"],
            "files": sorted(set(lists[directory].get("FILES", []))),
        })
    return sorted(packages, key=lambda package: package["name"])


def verify_indexes(directory, fingerprint):
    home = directory / "gnupg"
    home.mkdir(mode=0o700)
    command = ["gpg", "--homedir", str(home), "--batch", "--no-tty"]
    subprocess.run([*command, "--import", str(directory / "lumina-signing.asc")],
                   check=True, capture_output=True)
    for name in ("lumina.db", "lumina.files"):
        result = subprocess.run(
            [*command, "--status-fd", "1", "--verify",
             str(directory / (name + ".sig")), str(directory / name)],
            check=True, text=True, capture_output=True)
        valid = [line.split() for line in result.stdout.splitlines()
                 if line.startswith("[GNUPG:] VALIDSIG ")]
        if len(valid) != 1 or fingerprint not in (valid[0][2], valid[0][-1]):
            raise ValueError("Unexpected repository signing fingerprint")


def read_repository(repo, arch, fingerprint):
    fingerprint = fingerprint.strip().upper()
    if not FINGERPRINT.fullmatch(fingerprint):
        raise ValueError("A trusted repository signing fingerprint is required")
    for attempt in range(5):
        try:
            release = release_by_tag(repo, arch)
            if release is None:
                return []
            assets = {name: asset for name, asset in list_assets(repo, release).items()
                      if asset["state"] == "uploaded"}
            if not set(INDEX) <= assets.keys():
                if not set(INDEX) & assets.keys():
                    return []
                raise ValueError("Incomplete repository snapshot")
            with tempfile.TemporaryDirectory(prefix="lumina-website-") as tmp:
                directory = Path(tmp)
                for name in INDEX:
                    download_asset(repo, assets[name], directory / name)
                verify_indexes(directory, fingerprint)
                packages = packages_from_indexes(directory / "lumina.db",
                                                 directory / "lumina.files", arch, assets)
                latest = list_assets(repo, release)
                if any(name not in latest or latest[name]["state"] != "uploaded"
                       or latest[name]["id"] != assets[name]["id"]
                       or latest[name].get("digest") != assets[name].get("digest")
                       for name in INDEX):
                    raise ValueError("Repository changed while reading")
                return packages
        except (OSError, ValueError, KeyError, RuntimeError, tarfile.TarError,
                subprocess.CalledProcessError) as exc:
            if attempt == 4:
                raise
            print(f"Repository snapshot retry: {exc}", flush=True)
            time.sleep(3 * 2 ** attempt)

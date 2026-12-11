#!/usr/bin/env python3
"""Publish verified Pacman candidates and update the architecture repository."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from recipes import depname
from release_io import ATTEMPTS, download_asset, download_named_asset, list_assets, release_by_tag
import re
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
REPO = os.environ["GITHUB_REPOSITORY"]
PACKAGE = re.compile(r"[a-z0-9][a-zA-Z0-9._+@~-]*\.pkg\.tar\.zst")
FINGERPRINT = re.compile(r"(?:[0-9A-F]{40}|[0-9A-F]{64})")
ENV = os.environ.copy()
# Do not pass signing material to unrelated subprocesses.
for key in ("GPG_PRIVATE_KEY", "GPG_PASSPHRASE", "GPG_FINGERPRINT"):
    ENV.pop(key, None)

def run(*args, data=None, capture=False):
    return subprocess.run([str(a) for a in args], input=data, text=True,
                          stdout=subprocess.PIPE if capture else None,
                          check=True, env=ENV).stdout

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def gh(*args, capture=False):
    return run("gh", *args, capture=capture)

def metadata(pkg):
    raw = run("bsdtar", "-xOf", pkg, ".PKGINFO", capture=True)
    result = {}
    for line in raw.splitlines():
        key, sep, value = line.partition(" = ")
        if sep and key in ("pkgname", "pkgver", "arch"):
            if key in result:
                raise ValueError("duplicate package identity field")
            result[key] = value
    if set(result) != {"pkgname", "pkgver", "arch"}:
        raise ValueError("incomplete .PKGINFO")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._+@-]*", result["pkgname"]):
        raise ValueError("invalid pkgname")
    if not re.fullmatch(r"[a-zA-Z0-9._+~:-]+", result["pkgver"]):
        raise ValueError("invalid pkgver")
    expected = "{}-{}-{}.pkg.tar.zst".format(
        result["pkgname"], result["pkgver"].split(":")[-1], result["arch"])
    if pkg.name != expected:
        raise ValueError("package filename and metadata differ: " + pkg.name)
    return result

def gpg(*args, data=None, capture=False):
    return run("gpg", "--batch", "--no-tty", *args, data=data, capture=capture)

def configure_key(home):
    home.mkdir(mode=0o700)
    ENV["GNUPGHOME"] = str(home)
    expected = os.environ.get("GPG_FINGERPRINT", "").strip().upper()
    secret = os.environ.get("GPG_PRIVATE_KEY", "")
    if not secret or not FINGERPRINT.fullmatch(expected):
        raise ValueError("missing signing credentials or invalid fingerprint")
    gpg("--import", data=secret)
    listing = gpg("--with-colons", "--list-secret-keys", capture=True)
    primary = []
    awaiting = False
    for line in listing.splitlines():
        fields = line.split(":")
        if fields[0] == "sec":
            awaiting = True
        elif fields[0] == "fpr" and awaiting:
            primary.append(fields[9])
            awaiting = False
    if primary != [expected]:
        raise ValueError("secret key fingerprint mismatch")
    return expected

def verify(path, key):
    status = gpg("--status-fd", "1", "--verify", str(path)+".sig", path, capture=True)
    valid = [line.split() for line in status.splitlines()
             if line.startswith("[GNUPG:] VALIDSIG ")]
    if len(valid) != 1 or key not in (valid[0][2], valid[0][-1]):
        raise ValueError("unexpected signing fingerprint: " + path.name)

def sign(path, key):
    sig = Path(str(path)+".sig")
    if sig.exists():
        verify(path, key)
        return
    gpg("--pinentry-mode", "loopback", "--passphrase-fd", "0",
        "--local-user", key, "--output", sig, "--detach-sign", path,
        data=os.environ.get("GPG_PASSPHRASE", "")+"\n")
    verify(path, key)

def upload(tag, path, release):
    # A failed upload may have been accepted by GitHub, or left an empty
    # starter asset. Reconcile the remote state before retrying.
    for attempt in range(ATTEMPTS):
        asset = list_assets(REPO, release).get(path.name)
        if asset is not None:
            if asset["state"] == "uploaded":
                with tempfile.TemporaryDirectory(prefix="lumina-upload-") as tmp:
                    remote = download_asset(REPO, asset, Path(tmp) / path.name)
                    if sha(remote) != sha(path):
                        raise ValueError("immutable asset collision: " + path.name)
                return
            if asset["state"] != "starter" or asset["size"] != 0:
                raise ValueError("unexpected release asset state: " + path.name)
            # Only an incomplete, empty upload may be removed.
            gh("api", "--method", "DELETE",
               f"repos/{REPO}/releases/assets/{asset['id']}")
        result = subprocess.run(
            ["gh", "release", "upload", tag, str(path), "--repo", REPO],
            text=True, stderr=subprocess.PIPE, env=ENV)
        if result.returncode == 0:
            return
        print(result.stderr, end="", flush=True)
        asset = list_assets(REPO, release).get(path.name)
        if asset is not None and asset["state"] == "uploaded":
            with tempfile.TemporaryDirectory(prefix="lumina-upload-") as tmp:
                remote = download_asset(REPO, asset, Path(tmp) / path.name)
                if sha(remote) != sha(path):
                    raise ValueError("immutable asset collision: " + path.name)
            return
        if (attempt + 1 == ATTEMPTS or
                not re.search(r"\bHTTP (?:408|500|502|503|504)\b", result.stderr)):
            result.check_returncode()
        delay = min(2 ** attempt, 30)
        print(f"Release upload retry for {path.name} in {delay}s", flush=True)
        time.sleep(delay)

def public_key(tag, release, assets, path, key):
    if path.name in assets:
        download_named_asset(REPO, release, assets, path)
    else:
        path.write_text(gpg("--armor", "--export", key, capture=True))
    listing = gpg("--with-colons", "--show-keys", path, capture=True)
    primary = []
    awaiting = False
    for line in listing.splitlines():
        fields = line.split(":")
        if fields[0] == "pub":
            awaiting = True
        elif fields[0] == "fpr" and awaiting:
            primary.append(fields[9])
            awaiting = False
    if primary != [key]:
        raise ValueError("repository signing key fingerprint mismatch")
    if path.name not in assets:
        upload(tag, path, release)

def candidates(directory, arch, build_key=None):
    if not (directory / "SHA256SUMS").exists():
        return []
    checks = {}
    for line in (directory / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(None, 1)
        if not PACKAGE.fullmatch(name) or not re.fullmatch(r"[0-9a-f]{64}", digest) or name in checks:
            raise ValueError("invalid checksum manifest")
        checks[name] = digest
    paths = sorted(directory.glob("*.pkg.tar.zst"))
    if not paths or set(checks) != {p.name for p in paths}:
        raise ValueError("package manifest mismatch")
    for pkg in paths:
        info = json.loads((directory / (pkg.name+".json")).read_text())
        if (pkg.is_symlink() or sha(pkg) != checks[pkg.name]
                or info["sha256"] != checks[pkg.name]
                or (info.get("build_key") != build_key if build_key else info["commit"] != os.environ["GITHUB_SHA"])
                or info["profile"]["arch"] != arch
                or metadata(pkg)["arch"] not in (arch, "any")):
            raise ValueError("invalid candidate: " + pkg.name)
    return paths

def publish(arch, paths, key, scratch):
    tag = arch
    release = release_by_tag(REPO, tag)
    if release is None:
        gh("api", "--method", "POST", f"repos/{REPO}/releases",
           "-f", "tag_name="+tag, "-f", "target_commitish="+os.environ["GITHUB_SHA"],
           "-f", "name="+tag, "-f", "body=Lumina package repository for "+arch,
           "-F", "draft=false", "-F", "prerelease=false", "-f", "make_latest=false", capture=True)
        release = release_by_tag(REPO, tag, required=True)
    existing = {name: asset for name, asset in list_assets(REPO, release).items()
                if asset["state"] == "uploaded"}
    # Reuse immutable signed assets if another run already published them.
    paths = [p for p in paths if not {p.name, p.name+".sig"} <= set(existing)]
    needed = {p.name for p in paths} | {p.name+".sig" for p in paths}
    index_names = {"lumina.db", "lumina.db.sig", "lumina.files", "lumina.files.sig", "lumina-signing.asc", "lumina-bootstrap.tar.zst", "lumina-bootstrap.tar.zst.sig"}
    if len(set(existing) | needed | index_names) > 1000:
        raise ValueError("release asset limit reached")
    previous = scratch / "previous"
    previous.mkdir()
    for pkg in paths:
        if pkg.name in existing:
            prior = download_asset(REPO, existing[pkg.name], previous / pkg.name)
            if sha(prior) != sha(pkg):
                raise ValueError("immutable package collision; bump pkgrel: "+pkg.name)
        sig = Path(str(pkg)+".sig")
        if sig.name in existing:
            sig.write_bytes(download_asset(REPO, existing[sig.name], previous / sig.name).read_bytes())
            verify(pkg, key)
        else:
            sign(pkg, key)
    for pkg in paths:
        for asset in (pkg, Path(str(pkg)+".sig")):
            if asset.name not in existing:
                upload(tag, asset, release)
    for attempt in range(6):
        listed = {name: asset for name, asset in list_assets(REPO, release).items()
                  if asset["state"] == "uploaded"}
        if needed <= set(listed):
            break
        if attempt == 5:
            raise RuntimeError("uploaded assets not visible")
        time.sleep(min(2 ** attempt, 8))
    # Select the newest version of each package from all signed release assets.
    store = scratch / "packages"
    store.mkdir()
    selected = {}
    latest = {}
    for name in sorted(n for n in listed if PACKAGE.fullmatch(n) and n+".sig" in listed):
        pkgname, ver, rel, _ = name.removesuffix(".pkg.tar.zst").rsplit("-", 3)
        version = ver + "-" + rel
        if pkgname not in latest or int(run("vercmp", version, latest[pkgname][0], capture=True)) > 0:
            latest[pkgname] = (version, name)
    for _, name in sorted(latest.values()):
        pkg = download_asset(REPO, listed[name], store / name)
        download_asset(REPO, listed[name+".sig"], store / (name+".sig"))
        verify(pkg, key)
        info = metadata(pkg)
        if info["arch"] not in (arch, "any"):
            raise ValueError("release architecture mismatch")
        old = selected.get(info["pkgname"])
        if old and int(run("vercmp", info["pkgver"], old[0], capture=True).strip()) <= 0:
            continue
        selected[info["pkgname"]] = (info["pkgver"], pkg)
    index = scratch / "index"
    index.mkdir()
    run("repo-add", index/"lumina.db.tar.gz", *(selected[n][1] for n in sorted(selected)))
    for suffix in ("db", "files"):
        alias = index / ("lumina."+suffix)
        if alias.is_symlink():
            alias.unlink()
        (index / ("lumina."+suffix+".tar.gz")).rename(alias)
        sign(alias, key)
    public_key(tag, release, listed, index / "lumina-signing.asc", key)
    # Bootstrap is a distribution artifact, not a Pacman package. Use the
    # native host Pacman to register the already verified package metadata.
    bootstrap = scratch / "bootstrap"
    bootstrap.mkdir()
    chosen = {}
    def include(name):
        if name in chosen:
            return
        pkg = selected[name][1]
        chosen[name] = pkg
        raw = run("bsdtar", "-xOf", pkg, ".PKGINFO", capture=True)
        for line in raw.splitlines():
            if line.startswith("depend = "):
                include(depname(line.split(" = ", 1)[1]))
    include("pacman")
    for pkg in chosen.values():
        run("bsdtar", "-xf", pkg, "-C", bootstrap, "--no-same-owner",
            "--exclude=.PKGINFO", "--exclude=.BUILDINFO", "--exclude=.MTREE")
    db = bootstrap / "var/lib/pacman"
    db.mkdir(parents=True, exist_ok=True)
    conf = scratch / "bootstrap.conf"
    conf.write_text("[options]\nArchitecture = " + arch + "\nSigLevel = Required\nLocalFileSigLevel = Required\n")
    bootstrap_keys = scratch / "bootstrap-keys"
    bootstrap_keys.mkdir(mode=0o700)
    run("gpg", "--homedir", bootstrap_keys, "--batch", "--import", index / "lumina-signing.asc")
    run("gpg", "--homedir", bootstrap_keys, "--batch", "--import-ownertrust", data=key + ":6:\n")
    run("sudo", "pacman", "--root", bootstrap, "--dbpath", db, "--config", conf,
        "--gpgdir", bootstrap_keys, "--logfile", scratch / "bootstrap.log",
        "-U", "--dbonly", "--noscriptlet", "--noconfirm", *chosen.values())
    archive = index / "lumina-bootstrap.tar.zst"
    run("sudo", "bsdtar", "--zstd", "-cf", archive, "--uid", "0", "--gid", "0",
        "-C", bootstrap, ".")
    run("sudo", "chown", "-R", f"{os.getuid()}:{os.getgid()}", bootstrap, bootstrap_keys, archive, scratch / "bootstrap.log")
    sign(archive, key)
    # Only index/bootstrap files are mutable.
    for name in sorted(index_names - {"lumina-signing.asc"}):
        gh("release", "upload", tag, index/name, "--repo", REPO, "--clobber")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--arch", required=True)
    parser.add_argument("--build-key")
    args = parser.parse_args()
    paths = candidates(args.candidate.resolve(), args.arch, args.build_key)
    with tempfile.TemporaryDirectory(prefix="lumina-publish-") as tmp:
        scratch = Path(tmp)
        key = configure_key(scratch/"gnupg")
        publish(args.arch, paths, key, scratch)
        run("gpgconf", "--kill", "all")

if __name__ == "__main__":
    main()

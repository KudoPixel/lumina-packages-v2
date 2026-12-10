#!/usr/bin/env python3
"""Publish verified Pacman candidates; reconstruct Pages from signed release assets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REPO = os.environ["GITHUB_REPOSITORY"]
CHANNELS = ("lumina", "lumina-preview")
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

def api(path):
    return json.loads(gh("api", path, capture=True))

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

def list_releases():
    rows = json.loads(gh("api", "--paginate", "--slurp",
                         f"repos/{REPO}/releases?per_page=100", capture=True))
    return {r["tag_name"]: r for page in rows for r in page}

def assets(release):
    pages = json.loads(gh("api", "--paginate", "--slurp",
                          f"repos/{REPO}/releases/{release['id']}/assets?per_page=100",
                          capture=True))
    return {a["name"]: a for page in pages for a in page}

def download(tag, name, dest, asset):
    path = dest / name
    if not path.exists():
        gh("release", "download", tag, "--repo", REPO, "--pattern", name, "--dir", dest)
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing release asset: " + name)
    digest = asset.get("digest")
    if digest and digest != "sha256:" + sha(path):
        raise ValueError("release asset digest mismatch: " + name)
    return path

def upload(tag, path):
    # No --clobber: a versioned payload or signature is immutable.
    gh("release", "upload", tag, path, "--repo", REPO)

def verify_candidate(directory, head, arch):
    provenance = json.loads((directory / "provenance.json").read_text())
    if provenance.get("commit") != head or provenance["profile"]["arch"] != arch:
        raise ValueError("candidate provenance does not match selected build")
    current = json.loads((ROOT / "profiles" / ("android-"+arch+".json")).read_text())
    if provenance["profile"] != current:
        raise ValueError("candidate target profile is incompatible")
    packages = sorted(directory.glob("*.pkg.tar.zst"))
    if not packages:
        raise ValueError("no package archives")
    checks = {}
    for line in (directory / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(None, 1)
        if not PACKAGE.fullmatch(name) or not re.fullmatch(r"[0-9a-f]{64}", digest) or name in checks:
            raise ValueError("invalid checksum manifest")
        checks[name] = digest
    if set(checks) != {p.name for p in packages}:
        raise ValueError("checksum manifest does not cover exactly the packages")
    for pkg in packages:
        if pkg.is_symlink() or sha(pkg) != checks[pkg.name]:
            raise ValueError("candidate checksum mismatch")
        if metadata(pkg)["arch"] not in (arch, "any"):
            raise ValueError("candidate architecture mismatch")
    return packages

def publish_candidates(tag, channel, candidates, head, key, scratch):
    releases = list_releases()
    if tag not in releases:
        gh("release", "create", tag, "--repo", REPO, "--target", head,
           "--title", tag, "--notes", "Lumina signed package repository. Versioned assets are immutable.",
           *(["--prerelease"] if channel == "lumina-preview" else ["--latest=false"]))
        releases = list_releases()
    release = releases[tag]
    if release["draft"] or release["prerelease"] != (channel == "lumina-preview"):
        raise ValueError("release channel mismatch")
    existing = assets(release)
    needed = {p.name for p in candidates} | {p.name+".sig" for p in candidates}
    if len(set(existing) | needed) > 1000:
        raise ValueError("release asset limit reached")
    # Validate all collisions and signing operations before uploading any payload.
    for pkg in candidates:
        if pkg.name in existing:
            prior = download(tag, pkg.name, scratch, existing[pkg.name])
            if sha(prior) != sha(pkg):
                raise ValueError("immutable package collision; bump pkgrel: "+pkg.name)
        sig = Path(str(pkg)+".sig")
        if sig.name in existing:
            prior = download(tag, sig.name, scratch, existing[sig.name])
            sig.write_bytes(prior.read_bytes())
            verify(pkg, key)
        else:
            sign(pkg, key)
    for pkg in candidates:
        sig = Path(str(pkg)+".sig")
        if pkg.name not in existing:
            upload(tag, pkg)
        if sig.name not in existing:
            upload(tag, sig)

def build_index(tag, release, channel, arch, site, key, scratch):
    listed = assets(release)
    names = sorted(n for n in listed if PACKAGE.fullmatch(n))
    if not names:
        raise ValueError("empty repository release: " + tag)
    dest = scratch / tag
    dest.mkdir()
    selected = {}
    for name in names:
        if name+".sig" not in listed:
            raise ValueError("unsigned release asset: "+name)
        pkg = download(tag, name, dest, listed[name])
        download(tag, name+".sig", dest, listed[name+".sig"])
        verify(pkg, key)
        info = metadata(pkg)
        if info["arch"] not in (arch, "any"):
            raise ValueError("release architecture mismatch")
        old = selected.get(info["pkgname"])
        if old is not None:
            comparison = int(run("vercmp", info["pkgver"], old[0], capture=True).strip())
            if comparison == 0 and sha(pkg) != sha(old[1]):
                raise ValueError("conflicting equal package versions")
            if comparison <= 0:
                continue
        selected[info["pkgname"]] = (info["pkgver"], pkg)
    index = site / "packages" / arch
    index.mkdir(parents=True, exist_ok=True)
    db = index / (channel+".db.tar.gz")
    # Older repo-add versions include available package signatures by default.
    run("repo-add", db, *(selected[n][1] for n in sorted(selected)))
    for suffix in ("db", "files"):
        alias = index / (channel+"."+suffix)
        archive = index / (channel+"."+suffix+".tar.gz")
        if not archive.is_file():
            raise ValueError("repo-add did not produce " + archive.name)
        if alias.is_symlink():
            alias.unlink()
        if alias.exists():
            raise ValueError("unexpected repo-add alias")
        archive.rename(alias)
        sign(alias, key)
    # Export public key only; no client should trust it without checking the fingerprint.
    (site / "lumina-signing.asc").write_text(gpg("--armor", "--export", key, capture=True))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--arch", required=True)
    parser.add_argument("--channel", choices=CHANNELS, required=True)
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    profiles = {json.loads(p.read_text())["arch"]
                for p in (ROOT/"profiles").glob("android-*.json")}
    if args.arch not in profiles:
        raise ValueError("unknown architecture")
    if not re.fullmatch(r"[0-9a-f]{40}", args.head):
        raise ValueError("invalid build commit")
    candidates = verify_candidate(args.candidate.resolve(), args.head, args.arch)
    if args.validate_only:
        for pkg in candidates:
            print("Verified candidate:", pkg.name, sha(pkg))
        return
    args.site.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="lumina-publish-") as tmp:
        tmp = Path(tmp)
        key = configure_key(tmp/"gnupg")
        previous = tmp/"previous"
        previous.mkdir()
        publish_candidates(args.channel+"-"+args.arch, args.channel, candidates,
                           args.head, key, previous)
        releases = list_releases()
        # Pages replaces the entire site; rebuild every declared channel and architecture.
        for arch in sorted(profiles):
            for channel in CHANNELS:
                tag = channel+"-"+arch
                if tag in releases:
                    build_index(tag, releases[tag], channel, arch, args.site, key, tmp)
        (args.site/"index.html").write_text(
            "<!doctype html><meta charset=utf-8><title>Lumina Packages</title>"
            "<h1>Lumina Packages</h1><p>Signed Pacman repository metadata.</p>")
        (args.site/".nojekyll").touch()
        run("gpgconf", "--kill", "all")

if __name__ == "__main__":
    main()

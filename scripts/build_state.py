#!/usr/bin/env python3
"""Persistent successful-build receipts stored in an independent Git ref."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import re
import subprocess
import tempfile
import time

from recipes import filename, outputs

ROOT = Path(__file__).resolve().parents[1]
REF = "refs/heads/build-state"
IDENTITY = ("-c", "user.name=lumina-ci", "-c", "user.email=lumina-ci@users.noreply.github.com")
NAME = re.compile(r"[a-z0-9][a-z0-9._+@-]*")
KEY = re.compile(r"[0-9a-f]{64}")


def git(*args, data=None, env=None):
    return subprocess.check_output(["git", *args], cwd=ROOT, input=data,
                                   text=True, env=env).strip()


def fetch_state():
    result = subprocess.run(["git", "ls-remote", "--exit-code", "--heads",
                             "origin", REF], cwd=ROOT, text=True, capture_output=True)
    if result.returncode == 2:
        return None
    result.check_returncode()
    git("fetch", "--quiet", "--no-tags", "origin", REF)
    return git("rev-parse", "FETCH_HEAD")


def push(commit):
    result = subprocess.run(["git", "push", "origin", commit + ":" + REF],
                            cwd=ROOT, text=True, capture_output=True)
    if result.returncode:
        print(result.stderr.strip(), flush=True)
    return result.returncode == 0


def pause(attempt):
    time.sleep(min(0.2 * 2 ** attempt, 5) + random.uniform(0, 1))


def ensure_state():
    for attempt in range(12):
        head = fetch_state()
        if head:
            return head
        tree = git("mktree", data="")
        root = git(*IDENTITY, "commit-tree", tree, "-m", "Initialize build state")
        if push(root):
            return root
        pause(attempt)
    raise RuntimeError("Could not initialize build-state")


def receipt_path(profile, recipe):
    if not NAME.fullmatch(profile) or not NAME.fullmatch(recipe):
        raise ValueError("Invalid receipt identity")
    return f"{profile}/{recipe}.json"


def decode_receipt(raw, profile, recipe):
    receipt = json.loads(raw)
    keys = receipt.get("build_keys")
    if (receipt.get("schema") != 1 or receipt.get("profile") != profile
            or receipt.get("recipe") != recipe or not isinstance(keys, list)
            or not all(isinstance(key, str) and KEY.fullmatch(key) for key in keys)):
        raise ValueError("Invalid build receipt: " + receipt_path(profile, recipe))
    return set(keys)


def successful_builds(profile):
    if not NAME.fullmatch(profile):
        raise ValueError("Invalid profile")
    head = fetch_state()
    if head is None:
        return {}
    receipts = {}
    for path in git("ls-tree", "-r", "--name-only", head, "--", profile + "/").splitlines():
        name = Path(path).stem
        if path != receipt_path(profile, name):
            raise ValueError("Unexpected build-state entry: " + path)
        receipts[name] = decode_receipt(git("show", head + ":" + path), profile, name)
    return receipts


def record_success(profile, recipe, key):
    path = receipt_path(profile, recipe)
    if not KEY.fullmatch(key):
        raise ValueError("Invalid build key")
    for attempt in range(12):
        head = ensure_state()
        exists = git("ls-tree", head, "--", path)
        keys = decode_receipt(git("show", head + ":" + path), profile, recipe) if exists else set()
        if key in keys:
            return
        keys.add(key)
        receipt = json.dumps({"schema": 1, "profile": profile, "recipe": recipe,
                              "build_keys": sorted(keys)}, indent=2) + "\n"
        blob = git("hash-object", "-w", "--stdin", data=receipt)
        with tempfile.TemporaryDirectory(prefix="lumina-state-") as tmp:
            env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
            git("read-tree", head, env=env)
            git("update-index", "--add", "--cacheinfo", "100644," + blob + "," + path, env=env)
            tree = git("write-tree", env=env)
        commit = git(*IDENTITY, "commit-tree", tree, "-p", head,
                     "-m", f"Record successful build: {profile}/{recipe}")
        if push(commit):
            return
        pause(attempt)
    raise RuntimeError("Could not record build receipt: " + path)


def validate_candidate(profile, recipe, key, directory, assets):
    manifest = json.loads((ROOT / "packages" / recipe / "recipe.json").read_text())
    target = json.loads((ROOT / "profiles" / (profile + ".json")).read_text())
    expected = {filename(meta, target): meta for meta in outputs(manifest).values()}
    missing = {name for name in expected if not {name, name + ".sig"} <= assets}
    if not missing:
        return False
    checks = {}
    for line in (directory / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(None, 1)
        if name not in expected or name in checks or not KEY.fullmatch(digest):
            raise ValueError("Invalid candidate manifest")
        checks[name] = digest
    if not missing <= set(checks) or set(checks) != {p.name for p in directory.glob("*.pkg.tar.zst")}:
        raise ValueError("Incomplete package candidate")
    for name, digest in checks.items():
        package = directory / name
        if package.is_symlink() or not package.is_file():
            raise ValueError("Invalid package candidate: " + name)
        with package.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        info = json.loads((directory / (name + ".json")).read_text())
        if (actual != digest or info["sha256"] != digest
                or info["build_key"] != key or info["profile"] != target
                or info["recipe"] != expected[name]):
            raise ValueError("Invalid package candidate: " + name)
    return True


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="operation", required=True)
    sub.add_parser("init")
    record = sub.add_parser("record")
    record.add_argument("--profile", required=True)
    record.add_argument("--recipe", required=True)
    record.add_argument("--build-key", required=True)
    record.add_argument("--candidate", type=Path, required=True)
    record.add_argument("--published", type=Path, required=True)
    args = parser.parse_args()
    if args.operation == "init":
        print("Build state:", ensure_state())
        return
    receipt_path(args.profile, args.recipe)
    if not KEY.fullmatch(args.build_key):
        raise ValueError("Invalid build key")
    if validate_candidate(args.profile, args.recipe, args.build_key, args.candidate,
                          set(json.loads(args.published.read_text()))):
        record_success(args.profile, args.recipe, args.build_key)


if __name__ == "__main__":
    main()

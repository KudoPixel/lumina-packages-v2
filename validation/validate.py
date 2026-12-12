#!/usr/bin/env python3
"""Validate signed, published Android packages in isolated installation roots."""
import base64
import datetime
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "website"), str(ROOT / "scripts")]
from repository import read_repository, NAME
from recipes import closure
from release_io import download_asset, list_assets, release_by_tag

ARCH = "x86_64"
REF = "refs/heads/validation-state"
APP = "org.lumina.validation"
IDENTITY = ("-c", "user.name=lumina-ci", "-c", "user.email=lumina-ci@users.noreply.github.com")


def git(*args, data=None, env=None):
    return subprocess.check_output(["git", *args], cwd=ROOT, input=data,
                                   text=True, env=env).strip()


def state_head():
    result = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", "origin", REF],
                            cwd=ROOT, capture_output=True, text=True)
    if result.returncode == 2:
        return None
    result.check_returncode()
    git("fetch", "--quiet", "--no-tags", "origin", REF)
    return git("rev-parse", "FETCH_HEAD")


def receipt_path(name):
    return f"{ARCH}/{name}.json"


def read_state(head, name):
    if not head or not git("ls-tree", head, "--", receipt_path(name)):
        return {}
    return json.loads(git("show", head + ":" + receipt_path(name)))


def save_state(results):
    if not results:
        return
    head = state_head()
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        git("read-tree", head or "--empty", env=env)
        for name, result in sorted(results.items()):
            blob = git("hash-object", "-w", "--stdin", data=json.dumps(result, indent=2) + "\n")
            git("update-index", "--add", "--cacheinfo",
                "100644," + blob + "," + receipt_path(name), env=env)
        tree = git("write-tree", env=env)
    parent = ["-p", head] if head else []
    commit = git(*IDENTITY, "commit-tree", tree, *parent, "-m", "Record package validation")
    subprocess.run(["git", "push", "origin", commit + ":" + REF], cwd=ROOT, check=True)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path, home, fingerprint):
    result = subprocess.run(["gpg", "--homedir", str(home), "--batch", "--no-tty",
                             "--status-fd", "1", "--verify", str(path) + ".sig", str(path)],
                            capture_output=True, text=True, check=True)
    signatures = [line.split() for line in result.stdout.splitlines()
                  if line.startswith("[GNUPG:] VALIDSIG ")]
    if len(signatures) != 1 or fingerprint not in (signatures[0][2], signatures[0][-1]):
        raise ValueError("Unexpected signing fingerprint: " + path.name)


def plan(directory):
    repo = os.environ["GITHUB_REPOSITORY"]
    fingerprint = os.environ["GPG_FINGERPRINT"].strip().upper()
    catalog = {p["name"]: p for p in read_repository(repo, ARCH, fingerprint)}
    if not catalog:
        raise RuntimeError("Published repository is empty")
    definitions = json.loads((ROOT / "validation/smoke.json").read_text())
    environment = {
        "image": os.environ["IMAGE"],
        "image_revision": os.environ["IMAGE_REVISION"],
        "emulator_revision": os.environ["EMULATOR_REVISION"],
        "runner": sha256(Path(__file__)),
        "workflow": sha256(ROOT / ".github/workflows/validation.yml"),
        "emulator_launcher": sha256(ROOT / "validation/emulator.sh"),
        "application": {p.name: sha256(p) for p in sorted((ROOT / "validation/app").iterdir()) if p.is_file()},
        "repository_reader": sha256(ROOT / "website/repository.py"),
        "release_reader": sha256(ROOT / "scripts/release_io.py"),
        "dependency_resolver": sha256(ROOT / "scripts/recipes.py"),
    }
    undefined = sorted(set(catalog) - set(definitions))
    if undefined:
        print("No smoke test defined:", ", ".join(undefined), flush=True)
    baseline = sorted(closure(["pacman"], catalog))
    head = state_head()
    pending = {}
    for name, definition in sorted(definitions.items()):
        commands = definition.get("commands", [])
        probe = definition.get("probe")
        if not commands and not probe:
            raise ValueError("Empty smoke test: " + name)
        if not NAME.fullmatch(name):
            raise ValueError("Invalid test package name: " + name)
        if name not in catalog:
            print("Not published:", name)
            continue
        dependencies = sorted(closure([name, *definition.get("packages", [])], catalog))
        installed = sorted(set(baseline) | set(dependencies))
        identity = {"architecture": ARCH, "package": name, "environment": environment,
                    "packages": {p: catalog[p]["sha256"] for p in installed},
                    "definition": definition}
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        previous = read_state(head, name)
        if previous.get("key") == key and previous.get("status") == "passed":
            print("Already validated:", name)
            continue
        check = None
        if probe:
            matches = [path for path in catalog[name]["files"]
                       if re.fullmatch(probe["pattern"], path)]
            if probe["kind"] == "library":
                matches.sort(key=lambda path: (not path.endswith(".so"), path.endswith(".a"), path))
            check = {"kind": probe["kind"], "path": matches[0] if matches else None,
                     "pattern": probe["pattern"]}
        pending[name] = {"key": key, "version": catalog[name]["version"], "commands": commands,
                         "probe": check, "fixtures": definition.get("fixtures", {}),
                         "installed": {p: catalog[p]["version"] for p in installed},
                         "files": [catalog[p]["filename"] for p in dependencies if p not in baseline]}
    if pending:
        release = release_by_tag(repo, ARCH, required=True)
        assets = list_assets(repo, release)
        required_bootstrap = ("lumina-bootstrap.tar.gz", "lumina-bootstrap.tar.gz.sig")
        if not all(assets.get(name, {}).get("state") == "uploaded" for name in required_bootstrap):
            event = os.environ.get("GITHUB_EVENT_NAME", "")
            event_path = os.environ.get("GITHUB_EVENT_PATH")
            source = (json.loads(Path(event_path).read_text()).get("workflow_run", {}).get("name")
                      if event_path else None)
            if (event != "workflow_dispatch" and source != "Publish Bootstrap" and
                    all(assets.get(name, {}).get("state") == "uploaded" for name in
                        ("lumina-bootstrap.tar.zst", "lumina-bootstrap.tar.zst.sig"))):
                print("Waiting for signed gzip bootstrap publication", flush=True)
                with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                    output.write("pending=false\n")
                return
            raise RuntimeError("Signed bootstrap archive is unavailable")
        store = directory / "packages"
        store.mkdir()
        home = directory / "gnupg"
        home.mkdir(mode=0o700)
        key_path = download_asset(repo, assets["lumina-signing.asc"], directory / "lumina-signing.asc")
        subprocess.run(["gpg", "--homedir", str(home), "--batch", "--import", str(key_path)], check=True)
        for filename in ["lumina-bootstrap.tar.gz", *sorted({f for p in pending.values() for f in p["files"]})]:
            path = download_asset(repo, assets[filename], store / filename)
            download_asset(repo, assets[filename + ".sig"], store / (filename + ".sig"))
            verify(path, home, fingerprint)
            if filename != "lumina-bootstrap.tar.gz":
                expected = next(p["sha256"] for p in catalog.values() if p["filename"] == filename)
                if sha256(path) != expected:
                    raise ValueError("Package differs from signed index: " + filename)
        def download_spec(name):
            return {"name": name, "url": assets[name]["browser_download_url"],
                    "size": (store / name).stat().st_size, "sha256": sha256(store / name)}

        for entry in pending.values():
            entry["files"] = [{"archive": download_spec(name),
                               "signature": download_spec(name + ".sig")}
                              for name in entry["files"]]
        (directory / "plan.json").write_text(json.dumps({
            "bootstrap": download_spec("lumina-bootstrap.tar.gz"),
            "baseline": {p: catalog[p]["version"] for p in baseline},
            "pending": pending,
        }, indent=2))
    print("Selected:", ", ".join(pending) or "(none)", flush=True)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write("pending=" + str(bool(pending)).lower() + "\n")


def adb(*args, timeout=180):
    result = subprocess.run(["adb", *map(str, args)], timeout=timeout, check=True,
                            capture_output=True, text=True)
    return result.stdout


def shell(*args, timeout=120):
    return adb("shell", "-T", *args, timeout=timeout)


def validate(entry, plan_data):
    if shell("pm", "clear", APP).strip() != "Success":
        raise RuntimeError("Cannot clear validation application data")
    request = {**entry, "bootstrap": plan_data["bootstrap"], "baseline": plan_data["baseline"]}
    encoded = base64.b64encode(json.dumps(request).encode()).decode("ascii")
    output = shell("am", "instrument", "-w", "-r", "-e", "request", encoded,
                   APP + "/.Runner", timeout=900)
    payloads = [line.split("=", 1)[1] for line in output.splitlines()
                if line.startswith("INSTRUMENTATION_RESULT: payload=")]
    if len(payloads) != 1:
        raise RuntimeError("Invalid instrumentation result:\n" + output)
    result = json.loads(base64.b64decode(payloads[0], validate=True))
    if result["status"] not in ("passed", "failed", "error"):
        raise ValueError("Invalid validation status")
    return result["status"], result["detail"]


def run(directory):
    plan_data = json.loads((directory / "plan.json").read_text())
    if shell("getprop", "ro.product.cpu.abi").strip() != ARCH or shell("getprop", "ro.build.version.sdk").strip() != "28":
        raise RuntimeError("Unexpected Android target")
    print(adb("install", "-r", "-t", directory / "host.apk"), flush=True)
    uid = int(shell("run-as", APP, "id", "-u").strip())
    if uid < 10000:
        raise RuntimeError("Validation requires an Android application UID")
    results = {}
    for name, entry in plan_data["pending"].items():
        try:
            status, detail = validate(entry, plan_data)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            status, detail = "error", str(exc)
            if isinstance(exc, subprocess.CalledProcessError):
                detail += "\n" + (exc.stderr or "") + "\n" + (exc.stdout or "")
        results[name] = {"schema": 1, "architecture": ARCH, "package": name,
                         "version": entry["version"], "key": entry["key"], "status": status,
                         "run_id": os.environ["GITHUB_RUN_ID"],
                         "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                         "detail": detail[-4000:]}
        print(f"{name}: {status} {detail}", flush=True)
    save_state(results)
    shell("pm", "clear", APP)
    if any(r["status"] != "passed" for r in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    directory = Path(os.environ["VALIDATION_DIR"])
    directory.mkdir(parents=True, exist_ok=True)
    if sys.argv[1:] == ["plan"]:
        plan(directory)
    elif sys.argv[1:] == ["run"]:
        run(directory)
    else:
        raise SystemExit("Usage: validate.py plan|run")

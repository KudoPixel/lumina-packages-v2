#!/usr/bin/env python3
"""Validate signed, published Android packages in isolated installation roots."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import shlex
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
REMOTE = "/data/local/tmp/lv"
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
        "repository_reader": sha256(ROOT / "website/repository.py"),
        "release_reader": sha256(ROOT / "scripts/release_io.py"),
        "dependency_resolver": sha256(ROOT / "scripts/recipes.py"),
    }
    baseline = sorted(closure(["pacman"], catalog))
    head = state_head()
    pending = {}
    for name, commands in sorted(definitions.items()):
        if not NAME.fullmatch(name):
            raise ValueError("Invalid test package name: " + name)
        if name not in catalog:
            print("Not published:", name)
            continue
        dependencies = sorted(closure([name], catalog))
        installed = sorted(set(baseline) | set(dependencies))
        identity = {"architecture": ARCH, "package": name, "environment": environment,
                    "packages": {p: catalog[p]["sha256"] for p in installed},
                    "commands": commands}
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        previous = read_state(head, name)
        if previous.get("key") == key and previous.get("status") == "passed":
            print("Already validated:", name)
            continue
        pending[name] = {"key": key, "version": catalog[name]["version"], "commands": commands,
                         "installed": {p: catalog[p]["version"] for p in installed},
                         "files": [catalog[p]["filename"] for p in dependencies if p not in baseline]}
    if pending:
        release = release_by_tag(repo, ARCH, required=True)
        assets = list_assets(repo, release)
        store = directory / "packages"
        store.mkdir()
        home = directory / "gnupg"
        home.mkdir(mode=0o700)
        key_path = download_asset(repo, assets["lumina-signing.asc"], directory / "lumina-signing.asc")
        subprocess.run(["gpg", "--homedir", str(home), "--batch", "--import", str(key_path)], check=True)
        for filename in ["lumina-bootstrap.tar.zst", *sorted({f for p in pending.values() for f in p["files"]})]:
            path = download_asset(repo, assets[filename], store / filename)
            download_asset(repo, assets[filename + ".sig"], store / (filename + ".sig"))
            verify(path, home, fingerprint)
            if filename != "lumina-bootstrap.tar.zst":
                expected = next(p["sha256"] for p in catalog.values() if p["filename"] == filename)
                if sha256(path) != expected:
                    raise ValueError("Package differs from signed index: " + filename)
        (directory / "plan.json").write_text(json.dumps({
            "baseline": {p: catalog[p]["version"] for p in baseline},
            "pending": pending,
        }, indent=2))
    print("Selected:", ", ".join(pending) or "(none)", flush=True)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write("pending=" + str(bool(pending)).lower() + "\n")


def adb(*args, timeout=180):
    return subprocess.run(["adb", *map(str, args)], timeout=timeout, check=True,
                          capture_output=True, text=True).stdout


def shell(command, timeout=120):
    return adb("shell", "-T", command, timeout=timeout)


def remote(command, timeout=120):
    marker = "__LUMINA_EXIT__"
    result = subprocess.run(
        ["adb", "shell", "-T", command + "; rc=$?; printf '\\n" + marker + "%s\\n' \"$rc\""],
        timeout=timeout, check=True, capture_output=True, text=True)
    stdout, separator, code = result.stdout.rpartition("\n" + marker)
    if not separator or not code.strip().isdigit():
        raise RuntimeError("Missing guest exit status")
    return int(code.strip()), stdout.strip(), result.stderr.strip()


def checked(command, timeout=120):
    code, stdout, stderr = remote(command, timeout)
    if code:
        raise RuntimeError(f"Guest command failed ({code}): {stdout}\n{stderr}")
    return stdout


def installed_packages(env, pacman):
    return dict(line.split(None, 1) for line in checked(env + pacman + " -Q").splitlines())


def validate(name, entry, baseline):
    case = REMOTE + "/" + name
    prefix = case + "/prefix"
    quote = shlex.quote
    checked("mkdir -p " + quote(prefix) + " " + quote(case + "/home") + " " + quote(case + "/tmp"))
    checked("tar --no-same-owner -xf " + REMOTE + "/bootstrap.tar -C " + quote(prefix))
    env = ("export PATH=" + quote(prefix + "/bin:/system/bin") +
           " HOME=" + quote(case + "/home") + " TMPDIR=" + quote(case + "/tmp") +
           " LUMINA_ROOT=" + quote(prefix) + "; cd " + quote(case + "/home") + " || exit 1; ")
    pacman = quote(prefix + "/bin/pacman")
    if installed_packages(env, pacman) != baseline:
        raise RuntimeError("Bootstrap packages differ from signed repository snapshot")
    if entry["files"]:
        checked("sed -i 's/^LocalFileSigLevel = Optional$/LocalFileSigLevel = Required/' " +
                quote(prefix + "/etc/pacman.conf"))
        command = env + pacman + " -U --noconfirm " + " ".join(
            quote(REMOTE + "/packages/" + f) for f in entry["files"])
        code, output, stderr = remote(command, 240)
        if code:
            return "failed", "Installation failed: " + output + "\n" + stderr
    if installed_packages(env, pacman) != entry["installed"]:
        return "failed", "Installed packages differ from the declared closure"
    for test in entry["commands"]:
        binary, *args = test["command"]
        command = env + shlex.join([prefix + "/bin/" + binary, *args])
        code, output, stderr = remote(command, test.get("timeout", 60))
        print(f"{name}: {binary}: exit={code}\n{output}\n{stderr}", flush=True)
        if code != test.get("exit_code", 0) or output != test.get("stdout", output):
            return "failed", f"{binary}: exit={code}, stdout={output}, stderr={stderr}"
    return "passed", ""


def run(directory):
    plan_data = json.loads((directory / "plan.json").read_text())
    if shell("getprop ro.product.cpu.abi").strip() != ARCH or shell("getprop ro.build.version.sdk").strip() != "28":
        raise RuntimeError("Unexpected Android target")
    if shell("id -u").strip() == "0":
        raise RuntimeError("Validation requires an unprivileged Android shell")
    checked("mkdir -p " + REMOTE + "/packages")
    store = directory / "packages"
    bootstrap = directory / "bootstrap.tar"
    subprocess.run(["zstd", "-d", "-f", str(store / "lumina-bootstrap.tar.zst"),
                    "-o", str(bootstrap)], check=True)
    adb("push", bootstrap, REMOTE + "/bootstrap.tar")
    for path in sorted(store.glob("*.pkg.tar.zst*")):
        adb("push", path, REMOTE + "/packages/" + path.name)
    results = {}
    for name, entry in plan_data["pending"].items():
        try:
            status, detail = validate(name, entry, plan_data["baseline"])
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
        try:
            checked("rm -rf " + shlex.quote(REMOTE + "/" + name))
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            print("Cleanup failed:", exc, flush=True)
    save_state(results)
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

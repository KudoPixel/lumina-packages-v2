#!/usr/bin/env python3
"""Select unpublished recipes and compute content-based build cache keys."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
from recipes import outputs, closure, filename, supports_profile
from build_state import successful_builds
from urllib.parse import urlencode
from release_io import api_get, download_asset, list_assets, release_by_tag

ROOT = Path(__file__).resolve().parents[1]

def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()

def catalog_for(profile_name):
    recipes, catalog, owners = {}, {}, {}
    for path in sorted((ROOT / "packages").glob("*/recipe.json")):
        recipe = json.loads(path.read_text())
        if not supports_profile(recipe, profile_name):
            continue
        base = recipe["name"]
        recipes[base] = recipe
        for name, meta in outputs(recipe).items():
            if name in catalog:
                raise ValueError("duplicate package: " + name)
            catalog[name], owners[name] = meta, base
    graph = {}
    for base, recipe in recipes.items():
        deps = list(recipe.get("build_dependencies", []))
        for meta in outputs(recipe).values():
            deps.extend(meta.get("dependencies", []))
        graph[base] = sorted({owners[n] for n in closure(deps, catalog) if owners[n] != base})
    return recipes, catalog, owners, graph

def publication_graph(graph):
    # A new repository must publish Pacman's bootstrap closure first.
    return {base: sorted(set(deps) | ({"pacman"} if base != "pacman" and "pacman" in graph else set()))
            for base, deps in graph.items()}

def snapshot(arch, include_index=True):
    repo = os.environ["GITHUB_REPOSITORY"]
    release = release_by_tag(repo, arch)
    if release is None:
        return set(), set()
    listed = list_assets(repo, release)
    assets = {name for name, asset in listed.items() if asset['state'] == 'uploaded'}
    indexed = set()
    if include_index and {"lumina.db", "lumina.db.sig"} <= assets:
        with tempfile.TemporaryDirectory() as tmp:
            path = download_asset(repo, listed["lumina.db"], Path(tmp) / "lumina.db")
            with tarfile.open(path, "r:*") as db:
                for member in db.getmembers():
                    if member.isfile() and member.name.endswith("/desc"):
                        lines = db.extractfile(member).read().decode().splitlines()
                        if "%FILENAME%" in lines:
                            indexed.add(lines[lines.index("%FILENAME%") + 1])
    return assets, indexed

def key_for(base, profile_name, graph):
    h = hashlib.sha256()
    seen = set()
    def add(path):
        h.update(str(path.relative_to(ROOT)).encode() + b"\0" + path.read_bytes() + b"\0")
    def visit(name):
        if name in seen:
            return
        seen.add(name)
        for path in sorted((ROOT / "packages" / name).rglob("*")):
            if path.is_file():
                add(path)
        recipe = json.loads((ROOT / "packages" / name / "recipe.json").read_text())
        for relative in sorted(recipe.get("build_inputs", [])):
            path = (ROOT / relative).resolve()
            if not path.is_relative_to(ROOT / "scripts") or not path.is_file():
                raise ValueError("invalid shared build input: " + relative)
            add(path)
        for dep in graph[name]:
            visit(dep)
    for name in ("build.py", "package.py", "recipes.py", "native.py", "release_io.py"):
        add(ROOT / "scripts" / name)
    add(ROOT / "profiles" / (profile_name + ".json"))
    visit(base)
    return h.hexdigest()

def cache_key(profile, base, build_key):
    return f"packages-v1-{profile}-{base}-{build_key}"


def package_caches(profile):
    """List complete package caches on the current ref, not compiler caches."""
    repo = os.environ["GITHUB_REPOSITORY"]
    ref = os.environ["GITHUB_REF"]
    keys = set()
    page = 1
    while True:
        query = urlencode({"ref": ref, "key": f"packages-v1-{profile}-",
                           "per_page": 100, "page": page})
        result = api_get(f"repos/{repo}/actions/caches?{query}")
        batch = result["actions_caches"]
        keys.update(item["key"] for item in batch
                    if item["ref"] == ref and item["size_in_bytes"] > 0)
        if len(batch) < 100:
            return keys
        page += 1


def build_selection(pending, graph, requested, follow_dependents):
    """Select requested builds and their unpublished dependency closure."""
    selected = set()
    active = set()

    def visit(base):
        if base in active:
            raise ValueError("recipe dependency cycle: " + base)
        if base in selected or not pending[base]:
            return
        active.add(base)
        for dep in graph[base]:
            visit(dep)
        active.remove(base)
        selected.add(base)

    for base in sorted(requested):
        visit(base)
    if follow_dependents:
        while True:
            size = len(selected)
            for base, deps in graph.items():
                if pending[base] and set(deps) & selected:
                    visit(base)
            if len(selected) == size:
                break
    return selected


def recovery_selection(pending, graph, selected, recoverable):
    """Recover candidates without scheduling unrelated dependency builds."""
    recovery = set()
    while True:
        eligible = {base for base in recoverable - selected - recovery
                    if pending[base] and all(
                        not pending[dep] or dep in selected or dep in recovery
                        for dep in graph[base])}
        if not eligible:
            return recovery
        recovery.update(eligible)


def publication_state(files, assets, indexed):
    """Return whether publication is pending and all signed assets exist."""
    signed = all({file, file + ".sig"} <= assets for file in files)
    return not signed or any(file not in indexed for file in files), signed


def plan_builds(profile_name, package="", before="", allow_unsupported=False):
    """Resolve selected recipes, content keys and selected publication dependencies."""
    profile = json.loads((ROOT / "profiles" / (profile_name + ".json")).read_text())
    assets, indexed = snapshot(profile["arch"], include_index=True)
    Path("published.json").write_text(json.dumps(sorted(assets)))
    recipes, catalog, owners, graph = catalog_for(profile_name)
    schedule_graph = publication_graph(graph)
    pending, signed = {}, {}
    for base, recipe in recipes.items():
        files = [filename(m, profile) for m in outputs(recipe).values()]
        pending[base], signed[base] = publication_state(files, assets, indexed)
    requested = set()
    if package.strip():
        for name in package.replace(",", " ").split():
            base = owners.get(name, name)
            if base not in recipes:
                if allow_unsupported:
                    known = [json.loads(p.read_text()) for p in (ROOT / "packages").glob("*/recipe.json")]
                    if any(name == r["name"] or name in outputs(r) for r in known):
                        continue
                raise ValueError("unknown recipe/package: " + name)
            requested.add(base)
    elif before and before.strip("0"):
        try:
            changed = command("git", "diff", "--name-only", before, "HEAD").splitlines()
        except subprocess.CalledProcessError:
            changed = ["scripts/build.py"]
        if any(p.startswith(("scripts/", "profiles/")) or p in (".github/workflows/build.yml", ".github/workflows/recipe.yml") for p in changed):
            requested.update(recipes)
        else:
            requested.update(p.split("/")[1] for p in changed
                             if p.startswith("packages/") and p.split("/")[1] in recipes)
    else:
        requested.update(recipes)
    selected = build_selection(pending, schedule_graph, requested,
                               not package and bool(before))
    keys = {base: key_for(base, profile_name, graph) for base in selected}
    recovery = set()
    # Explicit named dispatches retain their requested scope.
    if not package.strip():
        remaining = {base for base in recipes if pending[base] and base not in selected}
        recoverable = {base for base in remaining if signed[base]}
        unresolved = remaining - recoverable
        if unresolved:
            receipts = successful_builds(profile_name)
            caches = None
            for base in sorted(unresolved):
                key = key_for(base, profile_name, graph)
                recorded = key in receipts.get(base, set())
                if not recorded and caches is None:
                    caches = package_caches(profile_name)
                if recorded or cache_key(profile_name, base, key) in caches:
                    recoverable.add(base)
                    keys[base] = key
        recovery = recovery_selection(pending, schedule_graph, selected, recoverable)
        for base in recovery:
            if base not in keys:
                keys[base] = key_for(base, profile_name, graph)
        for base in recoverable - recovery:
            keys.pop(base, None)
        print("Publication recovery:", ", ".join(sorted(recovery)) or "(none)")
        print("Deferred recovery:", ", ".join(sorted(recoverable - recovery)) or "(none)")
    selected.update(recovery)
    print("Selected:", ", ".join(sorted(selected)) or "(none)")
    print("Already published:", ", ".join(sorted(b for b in requested if not pending[b])) or "(none)")
    return (
        {base: base in selected for base in recipes},
        {base: keys[base] for base in selected},
        {base: [dep for dep in schedule_graph[base] if dep in selected]
         for base in selected},
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--package", default="")
    ap.add_argument("--before", default="")
    ap.add_argument("--snapshot-only", action="store_true")
    ap.add_argument("--allow-unsupported", action="store_true")
    args = ap.parse_args()
    if args.snapshot_only:
        profile = json.loads((ROOT / "profiles" / (args.profile + ".json")).read_text())
        assets, _ = snapshot(profile["arch"], include_index=False)
        Path("published.json").write_text(json.dumps(sorted(assets)))
        return
    selected, keys, _ = plan_builds(args.profile, args.package, args.before,
                                    args.allow_unsupported)
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write("selected=" + json.dumps(selected, separators=(",", ":")) + "\n")
        f.write("keys=" + json.dumps(keys, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()

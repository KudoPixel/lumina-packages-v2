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
from recipes import outputs, closure, filename
from release_io import download_asset, list_assets, release_by_tag

ROOT = Path(__file__).resolve().parents[1]

def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()

def catalog_for(profile_name):
    recipes, catalog, owners = {}, {}, {}
    for path in sorted((ROOT / "packages").glob("*/recipe.json")):
        recipe = json.loads(path.read_text())
        if recipe["profile"] != profile_name:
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

def snapshot(arch, include_index=True):
    repo = os.environ["GITHUB_REPOSITORY"]
    release = release_by_tag(repo, arch)
    if release is None:
        return set(), set()
    listed = list_assets(repo, release)
    assets = set(listed)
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
    for name in ("build.py", "package.py", "recipes.py", "native.py"):
        add(ROOT / "scripts" / name)
    add(ROOT / "profiles" / (profile_name + ".json"))
    visit(base)
    return h.hexdigest()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--package", default="")
    ap.add_argument("--before", default="")
    ap.add_argument("--snapshot-only", action="store_true")
    args = ap.parse_args()
    profile = json.loads((ROOT / "profiles" / (args.profile + ".json")).read_text())
    assets, indexed = snapshot(profile["arch"], include_index=not args.snapshot_only)
    Path("published.json").write_text(json.dumps(sorted(assets)))
    if args.snapshot_only:
        return
    recipes, catalog, owners, graph = catalog_for(args.profile)
    pending = {}
    for base, recipe in recipes.items():
        pending[base] = any(
            file not in indexed or not {file, file + ".sig"} <= assets
            for file in (filename(m, profile) for m in outputs(recipe).values()))
    requested = set()
    if args.package.strip():
        for name in args.package.replace(",", " ").split():
            base = owners.get(name, name)
            if base not in recipes:
                raise ValueError("unknown recipe/package: " + name)
            requested.add(base)
    elif args.before and args.before.strip("0"):
        try:
            changed = command("git", "diff", "--name-only", args.before, "HEAD").splitlines()
        except subprocess.CalledProcessError:
            changed = ["scripts/build.py"]
        if any(p.startswith(("scripts/", "profiles/", ".github/workflows/")) for p in changed):
            requested.update(recipes)
        else:
            requested.update(p.split("/")[1] for p in changed
                             if p.startswith("packages/") and p.split("/")[1] in recipes)
    else:
        requested.update(recipes)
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
    for base in requested:
        visit(base)
    if not args.package and args.before:
        again = True
        while again:
            size = len(selected)
            for base, deps in graph.items():
                if pending[base] and set(deps) & selected:
                    visit(base)
            again = len(selected) != size
    keys = {base: key_for(base, args.profile, graph) for base in selected}
    print("Selected:", ", ".join(sorted(selected)) or "(none)")
    print("Already published:", ", ".join(sorted(b for b in requested if not pending[b])) or "(none)")
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write("selected=" + json.dumps({b: b in selected for b in recipes}, separators=(",", ":")) + "\n")
        f.write("keys=" + json.dumps(keys, separators=(",", ":")) + "\n")

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Independent Lumina cross-build driver. No target binaries execute on host."""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import argparse
import runpy
from recipes import outputs, filename, closure, depname, supports_profile
from release_io import download_named_asset, list_assets, release_by_tag

ROOT = pathlib.Path(__file__).resolve().parents[1]
JOBS = str(min(os.cpu_count() or 2, 8))
def run(*args, cwd=None, env=None):
    args = [str(x) for x in args]
    print("+", subprocess.list2cmdline(args), flush=True)
    subprocess.run(args, cwd=cwd, env=env, check=True)

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def fetch(spec, *, omit_symlinks=()):
    archive = WORK / "downloads" / spec["url"].split("/")[-1]
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        partial = archive.with_suffix(archive.suffix + ".part")
        run("curl", "--fail", "--location", "--retry", "3", "--output", partial, spec["url"])
        partial.rename(archive)
    algorithm = "sha256" if "sha256" in spec else "sha512"
    with archive.open("rb") as f:
        actual = hashlib.file_digest(f, algorithm).hexdigest()
    if actual != spec[algorithm]:
        archive.unlink()
        raise RuntimeError("source hash mismatch: " + spec["name"])
    dest = WORK / "sources" / spec["name"]
    dest.mkdir(parents=True, exist_ok=False)
    def source_filter(member, path):
        if member.issym() and (member.name, member.linkname) in omit_symlinks:
            return None
        return tarfile.data_filter(member, path)

    with tarfile.open(archive) as tar:
        tar.extractall(dest, filter=source_filter)
    children = list(dest.iterdir())
    if len(children) != 1 or not children[0].is_dir():
        raise RuntimeError("unexpected source archive layout")
    return children[0]

def cmake(src, *opts):
    build = src.parent / "build"
    run("cmake", "-S", src, "-B", build, "-G", "Ninja",
        "-DCMAKE_TOOLCHAIN_FILE=" + str(TOOL.parents[3] / "build/cmake/android.toolchain.cmake"),
        "-DANDROID_ABI=" + PROFILE["abi"], "-DANDROID_PLATFORM=android-" + str(PROFILE["api"]),
        "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_INSTALL_PREFIX=" + str(PREFIX),
        "-DCMAKE_PREFIX_PATH=" + str(PREFIX), "-DCMAKE_FIND_ROOT_PATH=" + str(PREFIX),
        "-DCMAKE_INSTALL_LIBDIR=lib", "-DBUILD_SHARED_LIBS=ON",
        *opts, env=ENV)
    run("cmake", "--build", build, "--parallel", JOBS, env=ENV)
    run("cmake", "--install", build, env=ENV)

def autotools(src, *opts):
    run(src / "configure", "--host=" + TRIPLE, "--prefix=" + str(PREFIX),
        "--enable-shared", "--disable-static", *opts, cwd=src, env=ENV)
    run("make", "-j" + JOBS, cwd=src, env=ENV)
    run("make", "install", cwd=src, env=ENV)


def build(recipe_path, profile_path, catalog, existing, dependency_files):
    global RECIPE, RECIPE_DIR, PROFILE, WORK, PREFIX, TOOL, TRIPLE, CC, CXX, ENV
    RECIPE_DIR = recipe_path.parent
    RECIPE = json.loads(recipe_path.read_text())
    PROFILE = json.loads(profile_path.read_text())
    WORK = ROOT / "work" / PROFILE["arch"] / RECIPE["name"]
    PREFIX = WORK / "prefix"
    TOOL = pathlib.Path(os.environ["ANDROID_NDK_HOME"]) / "toolchains/llvm/prebuilt/linux-x86_64"
    TRIPLE = PROFILE["triple"]
    compiler_triple = PROFILE.get("compiler_triple", TRIPLE)
    CC = TOOL / "bin" / (compiler_triple + str(PROFILE["api"]) + "-clang")
    CXX = TOOL / "bin" / (compiler_triple + str(PROFILE["api"]) + "-clang++")
    if WORK.exists():
        shutil.rmtree(WORK)
    PREFIX.mkdir(parents=True)
    source_cache = ROOT / ".cache" / "sources" / RECIPE["name"]
    source_cache.mkdir(parents=True, exist_ok=True)
    (WORK / "downloads").symlink_to(source_cache, target_is_directory=True)
    ENV = os.environ.copy()
    ENV.update(CC=str(CC), CXX=str(CXX), AR=str(TOOL / "bin/llvm-ar"),
               RANLIB=str(TOOL / "bin/llvm-ranlib"), STRIP=str(TOOL / "bin/llvm-strip"),
               CFLAGS="-O2 -fPIC", CPPFLAGS="-I" + str(PREFIX / "include"),
               LDFLAGS="-L" + str(PREFIX / "lib"), PKG_CONFIG_LIBDIR=str(PREFIX / "lib/pkgconfig"),
               PKG_CONFIG_PATH="", PKG_CONFIG="/usr/bin/pkg-config")
    if shutil.which("ccache") and ENV.get("CCACHE_DIR"):
        ENV["CC"] = "ccache " + str(CC)
        ENV["CXX"] = "ccache " + str(CXX)
        ENV["CMAKE_C_COMPILER_LAUNCHER"] = "ccache"
        ENV["CMAKE_CXX_COMPILER_LAUNCHER"] = "ccache"
    # Build dependencies live in a separate prefix; only newly installed
    # files enter output packages.
    deps = WORK / "dependencies"
    deps.mkdir()
    for name in closure(RECIPE.get("build_dependencies", []), catalog):
        archive = dependency_files(name)
        run("bsdtar", "-xf", archive, "-C", deps,
            "--exclude=.PKGINFO", "--exclude=.BUILDINFO", "--exclude=.MTREE")
    ENV["CPPFLAGS"] += " -I" + str(deps / "include")
    ENV["LDFLAGS"] += " -L" + str(deps / "lib")
    ENV["PKG_CONFIG_LIBDIR"] += os.pathsep + os.pathsep.join(map(str, (PREFIX / "share/pkgconfig", deps / "lib/pkgconfig", deps / "share/pkgconfig")))
    globals()["DEPS"] = deps
    if RECIPE["adapter"] == "custom":
        runpy.run_path(str(RECIPE_DIR / "build.py"), init_globals=globals())
    else:
        for spec in RECIPE["sources"]:
            src = fetch(spec)
            opts = spec.get("options", [])
            if spec["adapter"] == "cmake":
                cmake(src / spec.get("source_dir", "."), *opts)
            elif spec["adapter"] == "autotools":
                autotools(src, *opts)
            else:
                raise ValueError("use a recipe-local custom adapter for " + spec["adapter"])
        payload = WORK / "payload"
        payload.mkdir()
        for folder in ("bin", "lib", "include", "share", "etc"):
            if (PREFIX / folder).exists():
                shutil.copytree(PREFIX / folder, payload / folder, symlinks=True)
        for p in payload.rglob("*"):
            if p.is_file() and not p.is_symlink():
                with p.open("rb") as stream:
                    elf = stream.read(4) == b"\x7fELF"
                if elf:
                    run(TOOL / "bin/llvm-strip", "--strip-unneeded", p)
                    rpath = "$ORIGIN" if p.parent == payload / "lib" else "$ORIGIN/../lib"
                    run("patchelf", "--set-rpath", rpath, p)
        licenses = payload / "share/licenses" / RECIPE["name"]
        licenses.mkdir(parents=True, exist_ok=True)
        for spec in RECIPE["sources"]:
            target = licenses / spec["name"]
            target.mkdir(exist_ok=True)
            for p in next((WORK / "sources" / spec["name"]).iterdir()).iterdir():
                if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING", "COPYRIGHT", "NOTICE")):
                    shutil.copy2(p, target / p.name)
        shutil.copy2(recipe_path, licenses / "sources.json")
    group = outputs(RECIPE)
    roots = {name: WORK / "outputs" / name for name in group}
    if len(group) == 1 and (WORK / "payload").exists():
        roots[next(iter(group))] = WORK / "payload"
    # Package each output once, with only the declared runtime closure.
    for name, meta in group.items():
        file = filename(meta, PROFILE)
        if file in existing and file + ".sig" in existing:
            continue
        if not roots[name].is_dir():
            raise RuntimeError("missing output payload: " + name)
        libdirs = []
        for dep in closure(meta.get("dependencies", []), catalog):
            if dep in roots:
                libdirs.append(roots[dep] / "lib")
            else:
                # External runtime packages have been staged by build_dependencies.
                libdirs.append(deps / "lib")
        run(sys.executable, ROOT / "scripts/package.py", roots[name],
            ROOT / "dist", recipe_path, profile_path, name, *libdirs)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--package", default="")
    parser.add_argument("--published", type=pathlib.Path)
    parser.add_argument("--only", action="store_true", help="build the selected recipe only; dependencies must already exist")
    args = parser.parse_args()
    profile_path = ROOT / "profiles" / (args.profile + ".json")
    profile = json.loads(profile_path.read_text())
    existing = set(json.loads(args.published.read_text())) if args.published else set()
    recipes = {}
    catalog = {}
    owners = {}
    for path in sorted((ROOT / "packages").glob("*/recipe.json")):
        recipe = json.loads(path.read_text())
        if path.parent.name != recipe["name"]:
            raise ValueError("recipe directory does not match package base")
        if not supports_profile(recipe, args.profile):
            continue
        recipes[recipe["name"]] = path
        for name, meta in outputs(recipe).items():
            if name in catalog:
                raise ValueError("duplicate package: " + name)
            catalog[name] = meta
            owners[name] = recipe["name"]
    for name in catalog:
        closure([name], catalog)
    cache = ROOT / "work" / profile["arch"] / "dependency-downloads"
    cache.mkdir(parents=True, exist_ok=True)
    repo = os.environ["GITHUB_REPOSITORY"]
    release = None
    assets = {}
    def dependency_file(name):
        nonlocal release
        file = filename(catalog[name], profile)
        local = ROOT / "dist" / file
        if local.exists():
            return local
        if file not in existing or file + ".sig" not in existing:
            raise RuntimeError("build dependency not available: " + file)
        if release is None:
            release = release_by_tag(repo, profile["arch"], required=True)
            assets.update(list_assets(repo, release))
        for asset in ("lumina-signing.asc", file, file + ".sig"):
            if not (cache / asset).exists():
                download_named_asset(repo, release, assets, cache / asset)
        home = cache / "gnupg"
        home.mkdir(mode=0o700, exist_ok=True)
        listing = subprocess.check_output(["gpg", "--batch", "--with-colons", "--show-keys",
            str(cache / "lumina-signing.asc")], text=True)
        fingerprints = []
        primary = False
        for line in listing.splitlines():
            fields = line.split(":")
            if fields[0] == "pub":
                primary = True
            elif fields[0] == "fpr" and primary:
                fingerprints.append(fields[9])
                primary = False
        if fingerprints != [os.environ["GPG_FINGERPRINT"].strip().upper()]:
            raise RuntimeError("build dependency signing key mismatch")
        run("gpg", "--homedir", home, "--batch", "--import", cache / "lumina-signing.asc")
        run("gpg", "--homedir", home, "--batch", "--verify", cache / (file + ".sig"), cache / file)
        return cache / file
    done = set()
    active = set()
    def visit(base):
        if base in done:
            return
        if base in active:
            raise ValueError("build dependency cycle: " + base)
        active.add(base)
        path = recipes[base]
        recipe = json.loads(path.read_text())
        for dep in closure(recipe.get("build_dependencies", []), catalog):
            owner = owners[dep]
            if owner != base and not args.only:
                visit(owner)
        group = outputs(recipe)
        pending = [name for name, meta in group.items()
                   if not all(x in existing for x in (filename(meta, profile), filename(meta, profile)+".sig"))]
        if pending:
            build(path, profile_path, catalog, existing, dependency_file)
        else:
            print("Already published:", base)
        active.remove(base)
        done.add(base)
    if args.package:
        base = owners.get(args.package, args.package)
        if base not in recipes:
            raise ValueError("package not found for profile")
        visit(base)
    else:
        for base in recipes:
            visit(base)

if __name__ == "__main__":
    main()

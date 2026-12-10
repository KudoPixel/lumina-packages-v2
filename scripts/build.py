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

ROOT = pathlib.Path(__file__).resolve().parents[1]
JOBS = str(min(os.cpu_count() or 2, 8))
def run(*args, cwd=None, env=None):
    args = [str(x) for x in args]
    print("+", subprocess.list2cmdline(args), flush=True)
    subprocess.run(args, cwd=cwd, env=env, check=True)

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def fetch(spec):
    archive = WORK / "downloads" / spec["url"].split("/")[-1]
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        run("curl", "--fail", "--location", "--retry", "3", "--output", archive, spec["url"])
    if digest(archive) != spec["sha256"]:
        raise RuntimeError("source hash mismatch: " + spec["name"])
    dest = WORK / "sources" / spec["name"]
    dest.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive) as tar:
        tar.extractall(dest, filter="data")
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


def build(recipe_path, profile_path):
    global RECIPE, RECIPE_DIR, PROFILE, WORK, PREFIX, TOOL, TRIPLE, CC, CXX, ENV
    RECIPE_DIR = recipe_path.parent
    RECIPE = json.loads(recipe_path.read_text())
    PROFILE = json.loads(profile_path.read_text())
    WORK = ROOT / "work" / PROFILE["arch"] / RECIPE["name"]
    PREFIX = WORK / "prefix"
    TOOL = pathlib.Path(os.environ["ANDROID_NDK_HOME"]) / "toolchains/llvm/prebuilt/linux-x86_64"
    TRIPLE = PROFILE["triple"]
    CC = TOOL / "bin" / (TRIPLE + str(PROFILE["api"]) + "-clang")
    CXX = TOOL / "bin" / (TRIPLE + str(PROFILE["api"]) + "-clang++")
    if WORK.exists():
        shutil.rmtree(WORK)
    PREFIX.mkdir(parents=True)
    ENV = os.environ.copy()
    ENV.update(CC=str(CC), CXX=str(CXX), AR=str(TOOL / "bin/llvm-ar"),
               RANLIB=str(TOOL / "bin/llvm-ranlib"), STRIP=str(TOOL / "bin/llvm-strip"),
               CFLAGS="-O2 -fPIC", CPPFLAGS="-I" + str(PREFIX / "include"),
               LDFLAGS="-L" + str(PREFIX / "lib"), PKG_CONFIG_LIBDIR=str(PREFIX / "lib/pkgconfig"),
               PKG_CONFIG_PATH="", PKG_CONFIG="/usr/bin/pkg-config")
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
    run(sys.executable, ROOT / "scripts/package.py", WORK / "payload",
        ROOT / "dist", recipe_path, profile_path)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--package", default="")
    parser.add_argument("--published", type=pathlib.Path)
    args = parser.parse_args()
    profile_path = ROOT / "profiles" / (args.profile + ".json")
    profile = json.loads(profile_path.read_text())
    existing = set(json.loads(args.published.read_text())) if args.published else set()
    recipes = sorted((ROOT / "packages").glob("*/recipe.json"))
    selected = 0
    for recipe_path in recipes:
        recipe = json.loads(recipe_path.read_text())
        if recipe_path.parent.name != recipe["name"]:
            raise ValueError("recipe directory does not match package name")
        if args.package and recipe["name"] != args.package:
            continue
        if recipe["profile"] != args.profile:
            continue
        selected += 1
        filename = f"{recipe['name']}-{recipe['version']}-{recipe['pkgrel']}-{profile['arch']}.pkg.tar.zst"
        if filename in existing and filename+".sig" in existing:
            print("Already published:", filename)
            continue
        build(recipe_path, profile_path)
    if args.package and not selected:
        raise ValueError("package not found for profile")

if __name__ == "__main__":
    main()

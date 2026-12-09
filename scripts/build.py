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
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
PREFIX = WORK / "prefix"
OUT = ROOT / "dist"
RECIPE = json.loads((ROOT / "packages/pacman/recipe.json").read_text())
PROFILE = json.loads((ROOT / "profiles/android-aarch64.json").read_text())
TOOL = pathlib.Path(os.environ["ANDROID_NDK_HOME"]) / "toolchains/llvm/prebuilt/linux-x86_64"
TRIPLE = PROFILE["triple"]
CC = TOOL / "bin" / (TRIPLE + str(PROFILE["api"]) + "-clang")
CXX = TOOL / "bin" / (TRIPLE + str(PROFILE["api"]) + "-clang++")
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

def build_one(spec, src):
    name = spec["name"]
    if name == "zlib":
        run("./configure", "--prefix=" + str(PREFIX), "--shared", cwd=src, env=ENV)
        run("make", "-j" + JOBS, cwd=src, env=ENV)
        run("make", "install", cwd=src, env=ENV)
    elif name == "zstd":
        cmake(src / "build/cmake", "-DZSTD_BUILD_PROGRAMS=OFF", "-DZSTD_BUILD_TESTS=OFF",
              "-DZSTD_BUILD_STATIC=OFF", "-DZSTD_BUILD_SHARED=ON")
    elif name == "openssl":
        env = ENV.copy()
        env["ANDROID_NDK_ROOT"] = str(TOOL.parents[3])
        env["PATH"] = str(TOOL / "bin") + os.pathsep + env["PATH"]
        for key in ("CC","CXX","AR","RANLIB","STRIP","CFLAGS","CPPFLAGS","LDFLAGS"):
            env.pop(key, None)
        run("./Configure", "android-arm64", "-D__ANDROID_API__=" + str(PROFILE["api"]),
            "--prefix=" + str(PREFIX), "--openssldir=/nonexistent/lumina/etc/ssl",
            "--libdir=lib", "shared", "no-tests", "no-module", cwd=src, env=env)
        run("make", "-j" + JOBS, cwd=src, env=env)
        run("make", "install_sw", cwd=src, env=env)
    elif name == "libarchive":
        cmake(src, "-DENABLE_TEST=OFF", "-DENABLE_TAR=OFF", "-DENABLE_CPIO=OFF",
              "-DENABLE_CAT=OFF", "-DENABLE_XATTR=OFF", "-DENABLE_ACL=OFF",
              "-DENABLE_ZSTD=ON", "-DENABLE_ZLIB=ON", "-DENABLE_OPENSSL=ON",
              "-DENABLE_LIBXML2=OFF", "-DENABLE_EXPAT=OFF", "-DENABLE_ICONV=OFF",
              "-DENABLE_LZMA=OFF", "-DENABLE_BZip2=OFF", "-DENABLE_LZ4=OFF")
    elif name == "curl":
        cmake(src, "-DBUILD_CURL_EXE=OFF", "-DBUILD_TESTING=OFF", "-DBUILD_LIBCURL_DOCS=OFF",
              "-DCURL_USE_OPENSSL=ON", "-DCURL_USE_LIBPSL=OFF", "-DCURL_USE_LIBSSH2=OFF",
              "-DCURL_BROTLI=OFF", "-DCURL_ZSTD=OFF", "-DUSE_NGHTTP2=OFF",
              "-DCURL_CA_BUNDLE=none", "-DCURL_CA_PATH=none")
    elif name == "libgpg-error":
        # AArch64 Android lock layout is supplied by the upstream-compatible port reference.
        shutil.copy2(ROOT / "packages/pacman/compat/lock-obj-pub.aarch64-unknown-linux-android.h",
                     src / "src/syscfg/lock-obj-pub.aarch64-unknown-linux-android.h")
        autotools(src, "--disable-doc", "--disable-tests", "--enable-install-gpg-error-config")
    elif name == "libassuan":
        autotools(src, "--with-libgpg-error-prefix=" + str(PREFIX))
    elif name == "gpgme":
        autotools(src, "--disable-gpg-test", "--with-gpg=/nonexistent/lumina/bin/gpg",
                  "--without-gpgsm", "--without-g13", "--without-gpgconf",
                  "--with-libgpg-error-prefix=" + str(PREFIX),
                  "--with-libassuan-prefix=" + str(PREFIX), "ac_cv_path_YAT2M=:")
    elif name == "pacman":
        cross = WORK / "android.ini"
        cross.write_text("[binaries]\n" + "c = " + repr(str(CC)) + "\n" +
                         "ar = " + repr(str(TOOL / "bin/llvm-ar")) + "\n" +
                         "strip = " + repr(str(TOOL / "bin/llvm-strip")) + "\n" +
                         "pkg-config = '/usr/bin/pkg-config'\n" +
                         "[host_machine]\nsystem = 'android'\ncpu_family = 'aarch64'\n"
                         "cpu = 'aarch64'\nendian = 'little'\n"
                         "[properties]\nneeds_exe_wrapper = true\n"
                         "pkg_config_libdir = " + repr(str(PREFIX / "lib/pkgconfig")) + "\n")
        build = src.parent / "build"
        run("meson", "setup", build, src, "--cross-file", cross, "--buildtype=release",
            "--prefix=/nonexistent/lumina", "--libdir=lib", "-Droot-dir=/nonexistent/lumina",
            "-Dscriptlet-shell=/system/bin/sh", "-Dcurl=enabled", "-Dgpgme=enabled",
            "-Dcrypto=openssl", "-Di18n=false", "-Ddoc=disabled", "-Ddoxygen=disabled",
            "-Dpkg-ext=.pkg.tar.zst", env=ENV)
        run("meson", "compile", "-C", build, "-j", JOBS, env=ENV)
        stage = WORK / "pacman-install"
        run("meson", "install", "-C", build, "--destdir", stage, env=ENV)
        installed = stage / "nonexistent/lumina"
        payload = WORK / "payload"
        (payload / "bin").mkdir(parents=True)
        (payload / "lib").mkdir()
        for name in ("pacman", "pacman-conf", "vercmp", "testpkg"):
            p = installed / "bin" / name
            if p.is_file():
                shutil.copy2(p, payload / "bin" / name)
        for source in (PREFIX / "lib", installed / "lib"):
            for p in source.glob("*.so*"):
                if p.is_symlink() or p.is_file():
                    target = payload / "lib" / p.name
                    if target.exists() or target.is_symlink():
                        raise RuntimeError("duplicate library: " + p.name)
                    shutil.copy2(p, target, follow_symlinks=False)
        # Only ELF runtime objects, no host tools or non-relocatable helper scripts.
        for folder, rpath in (("bin", "$ORIGIN/../lib"), ("lib", "$ORIGIN")):
            for p in (payload / folder).iterdir():
                if p.is_symlink():
                    continue
                run(TOOL / "bin/llvm-strip", "--strip-unneeded", p)
                run("patchelf", "--set-rpath", rpath, p)
        license_dir = payload / "share/licenses/pacman"
        license_dir.mkdir(parents=True)
        for s in RECIPE["sources"]:
            source_dir = next((WORK / "sources" / s["name"]).iterdir())
            target = license_dir / s["name"]
            target.mkdir()
            for p in source_dir.iterdir():
                if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING", "COPYRIGHT", "NOTICE")):
                    shutil.copy2(p, target / p.name)
        shutil.copy2(ROOT / "packages/pacman/recipe.json", license_dir / "sources.json")
    else:
        raise RuntimeError("unknown build adapter: " + name)

ENV = os.environ.copy()
ENV.update(CC=str(CC), CXX=str(CXX), AR=str(TOOL / "bin/llvm-ar"),
           RANLIB=str(TOOL / "bin/llvm-ranlib"), STRIP=str(TOOL / "bin/llvm-strip"),
           CFLAGS="-O2 -fPIC", CPPFLAGS="-I" + str(PREFIX / "include"),
           LDFLAGS="-L" + str(PREFIX / "lib"),
           PKG_CONFIG_LIBDIR=str(PREFIX / "lib/pkgconfig"), PKG_CONFIG_PATH="",
           PKG_CONFIG="/usr/bin/pkg-config")

def main():
    if WORK.exists():
        raise RuntimeError("use a clean workspace for each build")
    PREFIX.mkdir(parents=True)
    OUT.mkdir(exist_ok=False)
    if not CC.is_file():
        raise RuntimeError("NDK compiler not found")
    for spec in RECIPE["sources"]:
        build_one(spec, fetch(spec))
    run(sys.executable, ROOT / "scripts/package.py", WORK / "payload", OUT)

if __name__ == "__main__":
    main()

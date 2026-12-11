"""Canadian-cross build of the Espressif GNU toolchains for Android."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
from native import target_env

def checkout(g, name):
    spec = g["RECIPE"]["git_sources"][name]
    cache = g["WORK"] / "downloads" / (name + "-" + spec["commit"] + ".git")
    run = g["run"]
    if not cache.exists():
        temporary = cache.with_suffix(".part")
        shutil.rmtree(temporary, ignore_errors=True)
        run("git", "init", "--bare", temporary)
        run("git", "-C", temporary, "fetch", "--depth=1", spec["url"], spec["commit"])
        run("git", "-C", temporary, "update-ref", "refs/heads/source", spec["commit"])
        temporary.rename(cache)
    actual = subprocess.check_output(["git", "-C", str(cache), "rev-parse",
                                      "refs/heads/source"], text=True).strip()
    if actual != spec["commit"]:
        raise RuntimeError("Source revision mismatch: " + name)
    destination = g["WORK"] / "sources" / name
    run("git", "clone", "--no-local", "--branch", "source", cache, destination)
    return destination

def elf_header(path):
    if path.is_symlink() or not path.is_file():
        return None
    with path.open("rb") as stream:
        header = stream.read(20)
    if header[:4] != b"\x7fELF":
        return None
    if len(header) < 20 or header[4] not in (1, 2) or header[5] not in (1, 2):
        raise RuntimeError("Invalid ELF identification: " + str(path))
    return struct.unpack_from("<HH" if header[5] == 1 else ">HH", header, 16)

def runtime_data(reference, prefix, target):
    """Install vendor multilib target data, never Linux host executables."""
    target_machine = 94 if target.startswith("xtensa") else 243
    paths = [Path(target) / "include", Path(target) / "lib",
             Path("lib/gcc") / target, Path("picolibc")]
    def ignore(directory, names):
        skip = []
        for name in names:
            p = Path(directory) / name
            relative = p.relative_to(reference)
            # GCC's plugin directory contains host-specific binaries and
            # headers. Install the Android compiler's own plugin directory
            # through install-gcc rather than importing the reference host's.
            if (name == "plugin" and p.is_dir() and
                    relative.parts[:3] == ("lib", "gcc", target)):
                skip.append(name)
                continue
            if any(name == lib or name.startswith(lib + ".") for lib in
                   ("liblto_plugin.so", "libcc1plugin.so", "libcp1plugin.so")):
                skip.append(name)
                continue
            header = elf_header(p)
            if header and header != (1, target_machine):
                raise RuntimeError("Unexpected ELF in vendor target data: " + str(p))
        return skip
    for relative in paths:
        source = reference / relative
        if not source.is_dir():
            raise RuntimeError("Vendor target directory missing: " + str(relative))
        shutil.copytree(source, prefix / relative, symlinks=True, dirs_exist_ok=True, ignore=ignore)

def wrapper(g, source, name, version):
    run = g["run"]
    lock = """version = 4
[[package]]
name = "lazy_static"
version = "1.5.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "bbd2bcb4c963f2ddae06a2efc7e9f3591312473c50c6685e1f298068316e66fe"

[[package]]
name = "libc"
version = "0.2.175"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "6a82ae493e598baaea5209805c49bbf2ea7de956d50d7da0da1164f9c6d28543"

[[package]]
name = "%s"
version = "%s"
dependencies = ["lazy_static", "libc"]
""" % (name, version)
    (source / "Cargo.lock").write_text(lock)
    rust = "1.86.0"
    target = g["PROFILE"]["rust_target"]
    run("rustup", "toolchain", "install", rust, "--profile", "minimal", "--target", target)
    env = os.environ.copy()
    env["CARGO_TARGET_" + target.upper().replace("-", "_") + "_LINKER"] = str(g["CC"])
    env["CARGO_TARGET_DIR"] = str(g["WORK"] / "cargo")
    run("cargo", "+" + rust, "build", "--locked", "--release", "--target", target,
        cwd=source, env=env)
    return Path(env["CARGO_TARGET_DIR"]) / target / "release" / name

def component_for(relative, target):
    """Classify installed paths without changing the vendor toolchain layout."""
    parts = relative.parts
    name = relative.name

    def binary_component(tool):
        # The architecture-specific aliases have the same suffix as the
        # canonical tool, including the RISC-V assembler/objdump variants.
        tool = tool.split("-elf-", 1)[-1]
        if tool in {"addr2line", "ar", "as", "c++filt", "elfedit", "gprof",
                    "ld", "ld.bfd", "nm", "objcopy", "objdump", "ranlib",
                    "readelf", "size", "strings", "strip", "dlltool",
                    "windmc", "windres"} or tool.startswith(("as-xesp", "objdump-xesp")):
            return "binutils"
        return "gcc"

    # Picolibc has its own multilibs, C++ headers and GCC support objects.
    # Keep both libc variants in their original sysroot locations.
    pico = parts[0] == "picolibc"
    if pico:
        parts = parts[1:]
        if parts[:2] == ("lib", "gcc"):
            return "libgcc"
        if parts[0] == "share" and "libstdcxx" in parts:
            return "libstdc++"

    if parts[0] == "bin":
        return binary_component(name)
    if parts[0] == target:
        if parts[1] == "bin":
            return binary_component(name)
        if parts[1] in ("include", "sys-include"):
            if len(parts) > 2 and parts[2] == "c++":
                return "libstdc++"
            return "picolibc" if pico else "newlib"
        if parts[1] == "lib":
            if "ldscripts" in parts:
                return "binutils"
            if name.startswith(("libstdc++", "libsupc++")):
                return "libstdc++"
            if name.startswith(("libgcc", "libgcov")) or name in {
                    "crtbegin.o", "crtend.o", "crti.o", "crtn.o"}:
                return "libgcc"
            if pico or name in {"picolibc.specs", "picolibcpp.specs"}:
                return "picolibc"
            return "newlib"

    if pico:
        return "picolibc"
    if parts[:2] == ("lib", "gcc"):
        # Compiler headers and host plugins remain with the compiler; only
        # target runtime files and their public headers are split out.
        if "plugin" not in parts and (name.startswith(("libgcc", "libgcov"))
                or name in {"crtbegin.o", "crtend.o", "crti.o", "crtn.o",
                            "gcov.h", "unwind.h"}):
            return "libgcc"
        return "gcc"
    if parts[:2] == ("lib", "bfd-plugins") or (
            parts[0] == "lib" and name.startswith("xtensa_") and name.endswith(".so")):
        return "binutils"
    if parts[:2] == ("share", "man") and name.startswith(target + "-"):
        return binary_component(name.rsplit(".", 1)[0])
    if parts[:2] == ("share", "info") and name.split(".", 1)[0] in {
            "as", "bfd", "binutils", "ctf-spec", "gprof", "ld", "ldint", "sframe-spec"}:
        return "binutils"
    return "gcc"


def split_payload(g, payload, target):
    """Produce Pacman component payloads from one complete installation."""
    components = ("gcc", "binutils", "newlib", "picolibc", "libgcc", "libstdc++")
    roots = {name: g["WORK"] / "outputs" / (target + "-" + name)
             for name in components}
    meta = g["WORK"] / "outputs" / target
    for root in (*roots.values(), meta):
        root.mkdir(parents=True)

    notice = payload / "share/licenses" / target
    for name, root in roots.items():
        dest = root / "share/licenses" / (target + "-" + name)
        dest.mkdir(parents=True)
        shutil.copy2(notice / "sources.json", dest / "sources.json")
        projects = ("binutils", "wrappers") if name == "binutils" else (
            ("gcc", "wrappers") if name == "gcc" else ("gcc",))
        for project in projects:
            shutil.copytree(notice / project, dest / project, symlinks=True)
    shutil.copytree(notice, meta / "share/licenses" / target, symlinks=True)
    shutil.rmtree(notice)

    prefix = Path("libexec/esp") / target
    counts = dict.fromkeys(components, 0)
    for path in sorted(payload.rglob("*")):
        if path.is_dir() and not path.is_symlink():
            continue
        relative = path.relative_to(payload)
        if relative.parts[0] == "bin":
            component = component_for(relative, target)
        elif relative.is_relative_to(prefix):
            component = component_for(relative.relative_to(prefix), target)
        else:
            raise RuntimeError("Unclassified toolchain file: " + str(relative))
        dest = roots[component] / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Renaming preserves symlinks and file modes without copying archives.
        path.rename(dest)
        counts[component] += 1

    if not all(counts.values()):
        raise RuntimeError("Empty toolchain component: " + str(counts))
    print("Toolchain component file counts:", counts, flush=True)


def build(g):
    r, work, run = g["RECIPE"], g["WORK"], g["run"]
    target = r["embedded_target"]
    xtensa = target.startswith("xtensa")
    payload = work / "payload"
    prefix = payload / "libexec/esp" / target
    prefix.mkdir(parents=True)
    reference = g["fetch"](r["sources"][0])
    runtime_data(reference, prefix, target)
    # Autoconf subprojects also look up tools by the canonical host triplet.
    # Use the NDK LLVM tools for Android host objects, never the firmware tools.
    host_tools = work / "android-host-tools"
    host_tools.mkdir()
    llvm_bin = g["TOOL"] / "bin"
    for name, executable in {
        "gcc": g["CC"], "g++": g["CXX"], "cc": g["CC"], "c++": g["CXX"],
        "ar": llvm_bin / "llvm-ar", "ranlib": llvm_bin / "llvm-ranlib",
        "nm": llvm_bin / "llvm-nm", "objdump": llvm_bin / "llvm-objdump",
        "readelf": llvm_bin / "llvm-readelf", "strip": llvm_bin / "llvm-strip",
        "objcopy": llvm_bin / "llvm-objcopy", "ld": llvm_bin / "ld.lld",
        "as": g["CC"],
    }.items():
        for triple in (g["TRIPLE"], g["PROFILE"]["llvm_triple"]):
            path = host_tools / (triple + "-" + name)
            if name == "as":
                path.write_text('#!/bin/sh\nexec "' + str(executable) + '" -c -x assembler "$@"\n')
                path.chmod(0o755)
            else:
                path.symlink_to(executable)
    env = target_env(g)
    env.update(CC=str(g["CC"]), CXX=str(g["CXX"]),
               CC_FOR_BUILD="gcc", CXX_FOR_BUILD="g++",
               CFLAGS_FOR_BUILD="-O2", CXXFLAGS_FOR_BUILD="-O2",
               CPPFLAGS_FOR_BUILD="", LDFLAGS_FOR_BUILD="",
               NM=str(llvm_bin / "llvm-nm"), OBJDUMP=str(llvm_bin / "llvm-objdump"),
               READELF=str(llvm_bin / "llvm-readelf"),
               PATH=os.pathsep.join((str(host_tools), str(reference / "bin"), os.environ["PATH"])))
    # The NDK C++ driver selects libc++ by default. Host g++ must not inherit
    # Clang-only driver flags when compiling build-machine generators.
    env["LDFLAGS"] += " -Wl,--no-as-needed -lm"
    common = ["--build=x86_64-pc-linux-gnu", "--host=" + g["TRIPLE"],
              "--target=" + target, "--prefix=" + str(prefix),
              "--disable-nls", "--disable-werror", "--with-system-zlib",
              "--with-pkgversion=crosstool-NG esp-15.2.0_20251204"]
    binutils = checkout(g, "binutils")
    wrapped = [prefix / "bin" / (target + "-" + n) for n in ("as", "objdump")]
    wrapped += [prefix / target / "bin" / n for n in ("as", "objdump")]
    variants = ("xespv2p1", "xespv2p2") if not xtensa else ("default",)
    for variant in variants:
        directory = work / ("binutils-" + variant)
        directory.mkdir()
        args = ["--disable-gdb", "--disable-gdbserver", "--disable-sim",
                "--disable-gprofng", "--disable-gold", "--enable-plugins",
                "--disable-shared", "--enable-static", "--without-zstd"]
        if variant == "xespv2p1":
            args.append("--enable-xespv2p1")
        run(binutils / "configure", *common, *args, cwd=directory, env=env)
        run("make", "-j" + g["JOBS"], cwd=directory, env=env)
        run("make", "install", cwd=directory, env=env)
        if not xtensa:
            for path in wrapped:
                # Binutils may install a hard link or a symlink in the target bin directory.
                actual = path.resolve()
                out = path.with_name(path.name + "-" + variant)
                shutil.copy2(actual, out)
            for path in wrapped:
                path.unlink()
    gcc = checkout(g, "gcc")
    directory = work / "gcc-build"
    directory.mkdir()
    # Android executables require PIE. GCC otherwise explicitly adds
    # -no-pie to host tool links, even when using the NDK compiler.
    args = ["--enable-languages=c,c++", "--disable-bootstrap", "--disable-shared",
            "--enable-host-pie", "--disable-libcc1", "--disable-libssp", "--disable-libquadmath",
            "--disable-libgomp", "--enable-plugin", "--enable-multilib",
            "--enable-threads=posix", "--disable-__cxa_atexit", "--with-newlib",
            "--with-gnu-as", "--with-gnu-ld",
            "--with-gmp=" + str(g["DEPS"]), "--with-mpfr=" + str(g["DEPS"]),
            "--with-mpc=" + str(g["DEPS"]),
            "--with-sysroot=" + str(prefix / target),
            "--with-build-sysroot=" + str(reference / target),
            "--with-build-time-tools=" + str(reference / target / "bin")]
    if not xtensa:
        args += ["--with-arch=rv32gc", "--with-abi=ilp32"]
    run(gcc / "configure", *common, *args, cwd=directory, env=env)
    run("make", "-j" + g["JOBS"], "all-gcc",
        "CC_FOR_BUILD=gcc", "CXX_FOR_BUILD=g++", "CFLAGS_FOR_BUILD=-O2",
        "CXXFLAGS_FOR_BUILD=-O2", "CPPFLAGS_FOR_BUILD=", "LDFLAGS_FOR_BUILD=",
        cwd=directory, env=env)
    run("make", "install-gcc", cwd=directory, env=env)
    wrappers = checkout(g, "wrappers")
    if xtensa:
        dynconfig = checkout(g, "dynconfig")
        overlays = checkout(g, "overlays")
        run("make", "-j" + g["JOBS"], "CC=" + str(g["CC"]),
            "CONF_DIR=" + str(overlays), cwd=dynconfig, env=env)
        run("make", "install", "CC=" + str(g["CC"]), "CONF_DIR=" + str(overlays),
            "DESTDIR=" + str(prefix), cwd=dynconfig, env=env)
        binary = wrapper(g, wrappers / "gnu-xtensa-toolchian", "xtensa-toolchian-wrapper", "1.2.0")
        for path in list((prefix / "bin").glob(target + "-*")):
            if path.is_file():
                for chip in ("esp32", "esp32s2", "esp32s3"):
                    shutil.copy2(binary, path.with_name(path.name.replace("-esp-", "-" + chip + "-", 1)))
    else:
        binary = wrapper(g, wrappers / "gnu-riscv-binutils", "riscv-binutil-wrapper", "1.0.0")
        for path in wrapped:
            shutil.copy2(binary, path)
    # Make tools discoverable from the package prefix while preserving the vendor layout.
    bindir = payload / "bin"
    bindir.mkdir()
    for tool in sorted((prefix / "bin").iterdir()):
        if tool.is_file() and os.access(tool, os.X_OK):
            path = bindir / tool.name
            path.write_text('#!/system/bin/sh\nexec "$(dirname "$0")/../libexec/esp/'
                            + target + '/bin/' + tool.name + '" "$@"\n')
            path.chmod(0o755)
    host_machine = {"aarch64": 183, "armv7h": 40, "x86_64": 62}[g["PROFILE"]["arch"]]
    for p in sorted(prefix.rglob("*")):
        if p.is_symlink():
            destination = os.readlink(p)
            if destination.startswith(str(prefix) + "/"):
                p.unlink()
                p.symlink_to(os.path.relpath(destination, p.parent))
            continue
        if not p.is_file():
            continue
        if p.suffix == ".la":
            p.unlink()
            continue
        header = elf_header(p)
        if header and header[1] == host_machine:
            run(g["TOOL"] / "bin/llvm-strip", "--strip-unneeded", p)
            info = subprocess.check_output([str(g["TOOL"] / "bin/llvm-readelf"), "-d", str(p)], text=True)
            if "Dynamic section" in info:
                run("patchelf", "--set-rpath", "$ORIGIN:$ORIGIN/" +
                    os.path.relpath(payload / "lib", p.parent), p)
    notice = payload / "share/licenses" / r["name"]
    notice.mkdir(parents=True)
    for project, source in (("gcc", gcc), ("binutils", binutils), ("wrappers", wrappers)):
        dest = notice / project
        dest.mkdir()
        for p in source.iterdir():
            if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")):
                shutil.copy2(p, dest / p.name)
    shutil.copy2(g["RECIPE_DIR"] / "recipe.json", notice / "sources.json")
    split_payload(g, payload, target)

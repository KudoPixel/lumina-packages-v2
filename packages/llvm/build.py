"""Build native AArch64 LLVM, Clang and LLD from a single upstream release."""
import os
import shutil
src = fetch(RECIPE["sources"][0])
host = WORK / "host"
target = WORK / "target"
common = [
    "-DCMAKE_BUILD_TYPE=Release", "-DLLVM_ENABLE_PROJECTS=clang;lld",
    "-DLLVM_TARGETS_TO_BUILD=AArch64", "-DLLVM_INCLUDE_TESTS=OFF",
    "-DLLVM_INCLUDE_EXAMPLES=OFF", "-DLLVM_INCLUDE_BENCHMARKS=OFF",
    "-DLLVM_ENABLE_TERMINFO=OFF", "-DLLVM_ENABLE_LIBEDIT=OFF",
    "-DLLVM_ENABLE_LIBXML2=OFF", "-DLLVM_ENABLE_ZLIB=OFF", "-DLLVM_ENABLE_ZSTD=OFF",
    "-DLLVM_ENABLE_BINDINGS=OFF", "-DCLANG_INCLUDE_TESTS=OFF",
    "-DLLVM_BUILD_TOOLS=ON", "-DLLVM_INCLUDE_DOCS=OFF",
    "-DLLVM_PARALLEL_LINK_JOBS=1",
]
# TableGen must run on the Linux builder.
run("cmake", "-S", src / "llvm", "-B", host, "-G", "Ninja", *common)
run("cmake", "--build", host, "--parallel", JOBS, "--target", "llvm-tblgen", "clang-tblgen")
run("cmake", "-S", src / "llvm", "-B", target, "-G", "Ninja", *common,
    "-DCMAKE_TOOLCHAIN_FILE=" + str(TOOL.parents[3] / "build/cmake/android.toolchain.cmake"),
    "-DANDROID_ABI=" + PROFILE["abi"], "-DANDROID_PLATFORM=android-" + str(PROFILE["api"]),
    "-DANDROID_STL=c++_shared", "-DCMAKE_INSTALL_PREFIX=" + str(PREFIX),
    "-DCMAKE_INSTALL_LIBDIR=lib", "-DLLVM_HOST_TRIPLE=aarch64-unknown-linux-android",
    "-DLLVM_DEFAULT_TARGET_TRIPLE=aarch64-unknown-linux-android28",
    "-DLLVM_NATIVE_TOOL_DIR=" + str(host / "bin"),
    "-DLLVM_TABLEGEN=" + str(host / "bin/llvm-tblgen"),
    "-DCLANG_TABLEGEN=" + str(host / "bin/clang-tblgen"),
    "-DLLVM_BUILD_LLVM_DYLIB=ON", "-DLLVM_LINK_LLVM_DYLIB=ON",
    "-DLLVM_INSTALL_TOOLCHAIN_ONLY=ON", "-DLLVM_INSTALL_BINUTILS_SYMLINKS=ON",
    "-DLLVM_ENABLE_ZLIB=FORCE_ON", "-DLLVM_ENABLE_ZSTD=FORCE_ON",
    "-DZLIB_LIBRARY=" + str(DEPS / "lib/libz.so"),
    "-DZLIB_INCLUDE_DIR=" + str(DEPS / "include"),
    "-Dzstd_LIBRARY=" + str(DEPS / "lib/libzstd.so"),
    "-Dzstd_INCLUDE_DIR=" + str(DEPS / "include"),
    "-DCMAKE_FIND_ROOT_PATH=" + str(DEPS),
    "-DCLANG_DEFAULT_LINKER=lld", "-DCLANG_DEFAULT_CXX_STDLIB=libc++",
    "-DCLANG_DEFAULT_RTLIB=compiler-rt", "-DCLANG_DEFAULT_UNWINDLIB=libunwind",
    env=ENV)
run("cmake", "--build", target, "--parallel", JOBS, env=ENV)
run("cmake", "--install", target, env=ENV)
roots = {name: WORK / "outputs" / name for name in ("llvm", "clang", "lld")}
for dest in roots.values():
    dest.mkdir(parents=True)
def owner(path):
    parts = path.parts
    name = path.name
    if parts[0] == "bin":
        if name.startswith(("clang", "scan-", "diagtool")) or name in ("cc", "c++", "cpp"):
            return "clang"
        if name in ("ld", "ld.lld", "ld64.lld", "lld", "lld-link", "wasm-ld"):
            return "lld"
    if parts[0] == "lib":
        if name.startswith(("libclang", "libClang")) or (len(parts) > 1 and parts[1] == "clang"):
            return "clang"
        if name.startswith("liblld"):
            return "lld"
    if parts[0] == "include" and len(parts) > 1 and parts[1] in ("clang", "clang-c"):
        return "clang"
    return "llvm"
for item in PREFIX.rglob("*"):
    if not item.is_symlink() and not item.is_file():
        continue
    relative = item.relative_to(PREFIX)
    # Static development archives are not required for the native toolchain.
    if item.suffix in (".a", ".la") or relative.parts[:2] == ("lib", "cmake"):
        continue
    name = owner(relative)
    dest = roots[name] / relative
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(item, dest, follow_symlinks=False)
    if not dest.is_symlink():
        with dest.open("rb") as f:
            elf = f.read(4) == b"\x7fELF"
        if elf:
            run(TOOL / "bin/llvm-strip", "--strip-unneeded", dest)
            if dest.parent.name in ("bin", "lib"):
                run("patchelf", "--set-rpath", "$ORIGIN/../lib" if dest.parent.name == "bin" else "$ORIGIN", dest)
# Clang supports configuration files with executable-relative paths.
bin_dir = roots["clang"] / "bin"
for name in ("clang", "clang++", "aarch64-unknown-linux-android28-clang",
             "aarch64-unknown-linux-android28-clang++"):
    (bin_dir / (name + ".cfg")).write_text("--target=aarch64-linux-android28\n--sysroot=<CFGDIR>/../sysroot\n-fuse-ld=lld\n")
for name, target in (("cc", "clang"), ("c++", "clang++")):
    p = bin_dir / name
    if not p.exists():
        p.symlink_to(target)
ld = roots["lld"] / "bin/ld"
if not ld.exists():
    ld.symlink_to("ld.lld")
for name, dest in roots.items():
    license_dir = dest / "share/licenses" / name
    license_dir.mkdir(parents=True)
    shutil.copy2(src / name / "LICENSE.TXT", license_dir / "LICENSE.TXT")

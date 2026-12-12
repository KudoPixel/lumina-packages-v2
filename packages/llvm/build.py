"""Build native Android LLVM, Clang, LLD and clangd from a single upstream release."""
import os
import shutil
src = fetch(RECIPE["sources"][0])
if PROFILE["arch"] == "x86_64" and PROFILE["api"] < 29:
    rtdyld = src / "llvm/tools/llvm-rtdyld/llvm-rtdyld.cpp"
    text = rtdyld.read_text()
    old = "#if defined(__x86_64__) && defined(__ELF__) && defined(__linux__)"
    new = old + " && (!defined(__ANDROID__) || __ANDROID_API__ >= 29)"
    if text.count(old) != 3:
        raise RuntimeError("Unexpected RuntimeDyld TLS implementation")
    rtdyld.write_text(text.replace(old, new))
host = WORK / "host"
target = WORK / "target"
common = [
    "-DCMAKE_BUILD_TYPE=Release", "-DLLVM_ENABLE_PROJECTS=clang;lld",
    "-DLLVM_TARGETS_TO_BUILD=" + PROFILE["llvm_backend"], "-DLLVM_INCLUDE_TESTS=OFF",
    "-DLLVM_INCLUDE_EXAMPLES=OFF", "-DLLVM_INCLUDE_BENCHMARKS=OFF",
    "-DLLVM_ENABLE_TERMINFO=OFF", "-DLLVM_ENABLE_LIBEDIT=OFF",
    "-DLLVM_ENABLE_LIBXML2=OFF", "-DLLVM_ENABLE_ZLIB=OFF", "-DLLVM_ENABLE_ZSTD=OFF",
    "-DLLVM_ENABLE_BINDINGS=OFF", "-DCLANG_INCLUDE_TESTS=OFF",
    "-DLLVM_BUILD_TOOLS=ON", "-DLLVM_INCLUDE_DOCS=OFF",
    "-DLLVM_PARALLEL_LINK_JOBS=1",
]
# Build only the matching native generators and llvm-config, never a full
# host toolchain. Keep them outside WORK so the CI cache can reuse them.
native = ROOT / ".cache" / "llvm-host-tools"
tools = ("llvm-min-tblgen", "llvm-tblgen", "clang-tblgen", "llvm-config")
if not all((native / name).is_file() and os.access(native / name, os.X_OK) for name in tools):
    host_env = os.environ.copy()
    for key in ("CC", "CXX", "AR", "RANLIB", "STRIP", "CFLAGS", "CXXFLAGS",
                "CPPFLAGS", "LDFLAGS", "PKG_CONFIG_LIBDIR", "PKG_CONFIG_PATH",
                "CMAKE_TOOLCHAIN_FILE"):
        host_env.pop(key, None)
    host_env.update(CC="/usr/bin/gcc", CXX="/usr/bin/g++")
    launchers = ["-DCMAKE_C_COMPILER_LAUNCHER=ccache", "-DCMAKE_CXX_COMPILER_LAUNCHER=ccache"] if shutil.which("ccache") else []
    run("cmake", "-S", src / "llvm", "-B", host, "-G", "Ninja", *common,
        "-DLLVM_ENABLE_PROJECTS=clang", *launchers, env=host_env)
    run("cmake", "--build", host, "--parallel", JOBS, "--target", *tools, env=host_env)
    native.mkdir(parents=True, exist_ok=True)
    for name in tools:
        shutil.copy2(host / "bin" / name, native / name)
for name in tools:
    run(native / name, "--version")

target_env = ENV.copy()
for key in ("CC", "CXX", "AR", "RANLIB", "STRIP"):
    target_env.pop(key, None)
run("cmake", "-S", src / "llvm", "-B", target, "-G", "Ninja", *common,
    "-DLLVM_ENABLE_PROJECTS=clang;lld;clang-tools-extra",
    "-DCLANGD_ENABLE_REMOTE=OFF", "-DCLANGD_BUILD_DEXP=OFF", "-DCLANGD_MALLOC_TRIM=OFF",
    "-DCMAKE_TOOLCHAIN_FILE=" + str(TOOL.parents[3] / "build/cmake/android.toolchain.cmake"),
    "-DANDROID_ABI=" + PROFILE["abi"], "-DANDROID_PLATFORM=android-" + str(PROFILE["api"]),
    "-DANDROID_STL=c++_shared", "-DCMAKE_INSTALL_PREFIX=" + str(PREFIX),
    "-DCMAKE_INSTALL_LIBDIR=lib", "-DLLVM_HOST_TRIPLE=" + PROFILE["llvm_triple"],
    "-DLLVM_DEFAULT_TARGET_TRIPLE=" + PROFILE["llvm_triple"] + str(PROFILE["api"]),
    "-DLLVM_NATIVE_TOOL_DIR=" + str(native),
    "-DLLVM_HEADERS_TABLEGEN=" + str(native / "llvm-min-tblgen"),
    "-DLLVM_TABLEGEN=" + str(native / "llvm-tblgen"),
    "-DCLANG_TABLEGEN=" + str(native / "clang-tblgen"),
    "-DLLVM_CONFIG_PATH=" + str(native / "llvm-config"),
    "-DCROSS_TOOLCHAIN_FLAGS_NATIVE=-DCMAKE_C_COMPILER=/usr/bin/gcc;-DCMAKE_CXX_COMPILER=/usr/bin/g++",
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
    env=target_env)
run("cmake", "--build", target, "--parallel", JOBS, env=target_env)
run("cmake", "--install", target, env=target_env)
roots = {name: WORK / "outputs" / name for name in ("llvm", "clang", "lld", "clangd")}
for dest in roots.values():
    dest.mkdir(parents=True)
def owner(path):
    parts = path.parts
    name = path.name
    if parts[0] == "bin":
        if name == "clangd" or name.startswith("clangd-"):
            return "clangd"
        if name.startswith(("clang", "scan-", "diagtool")) or name in (
            "cc", "c++", "cpp", "analyze-build", "intercept-build",
            "git-clang-format", "run-clang-tidy", "find-all-symbols",
            "modularize", "pp-trace", "offload-arch", "hmaptool",
        ):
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
    if parts[0] == "share" and len(parts) > 1:
        if parts[1] == "clangd":
            return "clangd"
        if parts[1] in ("clang", "clang-doc", "scan-build", "scan-view"):
            return "clang"
    return "llvm"
for item in PREFIX.rglob("*"):
    if not item.is_symlink() and not item.is_file():
        continue
    relative = item.relative_to(PREFIX)
    # Static development archives are not required for the native toolchain.
    if item.suffix in (".a", ".la") or relative.parts[:2] == ("lib", "cmake"):
        continue
    link_target = item.resolve(strict=True).relative_to(PREFIX.resolve()) if item.is_symlink() else None
    name = owner(link_target if link_target is not None else relative)
    dest = roots[name] / relative
    dest.parent.mkdir(parents=True, exist_ok=True)
    if link_target is not None:
        dest.symlink_to(os.path.relpath(roots[name] / link_target, dest.parent))
    else:
        shutil.copy2(item, dest)
    if not dest.is_symlink():
        with dest.open("rb") as f:
            elf = f.read(4) == b"\x7fELF"
        if elf:
            run(TOOL / "bin/llvm-strip", "--strip-unneeded", dest)
            if dest.parent.name in ("bin", "lib"):
                run("patchelf", "--set-rpath", "$ORIGIN/../lib" if dest.parent.name == "bin" else "$ORIGIN", dest)
if not (roots["clangd"] / "bin/clangd").is_file():
    raise RuntimeError("Missing clangd executable")
# Clang supports configuration files with executable-relative paths.
bin_dir = roots["clang"] / "bin"
default_triple = PROFILE["llvm_triple"] + str(PROFILE["api"])
compiler_triple = PROFILE["compiler_triple"] + str(PROFILE["api"])
for name in ("clang", "clang++", default_triple + "-clang", default_triple + "-clang++"):
    (bin_dir / (name + ".cfg")).write_text("--target=" + compiler_triple + "\n--sysroot=<CFGDIR>/../sysroot\n-fuse-ld=lld\n")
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
    project = "clang-tools-extra" if name == "clangd" else name
    shutil.copy2(src / project / "LICENSE.TXT", license_dir / "LICENSE.TXT")

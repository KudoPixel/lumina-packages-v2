"""Package official target files from the pinned Android NDK."""
import shutil
root = WORK / "outputs"
sysroot = root / "android-sysroot" / "sysroot"
target = TOOL / "sysroot"
shutil.copytree(target / "usr/include", sysroot / "usr/include", symlinks=False)
triple = PROFILE["triple"]
lib = sysroot / "usr/lib" / triple
lib.mkdir(parents=True)
source = target / "usr/lib" / triple
shutil.copytree(source / str(PROFILE["api"]), lib / str(PROFILE["api"]), symlinks=False)
for item in source.iterdir():
    if item.is_file() or item.is_symlink():
        shutil.copy2(item, lib / item.name, follow_symlinks=True)
runtime = root / "libc++" / "lib"
runtime.mkdir(parents=True)
shutil.copy2(source / "libc++_shared.so", runtime / "libc++_shared.so")
# Keep the NDK's target linker stubs in its sysroot, not the executable library path.
# The compiler's resource directory is LLVM major 21; only stable builtins
# and static unwind/atomic archives are copied from the pinned NDK.
resource = root / "compiler-rt" / "lib/clang/21/lib/linux"
resource.mkdir(parents=True)
ndk_resource = next((TOOL / "lib/clang").iterdir()) / "lib/linux"
for item in ndk_resource.glob("libclang_rt.builtins-" + PROFILE["ndk_arch"] + "-android.a"):
    shutil.copy2(item, resource / item.name)
if not list(resource.glob("libclang_rt.builtins-*.a")):
    raise RuntimeError("NDK builtins not found")
for name in ("libunwind.a", "libatomic.a"):
    candidates = [ndk_resource / PROFILE["ndk_arch"] / name, source / name]
    for candidate in candidates:
        if candidate.is_file():
            shutil.copy2(candidate, lib / name)
            break
for name in ("android-sysroot", "libc++", "compiler-rt"):
    notice = root / name / "share/licenses" / name
    notice.mkdir(parents=True)
    for file in ("NOTICE", "NOTICE.toolchain"):
        src = TOOL.parents[3] / file
        if src.is_file():
            shutil.copy2(src, notice / file)

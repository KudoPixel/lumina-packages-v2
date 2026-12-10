import shutil
src = fetch(RECIPE["sources"][0])
# The upstream shared-library Makefile is Linux-compatible with NDK clang.
run("make", "-f", "Makefile-libbz2_so", "-j" + JOBS,
    "CC=" + ENV["CC"], "CFLAGS=" + ENV["CFLAGS"] + " -D_FILE_OFFSET_BITS=64",
    cwd=src, env=ENV)
payload = WORK / "payload"
for folder in ("bin", "lib", "include", "lib/pkgconfig", "share/licenses/bzip2"):
    (payload / folder).mkdir(parents=True, exist_ok=True)
shutil.copy2(src / "libbz2.so.1.0.8", payload / "lib/libbz2.so.1.0.8")
for alias in ("libbz2.so", "libbz2.so.1.0"):
    (payload / "lib" / alias).symlink_to("libbz2.so.1.0.8")
shutil.copy2(src / "bzip2-shared", payload / "bin/bzip2")
for alias in ("bunzip2", "bzcat"):
    (payload / "bin" / alias).symlink_to("bzip2")
shutil.copy2(src / "bzlib.h", payload / "include/bzlib.h")
shutil.copy2(src / "LICENSE", payload / "share/licenses/bzip2/LICENSE")
for p in (payload / "lib/libbz2.so.1.0.8", payload / "bin/bzip2"):
    run(TOOL / "bin/llvm-strip", "--strip-unneeded", p)
    run("patchelf", "--set-rpath", "$ORIGIN" if p.parent.name == "lib" else "$ORIGIN/../lib", p)
(payload / "lib/pkgconfig/bzip2.pc").write_text(
    "prefix=\u0024{pcfiledir}/../..\nlibdir=\u0024{prefix}/lib\nincludedir=\u0024{prefix}/include\n"
    "Name: bzip2\nDescription: Bzip2 compression\nVersion: 1.0.8\n"
    "Libs: -L\u0024{libdir} -lbz2\nCflags: -I\u0024{includedir}\n")

"""Build the full OpenJDK image with an Android-target HotSpot VM."""
import os
import shutil
from native import apply_patches, port_files, target_env, host_env

src = fetch(RECIPE["sources"][0])
boot = fetch(RECIPE["sources"][1])
ports = port_files(globals())
arm_patches = {"0012", "0013", "0017", "0018", "0021", "0027", "0030"}
if PROFILE["arch"] != "armv7h":
    ports = {name: path for name, path in ports.items() if name.split("-", 1)[0] not in arm_patches}
apply_patches(globals(), src, ports)

# Keep temporary files in the caller's environment instead of a distribution prefix.
linux = src / "src/hotspot/os/linux/os_linux.cpp"
old = 'const char* os::get_temp_directory() { return "/tmp"; }'
new = '''const char* os::get_temp_directory() {
#ifdef __ANDROID__
  const char* tmp = ::getenv("TMPDIR");
  return tmp && *tmp ? tmp : "/data/local/tmp";
#else
  return "/tmp";
#endif
}'''
content = linux.read_text()
if content.count(old) != 1:
    raise RuntimeError("HotSpot temporary-directory implementation changed")
linux.write_text(content.replace(old, new))
attach = src / "src/jdk.attach/linux/classes/sun/tools/attach/VirtualMachineImpl.java"
old = 'private static final Path TMPDIR = Path.of("/tmp");'
content = attach.read_text()
if content.count(old) != 1:
    raise RuntimeError("Attach temporary-directory implementation changed")
attach.write_text(content.replace(old, 'private static final Path TMPDIR = Path.of(System.getenv().getOrDefault("TMPDIR", "/data/local/tmp"));'))

# Bionic supplies pthread and realtime functions directly in libc. Empty
# link-time archives satisfy the Linux build system's legacy library switches.
compat = WORK / "link-compat"
compat.mkdir()
for name in ("pthread", "rt", "thread_db"):
    run(TOOL / "bin/llvm-ar", "rcs", compat / ("lib" + name + ".a"))

env = target_env(globals())
for key in ("JAVA_HOME", "CC", "CXX", "CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS", "AR", "RANLIB", "STRIP"):
    env.pop(key, None)
env["PATH"] = str(TOOL / "bin") + os.pathsep + env["PATH"]
target_cflags = "-I" + str(DEPS / "include") + " -DLE_STANDALONE"
target_ldflags = "-L" + str(DEPS / "lib") + " -L" + str(compat) + " -Wl,--as-needed -Wl,--undefined-version -landroid-shmem -landroid-spawn"
arm_options = ["--with-abi-profile=arm-vfp-sflt",
               "--with-jvm-features=-g1gc,-link-time-opt"] if PROFILE["arch"] == "armv7h" else []
run("bash", "configure", *arm_options,
    "--with-boot-jdk=" + str(boot),
    "--openjdk-target=" + TRIPLE,
    "--with-sysroot=" + str(TOOL / "sysroot"),
    "--with-toolchain-path=" + str(TOOL / "bin"),
    "--with-toolchain-type=clang",
    "--with-debug-level=release",
    "--with-jvm-variants=server",
    "--with-version-pre=", "--with-version-opt=",
    "--with-vendor-name=Lumina",
    "--disable-headless-only",
    "--disable-warnings-as-errors", "--disable-precompiled-headers",
    "--with-native-debug-symbols=none",
    "--with-stdc++lib=dynamic",
    "--with-extra-cflags=" + target_cflags,
    "--with-extra-cxxflags=" + target_cflags,
    "--with-extra-ldflags=" + target_ldflags,
    "--with-cups-include=" + str(DEPS / "include"),
    "--with-fontconfig-include=" + str(DEPS / "include"),
    "--with-freetype-include=" + str(DEPS / "include/freetype2"),
    "--with-freetype-lib=" + str(DEPS / "lib"),
    "--with-alsa-include=" + str(DEPS / "include"),
    "--with-alsa-lib=" + str(DEPS / "lib"),
    "--with-x=" + str(DEPS),
    "--x-includes=" + str(DEPS / "include"),
    "--x-libraries=" + str(DEPS / "lib"),
    "--with-zlib=system", "--with-libjpeg=bundled", "--with-libpng=bundled",
    "--with-giflib=bundled", "--with-lcms=bundled",
    "--with-jobs=" + JOBS,
    "--enable-ccache" if shutil.which("ccache") else "--disable-ccache",
    "CC=" + str(CC), "CXX=" + str(CXX),
    "AR=" + str(TOOL / "bin/llvm-ar"),
    "NM=" + str(TOOL / "bin/llvm-nm"),
    "OBJCOPY=" + str(TOOL / "bin/llvm-objcopy"),
    "OBJDUMP=" + str(TOOL / "bin/llvm-objdump"),
    "STRIP=" + str(TOOL / "bin/llvm-strip"),
    "CXXFILT=" + str(TOOL / "bin/llvm-cxxfilt"),
    "BUILD_CC=/usr/bin/clang", "BUILD_CXX=/usr/bin/clang++",
    "BUILD_AR=/usr/bin/ar", "BUILD_NM=/usr/bin/nm",
    "BUILD_OBJCOPY=/usr/bin/objcopy", "BUILD_STRIP=/usr/bin/strip",
    cwd=src, env=env)
run("make", "JOBS=" + JOBS, "images", cwd=src, env=env)
images = list((src / "build").glob("*/images/jdk"))
if len(images) != 1:
    raise RuntimeError("Expected one JDK image")
payload = WORK / "payload"
home = payload / "lib/jvm/java-25-openjdk"
home.parent.mkdir(parents=True)
shutil.copytree(images[0], home, symlinks=True)
for relative in ("bin/java","bin/javac","bin/jar","bin/jlink","bin/jmod","bin/jshell",
                 "bin/javadoc","bin/keytool","lib/modules","lib/server/libjvm.so",
                 "lib/libawt_xawt.so","lib/libawt.so","lib/libfontmanager.so",
                 "lib/libjsound.so","jmods/java.desktop.jmod","include/jni.h","release"):
    if not (home / relative).is_file():
        raise RuntimeError("Incomplete JDK image: " + relative)
bin_dir = payload / "bin"
bin_dir.mkdir()
for p in (home / "bin").iterdir():
    if p.is_file() and os.access(p, os.X_OK):
        (bin_dir / p.name).symlink_to(os.path.relpath(p, bin_dir))
for p in home.rglob("*"):
    if p.is_symlink():
        target = os.readlink(p)
        if target.startswith(str(images[0]) + "/"):
            p.unlink()
            p.symlink_to(os.path.relpath(home / target.removeprefix(str(images[0]) + "/"), p.parent))
        continue
    if not p.is_file():
        continue
    with p.open("rb") as stream:
        elf = stream.read(4) == b"\x7fELF"
    if elf:
        paths = [p.parent, home / "lib", home / "lib/server", payload / "lib"]
        rpath = ":".join(dict.fromkeys("$ORIGIN/" + os.path.relpath(d, p.parent) for d in paths))
        run("patchelf", "--set-rpath", rpath, p)
notice = payload / "share/licenses/openjdk-25"
notice.mkdir(parents=True)
shutil.copy2(src / "LICENSE", notice / "LICENSE")
shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

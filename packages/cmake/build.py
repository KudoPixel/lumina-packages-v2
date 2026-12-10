"""Build CMake using the existing Lumina shared libraries."""
import shutil
src = fetch(RECIPE["sources"][0])
# CMake's bundled libuv lists Linux sources only for the "Linux" platform.
# Android also uses that backend and Bionic exposes CPU affinity via _GNU_SOURCE.
# Unlike glibc, Android provides realtime APIs in libc, not librt.
uv_cmake = src / "Utilities/cmlibuv/CMakeLists.txt"
uv_text = uv_cmake.read_text()
old = 'if(CMAKE_SYSTEM_NAME STREQUAL "Linux")\n  list(APPEND uv_libraries dl rt)'
new = ('if(CMAKE_SYSTEM_NAME STREQUAL "Linux" OR ANDROID)\n'
       '  list(APPEND uv_libraries dl)\n'
       '  if(NOT ANDROID)\n'
       '    list(APPEND uv_libraries rt)\n'
       '  endif()')
if uv_text.count(old) != 1:
    raise RuntimeError("bundled libuv platform block changed")
uv_cmake.write_text(uv_text.replace(old, new))
# Bionic has sched_setaffinity, not pthread_setaffinity_np. In the
# forked child, PID 0 selects the calling thread; preserve libuv's
# negative errno convention and its existing error reporting.
uv_process = src / "Utilities/cmlibuv/src/unix/process.c"
process_text = uv_process.read_text()
old = "    r = -pthread_setaffinity_np(pthread_self(), sizeof(cpuset), &cpuset);"
new = ("#if defined(__ANDROID__)\n"
       "    r = sched_setaffinity(0, sizeof(cpuset), &cpuset) == 0 ? 0 : -errno;\n"
       "#else\n" + old + "\n#endif")
if process_text.count(old) != 1:
    raise RuntimeError("bundled libuv process affinity block changed")
uv_process.write_text(process_text.replace(old, new))
# CPack builds the AppImage generator only for CMAKE_SYSTEM_NAME=Linux.
# Android defines __linux__ too, but is not an AppImage host. Match the
# factory's registration and include guards to the actual target platform.
factory = src / "Source/CPack/cmCPackGeneratorFactory.cxx"
factory_text = factory.read_text()
for old in ('#ifdef __linux__\n#  include "cmCPackAppImageGenerator.h"',
            '#ifdef __linux__\n  if (cmCPackAppImageGenerator::CanGenerate()) {'):
    if factory_text.count(old) != 1:
        raise RuntimeError("CPack AppImage guard changed")
    factory_text = factory_text.replace(old, old.replace(
        "#ifdef __linux__", "#if defined(__linux__) && !defined(__ANDROID__)"))
factory.write_text(factory_text)
env = ENV.copy()
for key in ("CC", "CXX", "AR", "RANLIB", "STRIP"):
    env.pop(key, None)
build_dir = WORK / "build"
run("cmake", "-S", src, "-B", build_dir, "-G", "Ninja",
    "-DCMAKE_TOOLCHAIN_FILE=" + str(TOOL.parents[3] / "build/cmake/android.toolchain.cmake"),
    "-DANDROID_ABI=" + PROFILE["abi"], "-DANDROID_PLATFORM=android-" + str(PROFILE["api"]),
    "-DANDROID_STL=c++_shared", "-DCMAKE_BUILD_TYPE=Release",
    "-DCMAKE_INSTALL_PREFIX=" + str(PREFIX), "-DCMAKE_INSTALL_LIBDIR=lib",
    "-DCMAKE_PREFIX_PATH=" + str(DEPS), "-DCMAKE_FIND_ROOT_PATH=" + str(DEPS),
    "-DCMAKE_FIND_ROOT_PATH_MODE_PROGRAM=NEVER",
    "-DCMAKE_FIND_ROOT_PATH_MODE_LIBRARY=ONLY", "-DCMAKE_FIND_ROOT_PATH_MODE_INCLUDE=ONLY",
    "-DCMAKE_FIND_ROOT_PATH_MODE_PACKAGE=ONLY",
    "-DBUILD_TESTING=OFF", "-DBUILD_CursesDialog=OFF", "-DBUILD_SHARED_LIBS=OFF",
    "-DCMAKE_USE_SYSTEM_LIBARCHIVE=ON", "-DCMAKE_USE_SYSTEM_CURL=ON",
    "-DCMAKE_USE_SYSTEM_EXPAT=ON", "-DCMAKE_USE_SYSTEM_ZLIB=ON",
    "-DCMAKE_USE_SYSTEM_ZSTD=ON", "-DCMAKE_USE_SYSTEM_LIBLZMA=OFF",
    "-DCMAKE_USE_SYSTEM_BZIP2=OFF", "-DCMAKE_USE_OPENSSL=OFF",
    "-DCURL_LIBRARY=" + str(DEPS / "lib/libcurl.so"),
    "-DCURL_INCLUDE_DIR=" + str(DEPS / "include"),
    "-DLibArchive_LIBRARY=" + str(DEPS / "lib/libarchive.so"),
    "-DLibArchive_INCLUDE_DIR=" + str(DEPS / "include"),
    env=env)
run("cmake", "--build", build_dir, "--parallel", JOBS, env=env)
run("cmake", "--install", build_dir, env=env)
payload = WORK / "payload"
shutil.copytree(PREFIX, payload, symlinks=True)
for exe in (payload / "bin").iterdir():
    if exe.is_file() and not exe.is_symlink() and exe.read_bytes()[:4] == b"\x7fELF":
        run(TOOL / "bin/llvm-strip", "--strip-unneeded", exe)
        run("patchelf", "--set-rpath", "$ORIGIN/../lib", exe)
notice = payload / "share/licenses/cmake"
notice.mkdir(parents=True, exist_ok=True)
shutil.copy2(src / "LICENSE.rst", notice / "LICENSE.rst")
if (src / "CONTRIBUTORS.rst").is_file():
    shutil.copy2(src / "CONTRIBUTORS.rst", notice / "CONTRIBUTORS.rst")

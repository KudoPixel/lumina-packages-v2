"""Build CMake using the existing Lumina shared libraries."""
import shutil
src = fetch(RECIPE["sources"][0])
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
shutil.copy2(src / "Copyright.txt", notice / "Copyright.txt")

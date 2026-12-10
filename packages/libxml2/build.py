from native import finish, target_env
src = fetch(RECIPE["sources"][0])
env = target_env(globals())
env["CFLAGS"] += " " + env["CPPFLAGS"]
env["LDFLAGS"] += " -landroid-glob"
run("cmake", "-S", src, "-B", WORK / "target", "-G", "Ninja",
    "-DCMAKE_TOOLCHAIN_FILE=" + str(TOOL.parents[3] / "build/cmake/android.toolchain.cmake"),
    "-DANDROID_ABI=" + PROFILE["abi"], "-DANDROID_PLATFORM=android-" + str(PROFILE["api"]),
    "-DCMAKE_INSTALL_PREFIX=" + str(PREFIX), "-DCMAKE_INSTALL_LIBDIR=lib",
    "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=ON",
    "-DCMAKE_FIND_ROOT_PATH=" + str(DEPS), "-DCMAKE_PREFIX_PATH=" + str(DEPS),
    "-DLIBXML2_WITH_PYTHON=OFF", "-DLIBXML2_WITH_TESTS=OFF", "-DLIBXML2_WITH_READLINE=OFF",
    "-DIconv_IS_BUILT_IN=FALSE",
    "-DIconv_INCLUDE_DIR=" + str(DEPS / "include"),
    "-DIconv_LIBRARY=" + str(DEPS / "lib/libiconv.so"),
    "-DLIBXML2_WITH_ICONV=ON", "-DLIBXML2_WITH_ZLIB=ON", env=env)
run("cmake", "--build", WORK / "target", "--parallel", JOBS, env=env)
run("cmake", "--install", WORK / "target", env=env)
finish(globals(), src)

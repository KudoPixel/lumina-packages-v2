from native import finish, target_env
src = fetch(RECIPE["sources"][0])
env = target_env(globals())
run("cmake", "-S", src, "-B", WORK / "target", "-G", "Ninja",
    "-DCMAKE_TOOLCHAIN_FILE=" + str(TOOL.parents[3] / "build/cmake/android.toolchain.cmake"),
    "-DANDROID_ABI=" + PROFILE["abi"], "-DANDROID_PLATFORM=android-" + str(PROFILE["api"]),
    "-DCMAKE_INSTALL_PREFIX=" + str(PREFIX), "-DCMAKE_INSTALL_LIBDIR=lib",
    "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=ON",
    "-DCMAKE_FIND_ROOT_PATH=" + str(DEPS), "-DCMAKE_PREFIX_PATH=" + str(DEPS),
    "-DENABLE_OPENSSL=ON", "-DENABLE_GNUTLS=OFF", "-DENABLE_MBEDTLS=OFF",
    "-DBUILD_TOOLS=OFF", "-DBUILD_REGRESS=OFF", "-DBUILD_EXAMPLES=OFF", "-DBUILD_DOC=OFF", env=env)
run("cmake", "--build", WORK / "target", "--parallel", JOBS, env=env)
run("cmake", "--install", WORK / "target", env=env)
finish(globals(), src)

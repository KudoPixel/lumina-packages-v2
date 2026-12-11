import shutil
src = fetch(RECIPE["sources"][0])
from native import host_env
host = WORK / "host"
run("cmake", "-S", src, "-B", host, "-G", "Unix Makefiles",
    "-DCMAKE_BUILD_TYPE=Release", "-DWITH_SSL=system", "-DCONC_WITH_SSL=OPENSSL",
    "-DWITH_UNIT_TESTS=OFF", env=host_env())
run("cmake", "--build", host, "--parallel", JOBS, "--target", "import_executables", env=host_env())
from native import port_files, finish, target_env, host_env
ports = port_files(globals())
for name, path in sorted(ports.items()):
    patch = WORK / name
    data = path.read_text().replace("@TERMUX_PREFIX@/bin/sh", "/system/bin/sh").replace("@TERMUX_PREFIX@/tmp", "/data/local/tmp").replace("@TERMUX_PREFIX@", "/system")
    patch.write_text(data)
    run("patch", "-p1", "--batch", "--forward", "-i", patch, cwd=src)

run("patch", "-p1", "--batch", "--forward", "-i",
    RECIPE_DIR / "readline-standard-strchr.patch", cwd=src)
run("patch", "-p1", "--batch", "--forward", "-i",
    RECIPE_DIR / "android-ushort.patch", cwd=src)
run("patch", "-p1", "--batch", "--forward", "-i",
    RECIPE_DIR / "get-password-ctype.patch", cwd=src)
for name in ("curses-header-detection.patch", "client-curses-includes.patch",
             "cxx17-register.patch"):
    run("patch", "-p1", "--batch", "--forward", "-i", RECIPE_DIR / name, cwd=src)

env = target_env(globals())
env["PATH"] = str(host / "strings") + ":" + env["PATH"]
env["CFLAGS"] += " " + env["CPPFLAGS"]
env["CXXFLAGS"] += " " + env["CPPFLAGS"]
env["LDFLAGS"] += " -Wl,-rpath-link," + str(DEPS / "lib")
target = WORK / "target"
run("cmake", "-S", src, "-B", target, "-G", "Unix Makefiles",
    "-DCMAKE_TOOLCHAIN_FILE=" + str(TOOL.parents[3] / "build/cmake/android.toolchain.cmake"),
    "-DANDROID_ABI=" + PROFILE["abi"], "-DANDROID_PLATFORM=android-" + str(PROFILE["api"]),
    "-DANDROID_STL=c++_shared", "-DCMAKE_BUILD_TYPE=Release",
    "-DCMAKE_C_FLAGS=" + env["CFLAGS"], "-DCMAKE_CXX_FLAGS=" + env["CXXFLAGS"],
    "-DCMAKE_EXE_LINKER_FLAGS=" + env["LDFLAGS"],
    "-DCMAKE_SHARED_LINKER_FLAGS=" + env["LDFLAGS"],
    "-DCMAKE_MODULE_LINKER_FLAGS=" + env["LDFLAGS"],
    "-DCMAKE_INSTALL_PREFIX=" + str(PREFIX), "-DCMAKE_PREFIX_PATH=" + str(DEPS),
    "-DCMAKE_FIND_ROOT_PATH=" + str(DEPS), "-DIMPORT_EXECUTABLES=" + str(host / "import_executables.cmake"),
    "-DINSTALL_LAYOUT=STANDALONE", "-DINSTALL_SBINDIR=bin", "-DWITH_SSL=system",
    "-DWITH_ZLIB=system", "-DWITH_PCRE=system", "-DWITH_LZ4=bundled",
    "-DWITH_READLINE=OFF", "-DCURSES_NEED_WIDE=ON",
    "-DCURSES_NCURSES_LIBRARY=" + str(DEPS / "lib/libncursesw.so"),
    "-DCURSES_INCLUDE_PATH=" + str(DEPS / "include"),
    "-DWITH_WSREP=OFF", "-DWITH_JEMALLOC=OFF",
    "-DWITH_MARIABACKUP=OFF", "-DWITH_UNIT_TESTS=OFF", "-DWITHOUT_DYNAMIC_PLUGINS=ON",
    "-DPLUGIN_AUTH_GSSAPI_CLIENT=OFF", "-DPLUGIN_AUTH_GSSAPI=NO", "-DPLUGIN_AUTH_PAM=NO",
    "-DPLUGIN_ROCKSDB=NO", "-DPLUGIN_CONNECT=NO", "-DPLUGIN_TOKUDB=NO",
    "-DSTACK_DIRECTION=-1", "-DHAVE_UCONTEXT_H=FALSE",
    "-DSTAT_EMPTY_STRING_BUG_EXITCODE=0", "-DLSTAT_FOLLOWS_SLASHED_SYMLINK_EXITCODE=0",
    "-DMASK_LONGDOUBLE_EXITCODE=1", env=env)
run("cmake", "--build", target, "--parallel", JOBS, env=env)
run("cmake", "--install", target, env=env)
for relative in ("mysql-test", "sql-bench"):
    shutil.rmtree(PREFIX / relative, ignore_errors=True)
finish(globals(), src)

import shutil
src = fetch(RECIPE["sources"][0])
from native import port_files, finish, target_env, host_env
ports = port_files(globals())
for name, path in sorted(ports.items()):
    patch = WORK / name
    data = path.read_text().replace("@TERMUX_PREFIX@/bin/sh", "/system/bin/sh").replace("@TERMUX_PREFIX@/tmp", "/data/local/tmp").replace("@TERMUX_PREFIX@", "/system")
    patch.write_text(data)
    run("patch", "-p1", "--batch", "--forward", "-i", patch, cwd=src)

# POSIX realtime functions are part of Bionic libc.
makefile = src / "src/Makefile"
text = makefile.read_text()
old = "FINAL_LIBS+=-ldl -pthread -lrt"
if text.count(old) != 1:
    raise RuntimeError("Unexpected Redis Linux link flags")
text = text.replace(old, "FINAL_LIBS+=-ldl -pthread")
# The release build installs executables, not the module API test fixtures.
# Keep module_tests available to the explicit upstream test targets.
old = "$(TLS_MODULE) module_tests"
if text.count(old) != 1:
    raise RuntimeError("Unexpected Redis release target")
makefile.write_text(text.replace(old, "$(TLS_MODULE)"))
env = target_env(globals())
env["CFLAGS"] += " " + env["CPPFLAGS"] + " -DHAVE_BACKTRACE"
env["LDFLAGS"] += " -landroid-execinfo -landroid-glob"
args = ["CC=" + str(CC), "AR=" + ENV["AR"], "RANLIB=" + ENV["RANLIB"],
        "PREFIX=" + str(PREFIX), "uname_M=" + ("armv7l" if PROFILE["abi"] == "armeabi-v7a" else PROFILE["arch"]), "MALLOC=libc", "USE_JEMALLOC=no", "BUILD_TLS=yes",
        "REDIS_CFLAGS=" + env["CFLAGS"], "REDIS_LDFLAGS=" + env["LDFLAGS"]]
run("make", "-C", src / "src", "-j" + JOBS, *args, env=env)
run("make", "-C", src / "src", *args, "install", env=env)
(PREFIX / "etc").mkdir()
shutil.copy2(src / "redis.conf", PREFIX / "etc/redis.conf")
finish(globals(), src)

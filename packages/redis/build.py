import shutil
src = fetch(RECIPE["sources"][0])
from native import port_files, finish, target_env, host_env
ports = port_files(globals())
for name, path in sorted(ports.items()):
    patch = WORK / name
    data = path.read_text().replace("@TERMUX_PREFIX@/bin/sh", "/system/bin/sh").replace("@TERMUX_PREFIX@/tmp", "/data/local/tmp").replace("@TERMUX_PREFIX@", "/system")
    patch.write_text(data)
    run("patch", "-p1", "--batch", "--forward", "-i", patch, cwd=src)

env = target_env(globals())
env["CFLAGS"] += " " + env["CPPFLAGS"] + " -DHAVE_BACKTRACE"
env["LDFLAGS"] += " -landroid-execinfo -landroid-glob"
args = ["CC=" + str(CC), "AR=" + ENV["AR"], "RANLIB=" + ENV["RANLIB"],
        "PREFIX=" + str(PREFIX), "MALLOC=libc", "USE_JEMALLOC=no", "BUILD_TLS=yes",
        "REDIS_CFLAGS=" + env["CFLAGS"], "REDIS_LDFLAGS=" + env["LDFLAGS"]]
run("make", "-C", src / "src", "-j" + JOBS, *args, env=env)
run("make", "-C", src / "src", *args, "install", env=env)
(PREFIX / "etc").mkdir()
shutil.copy2(src / "redis.conf", PREFIX / "etc/redis.conf")
finish(globals(), src)

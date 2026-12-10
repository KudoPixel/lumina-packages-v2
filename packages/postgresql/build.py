import shutil
src = fetch(RECIPE["sources"][0])
# Build native timezone compiler before configuring the target.
from native import host_env
host = WORK / "host"
host.mkdir()
# PostgreSQL interprets PROFILE as compiler profiling flags.
native_env = host_env()
native_env.pop("PROFILE", None)
run(src / "configure", "--without-readline", "--without-icu", "--without-zlib", cwd=host, env=native_env)
run("make", "-C", host / "src/timezone", "-j" + JOBS, "zic", env=native_env)
from native import port_files, finish, target_env, host_env
ports = port_files(globals())
for name, path in sorted(ports.items()):
    patch = WORK / name
    data = path.read_text().replace("@TERMUX_PREFIX@/bin/sh", "/system/bin/sh").replace("@TERMUX_PREFIX@/tmp", "/data/local/tmp").replace("@TERMUX_PREFIX@", "/system")
    patch.write_text(data)
    run("patch", "-p1", "--batch", "--forward", "-i", patch, cwd=src)

env = target_env(globals())
env.pop("PROFILE", None)
env["CFLAGS"] += " " + env["CPPFLAGS"]
env["LDFLAGS"] += " -landroid-shmem -landroid-execinfo"
target = WORK / "target"
target.mkdir()
run(src / "configure", "--host=" + TRIPLE, "--build=x86_64-pc-linux-gnu",
    "--prefix=" + str(PREFIX), "--without-readline", "--without-icu",
    "--with-openssl", "--with-libxml", "--with-uuid=e2fs",
    "USE_UNNAMED_POSIX_SEMAPHORES=1", "ZIC=" + str(host / "src/timezone/zic"),
    "pgac_cv_prog_cc_LDFLAGS_EX_BE__Wl___export_dynamic=yes",
    "pgac_cv_prog_cc_LDFLAGS__Wl___as_needed=yes", cwd=target, env=env)
run("make", "-j" + JOBS, cwd=target, env=env)
run("make", "install", cwd=target, env=env)
finish(globals(), src)

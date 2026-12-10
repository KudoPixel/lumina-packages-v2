import shutil
src = fetch(RECIPE["sources"][0])
from native import port_files, finish, target_env, host_env
run("./buildconf", "--force", cwd=src, env=host_env())
host = WORK / "host"
host.mkdir()
run(src / "configure", "--disable-all", "--enable-cli", "--enable-phar", "--enable-tokenizer",
    "--without-pear", "--disable-opcache-jit", "--disable-phpdbg", "--disable-cgi",
    cwd=host, env=host_env())
run("make", "-j" + JOBS, "sapi/cli/php", cwd=host, env=host_env())
# Android-specific source changes must not affect the native PHP generator.
ports = port_files(globals())
for name, path in sorted(ports.items()):
    patch = WORK / name
    data = path.read_text().replace("@TERMUX_PREFIX@/bin/sh", "/system/bin/sh").replace("@TERMUX_PREFIX@/tmp", "/data/local/tmp").replace("@TERMUX_PREFIX@", "/system")
    patch.write_text(data)
    run("patch", "-p1", "--batch", "--forward", "-i", patch, cwd=src)
run("./buildconf", "--force", cwd=src, env=host_env())
target = WORK / "target"
target.mkdir()
env = target_env(globals())
env.update(NATIVE_PHP_EXECUTABLE=str(host / "sapi/cli/php"),
           NATIVE_MINILUA_EXECUTABLE=str(host / "ext/opcache/jit/ir/minilua"))
env["CFLAGS"] += " " + env["CPPFLAGS"]
env["LDFLAGS"] += " -landroid-glob -lcrypt -llog -lm -Wl,--as-needed"
run(src / "configure", "--host=" + TRIPLE, "--build=x86_64-pc-linux-gnu",
    "--prefix=" + str(PREFIX), "--sbindir=" + str(PREFIX / "bin"),
    "--enable-fpm", "--disable-phpdbg", "--without-pear", "--disable-opcache-jit",
    "--with-openssl", "--with-curl", "--with-zlib", "--with-bz2=" + str(DEPS),
    "--with-iconv=" + str(DEPS), "--enable-mbstring", "--with-zip",
    "--with-sqlite3", "--with-pdo-sqlite", "--with-mysqli=mysqlnd", "--with-pdo-mysql=mysqlnd",
    "--enable-sockets", "--enable-pcntl", "--enable-bcmath",
    "ac_cv_func_res_nsearch=no", "ac_cv_phpdbg_userfaultfd_writefault=no",
    cwd=target, env=env)
run("make", "-j" + JOBS, cwd=target, env=env)
run("make", "install", cwd=target, env=env)
finish(globals(), src)
root = WORK / "outputs"
root.mkdir()
payload = root / "php"
(WORK / "payload").rename(payload)
fpm = root / "php-fpm"
fpm.mkdir()
for relative in ("bin/php-fpm", "etc/php-fpm.conf.default", "etc/php-fpm.d", "share/man/man8/php-fpm.8"):
    p = payload / relative
    if p.exists():
        dest = fpm / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        p.rename(dest)
if not (fpm / "bin/php-fpm").is_file():
    raise RuntimeError("Missing PHP-FPM binary")
conf = fpm / "etc/php-fpm.conf"
conf.parent.mkdir(exist_ok=True)
conf.write_text("[global]\nerror_log = /proc/self/fd/2\ndaemonize = no\n[www]\nlisten = 127.0.0.1:9000\npm = ondemand\npm.max_children = 4\n")
for name in ("php", "php-fpm"):
    dest = root / name / "share/licenses" / name
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src / "LICENSE", dest / "LICENSE")

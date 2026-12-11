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
# Bionic exports internal resolver symbols that are not public NDK APIs.
# Select the reentrant resolver only when the required declarations exist.
dns_config = src / "ext/standard/config.m4"
text = dns_config.read_text()
old = "PHP_CHECK_FUNC(res_nsearch, resolv, socket)"
new = """AC_CHECK_DECLS([res_nsearch, res_ninit, res_nclose], [], [],
  [[#include <resolv.h>]])
AS_IF([test "$ac_cv_have_decl_res_nsearch" = yes &&
       test "$ac_cv_have_decl_res_ninit" = yes &&
       test "$ac_cv_have_decl_res_nclose" = yes], [
  PHP_CHECK_FUNC(res_nsearch, resolv, socket)
])"""
if text.count(old) != 1:
    raise RuntimeError("Unexpected PHP DNS feature check")
dns_config.write_text(text.replace(old, new))
# Resolve OPcache's default lock directory through PHP's native temporary
# directory API, preserving explicit opcache.lockfile_path configuration.
module = src / "ext/opcache/zend_accelerator_module.c"
text = module.read_text()
old = 'STD_PHP_INI_ENTRY("opcache.lockfile_path"             , "/tmp"'
if text.count(old) != 1:
    raise RuntimeError("Unexpected OPcache lock directory default")
module.write_text(text.replace(old, 'STD_PHP_INI_ENTRY("opcache.lockfile_path"             , ""'))
allocator = src / "ext/opcache/zend_shared_alloc.c"
text = allocator.read_text()
old = '#include "zend_shared_alloc.h"'
if text.count(old) != 1:
    raise RuntimeError("Unexpected OPcache allocator headers")
text = text.replace(old, old + '\n#include "main/php_open_temporary_file.h"')
old = "void zend_shared_alloc_create_lock(char *lockfile_path)"
if text.count(old) != 1:
    raise RuntimeError("Unexpected OPcache lock declaration")
text = text.replace(old, "void zend_shared_alloc_create_lock(const char *lockfile_path)")
old = "zend_shared_alloc_create_lock(ZCG(accel_directives).lockfile_path);"
if text.count(old) != 1:
    raise RuntimeError("Unexpected OPcache lock initialization")
allocator.write_text(text.replace(old,
    "const char *lock_path = ZCG(accel_directives).lockfile_path;\n"
    "\tzend_shared_alloc_create_lock(lock_path && *lock_path ? lock_path : php_get_temporary_directory());"))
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
    "ac_cv_phpdbg_userfaultfd_writefault=no",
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

import shutil
import subprocess
src = fetch(RECIPE["sources"][0])
from native import port_files, finish, target_env, host_env
ports = port_files(globals())
for name, path in sorted(ports.items()):
    if name == "Android-crossfile.patch32" and PROFILE["elf_class"] != "ELF32":
        continue
    if name == "Android-crossfile.patch64" and PROFILE["elf_class"] != "ELF64":
        continue
    patch = WORK / name
    data = path.read_text().replace("@TERMUX_PREFIX@/bin/sh", "/system/bin/sh").replace("@TERMUX_PREFIX@/tmp", "/data/local/tmp").replace("@TERMUX_PREFIX@", "/system")
    patch.write_text(data)
    run("patch", "-p1", "--batch", "--forward", "-i", patch, cwd=src)

env = target_env(globals())
# Bionic provides pthread functions in libc rather than a separate libpthread.
threads = src / "auto/threads"
text = threads.read_text()
if text.count("-lpthread") != 2:
    raise RuntimeError("Unexpected nginx thread library configuration")
threads.write_text(text.replace("-lpthread", "-pthread"))
# Header-only probes otherwise omit the target dependency include paths.
include_probe = src / "auto/include"
text = include_probe.read_text()
old = '$CC -o $NGX_AUTOTEST $NGX_AUTOTEST.c'
if text.count(old) != 1:
    raise RuntimeError("Unexpected nginx header probe")
include_probe.write_text(text.replace(old, '$CC $CC_TEST_FLAGS $NGX_CC_OPT -o $NGX_AUTOTEST $NGX_AUTOTEST.c'))
# Use the signed target headers and libraries for both feature probes
# and final linkage. Do not search host OpenSSL installations.
ssl_conf = src / "auto/lib/openssl/conf"
text = ssl_conf.read_text()
old = 'ngx_feature_path=\n        ngx_feature_libs="-lssl -lcrypto $NGX_LIBDL $NGX_LIBPTHREAD"'
new = ('ngx_feature_path="' + str(DEPS / "include") + '"\n'
       '        ngx_feature_libs="' + str(DEPS / "lib/libssl.so") + " "
       + str(DEPS / "lib/libcrypto.so") + ' $NGX_LIBDL $NGX_LIBPTHREAD"')
if text.count(old) != 1:
    raise RuntimeError("Unexpected nginx OpenSSL probe")
ssl_conf.write_text(text.replace(old, new))
env["CFLAGS"] += " " + env["CPPFLAGS"]
env["LDFLAGS"] += " -Wl,-rpath-link," + str(DEPS / "lib")
# The runtime prefix is supplied by the launcher or embedding application.
try:
    run("./configure", "--prefix=.", "--sbin-path=bin/nginx", "--conf-path=etc/nginx/nginx.conf",
    "--pid-path=var/run/nginx.pid", "--lock-path=var/run/nginx.lock",
    "--error-log-path=var/log/nginx/error.log", "--http-log-path=var/log/nginx/access.log",
    "--crossbuild=Linux:5.4.0:" + ("armv7l" if PROFILE["abi"] == "armeabi-v7a" else PROFILE["arch"]), "--crossfile=" + str(src / "auto/cross/Android"),
    "--with-cc=" + str(CC), "--with-cpp=" + str(CC) + " -E",
    "--with-cc-opt=" + env["CPPFLAGS"] + " " + env["CFLAGS"] + " -DIOV_MAX=1024 -D__USE_GNU=1",
    "--with-ld-opt=" + env["LDFLAGS"] + " -landroid-glob -lcrypt",
    "--with-http_ssl_module", "--with-http_v2_module", "--with-http_realip_module",
    "--with-http_auth_request_module", "--with-stream", "--with-stream_ssl_module",
    "--with-threads", cwd=src, env=env)
except subprocess.CalledProcessError:
    log = src / "objs/autoconf.err"
    if log.is_file():
        print(log.read_text(errors="replace"), flush=True)
    raise
run("make", "-j" + JOBS, cwd=src, env=env)
(PREFIX / "libexec").mkdir()
shutil.copy2(src / "objs/nginx", PREFIX / "libexec/nginx")
(PREFIX / "bin").mkdir()
script = PREFIX / "bin/nginx"
script.write_text('#!/system/bin/sh\nroot=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)\nmkdir -p "$root/var/run" "$root/var/log/nginx"\nexec "$root/libexec/nginx" -p "$root/" "$@"\n')
script.chmod(0o755)
conf = PREFIX / "etc/nginx"
shutil.copytree(src / "conf", conf)
p = conf / "nginx.conf"
p.write_text(p.read_text().replace("listen       80;", "listen       127.0.0.1:8080;"))
shutil.copytree(src / "html", PREFIX / "html")
finish(globals(), src)

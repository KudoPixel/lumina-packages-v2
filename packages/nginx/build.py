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
# The runtime prefix is supplied by the launcher or embedding application.
run("./configure", "--prefix=.", "--sbin-path=bin/nginx", "--conf-path=etc/nginx/nginx.conf",
    "--pid-path=var/run/nginx.pid", "--lock-path=var/run/nginx.lock",
    "--error-log-path=var/log/nginx/error.log", "--http-log-path=var/log/nginx/access.log",
    "--crossbuild=Linux:5.4.0:aarch64", "--crossfile=" + str(src / "auto/cross/Android"),
    "--with-cc=" + str(CC), "--with-cpp=" + str(CC) + " -E",
    "--with-cc-opt=" + env["CPPFLAGS"] + " " + env["CFLAGS"] + " -DIOV_MAX=1024 -D__USE_GNU=1",
    "--with-ld-opt=" + env["LDFLAGS"] + " -landroid-glob -lcrypt",
    "--with-http_ssl_module", "--with-http_v2_module", "--with-http_realip_module",
    "--with-http_auth_request_module", "--with-stream", "--with-stream_ssl_module",
    "--with-threads", cwd=src, env=env)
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

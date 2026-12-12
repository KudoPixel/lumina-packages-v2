"""Cross-build GLib with Android-compatible platform probes."""
from native import apply_patches, finish, host_env, port_files
from meson_android import cross_setup
import shutil

src = fetch(RECIPE["sources"][0])
intl = fetch(RECIPE["sources"][1])
shutil.copytree(intl, src / "subprojects/proxy-libintl-0.5", dirs_exist_ok=True)
ports = port_files(globals())
apply_patches(globals(), src, ports)

def edit(relative, old, new):
    path = src / relative
    text = path.read_text()
    if text.count(old) != 1:
        raise RuntimeError("Unexpected GLib source: " + relative + ": " + old)
    path.write_text(text.replace(old, new))

# Bionic exposes these kernel interfaces differently from glibc. Use the
# portable pthread and child-watch implementations instead.
for name in ("futex(2) system call", "futex_time64(2) system call", "pidfd_open(2) system call"):
    edit("meson.build", "name : '" + name + "')", "name : '" + name + "') and host_system != 'android'")
for name in ("faccessat", "hasmntopt"):
    edit("meson.build", "  '" + name + "',\n", "")
edit("glib/gspawn-posix.c", 'chosen_search_path = "/bin:/usr/bin:.";',
     'chosen_search_path = "/system/bin";')
edit("glib/gspawn-posix.c", 'argv_buffer[0] = (char *) "/bin/sh";',
     'argv_buffer[0] = (char *) "/system/bin/sh";')
edit("glib/gutils.c", 'path = "/bin:/usr/bin:.";', 'path = "/system/bin";')
edit("glib/gutils.c", 'tmp = g_strdup ("/tmp");',
     'tmp = g_strdup (g_getenv ("HOME") ? g_getenv ("HOME") : "/data/local/tmp");')
# Use an isolated and hash-verified host Meson; never ship its host binaries.
venv = WORK / "host-venv"
run("python3", "-m", "venv", "--system-site-packages", venv, env=host_env())
req = WORK / "meson-requirements.txt"
pin = RECIPE["host_meson"]
req.write_text("meson==" + pin["version"] + " --hash=sha256:" + pin["sha256"] + "\n")
run(venv / "bin/python", "-m", "pip", "install", "--require-hashes", "--no-deps",
    "--only-binary=:all:", "-r", req, env=host_env())
cross_setup(globals(), src, "-Dtests=false", "-Dintrospection=disabled",
            "-Dlibmount=disabled", "-Dselinux=disabled", "-Dlibelf=disabled",
            "-Dman-pages=disabled", "-Dnls=disabled", "-Dsysprof=disabled",
            "-Ddtrace=disabled", "-Dsystemtap=disabled", "-Ddocumentation=false",
            meson=venv / "bin/meson")
# Installed development scripts use the application's Python when available.
# The GLib library itself does not need Python.
for file in (PREFIX / "bin").glob("*"):
    if file.is_file() and not file.is_symlink():
        raw = file.read_bytes()
        if raw.startswith(b"#!") and b"python" in raw.splitlines()[0]:
            file.write_bytes(b"#!/system/bin/env python3\n" + raw.split(b"\n", 1)[1])
finish(globals(), src, ports)

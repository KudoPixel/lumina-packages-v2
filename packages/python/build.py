"""Cross-build CPython using its upstream Android-supported configuration."""
import shutil
import subprocess
src = fetch(RECIPE["sources"][0])
version = RECIPE["version"].rsplit(".", 1)[0]
host_python = shutil.which("python" + version)
if not host_python:
    raise RuntimeError("CI requires host Python " + version)
build_dir = WORK / "target"
build_dir.mkdir()
env = ENV.copy()
env.update(CC=str(CC), CXX=str(CXX), LD=str(TOOL / "bin/ld"),
           NM=str(TOOL / "bin/llvm-nm"), READELF=str(TOOL / "bin/llvm-readelf"),
           PKG_CONFIG_LIBDIR=str(DEPS / "lib/pkgconfig"),
           CFLAGS=ENV["CFLAGS"] + " -D__BIONIC_NO_PAGE_SIZE_MACRO",
           LDFLAGS=ENV["LDFLAGS"] + " -Wl,--no-undefined -lm")
# Do not try to run the target interpreter during configure or installation.
host_triple = subprocess.check_output([host_python, "-c",
    "import sysconfig; print(sysconfig.get_config_var('BUILD_GNU_TYPE'))"], text=True).strip()
run(src / "configure", "--host=" + TRIPLE, "--build=" + host_triple,
    "--prefix=" + str(PREFIX), "--with-build-python=" + host_python,
    "--enable-shared", "--without-static-libpython", "--without-ensurepip",
    "--with-system-expat", "--with-openssl=" + str(DEPS),
    "--with-openssl-rpath=no", "ac_cv_file__dev_ptmx=yes",
    "ac_cv_file__dev_ptc=no", "ac_cv_func_wcsftime=no",
    "ac_cv_func_faccessat=no", "ac_cv_buggy_getaddrinfo=no",
    "ac_cv_func_getloadavg=no", "ac_cv_func_sem_clockwait=no",
    "ac_cv_func_preadv2=no", "ac_cv_func_pwritev2=no",
    "ac_cv_func_close_range=no", "ac_cv_func_copy_file_range=no",
    "py_cv_module__tkinter=n/a", "py_cv_module__curses=n/a",
    "py_cv_module__curses_panel=n/a", "py_cv_module_readline=n/a",
    cwd=build_dir, env=env)
run("make", "-j" + JOBS, cwd=build_dir, env=env)
run("make", "install", cwd=build_dir, env=env)
payload = WORK / "payload"
shutil.copytree(PREFIX, payload, symlinks=True)
stdlib = payload / "lib" / ("python" + version)
for folder in ("test", "idlelib", "tkinter", "turtledemo"):
    shutil.rmtree(stdlib / folder, ignore_errors=True)
for p in payload.rglob("*"):
    if p.is_symlink():
        target = os.readlink(p)
        if target.startswith(str(PREFIX) + "/"):
            p.unlink()
            p.symlink_to(os.path.relpath(payload / target.removeprefix(str(PREFIX) + "/"), p.parent))
        continue
    if not p.is_file():
        continue
    with p.open("rb") as f:
        head = f.read(4)
    if head == b"\x7fELF":
        run(TOOL / "bin/llvm-strip", "--strip-unneeded", p)
        run("patchelf", "--set-rpath", "$ORIGIN/" + os.path.relpath(payload / "lib", p.parent), p)
    elif p.parent == payload / "bin" and head.startswith(b"#!"):
        raw = p.read_text()
        if raw.startswith("#!" + str(PREFIX) + "/bin/python"):
            p.write_text("#!/system/bin/env python3\n" + raw.split("\n", 1)[1])
        elif raw.startswith("#!/bin/sh"):
            p.write_text(raw.replace("#!/bin/sh", "#!/system/bin/sh", 1))
for alias in ("python", "python3"):
    p = payload / "bin" / alias
    if not p.exists():
        p.symlink_to("python" + version)
for module in ("_ssl", "_hashlib", "_ctypes", "_sqlite3", "_bz2", "_lzma", "zlib"):
    if not list((stdlib / "lib-dynload").glob(module + ".*.so")):
        raise RuntimeError("Missing Python module: " + module)
notice = payload / "share/licenses/python"
notice.mkdir(parents=True, exist_ok=True)
shutil.copy2(src / "LICENSE", notice / "LICENSE")

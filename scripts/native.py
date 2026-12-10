"""Native recipe utilities: verified port inputs, cross-build and staging."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

def port_files(g):
    spec = g["RECIPE"].get("port")
    if not spec:
        return {}
    cache = g["WORK"] / "downloads" / ("port-" + spec["revision"])
    cache.mkdir(parents=True, exist_ok=True)
    result = {}
    for name, expected in sorted(spec["files"].items()):
        path = cache / name
        if not path.is_file():
            temp = path.with_suffix(path.suffix + ".part")
            url = "https://raw.githubusercontent.com/{}/{}/{}/{}".format(
                spec["repository"], spec["revision"], spec["directory"], name)
            g["run"]("curl", "--fail", "--location", "--retry", "3", "-o", temp, url)
            temp.replace(path)
        data = path.read_bytes()
        actual = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        if actual != expected:
            path.unlink()
            raise RuntimeError("Port input checksum mismatch: " + name)
        result[name] = path
    return result

def apply_patches(g, src, patches):
    for name, path in sorted(patches.items()):
        if name.endswith(".patch"):
            g["run"]("patch", "-p1", "--batch", "--forward", "--dry-run", "-i", path, cwd=src)
            g["run"]("patch", "-p1", "--batch", "--forward", "-i", path, cwd=src)

def target_env(g):
    env = g["ENV"].copy()
    deps = g["DEPS"]
    paths = list((deps / "lib").glob("python*/site-packages"))
    if paths:
        env["PYTHONPATH"] = os.pathsep.join(map(str, paths))
    env["ACLOCAL_PATH"] = str(deps / "share/aclocal")
    env["CXXFLAGS"] = env["CFLAGS"]
    env["LDFLAGS"] += " " + g["RECIPE"].get("extra_ldflags", "")
    return env

def host_env():
    env = os.environ.copy()
    for key in ("CC","CXX","AR","RANLIB","STRIP","LD","CFLAGS","CPPFLAGS","CXXFLAGS","LDFLAGS","PKG_CONFIG_LIBDIR","PKG_CONFIG_PATH","PYTHONPATH"):
        env.pop(key, None)
    return env

def finish(g, src, patches=None):
    prefix, payload = g["PREFIX"], g["WORK"] / "payload"
    shutil.copytree(prefix, payload, symlinks=True)
    for p in list(payload.rglob("*")):
        if p.is_symlink():
            target = os.readlink(p)
            if target.startswith(str(prefix) + "/"):
                p.unlink()
                p.symlink_to(os.path.relpath(payload / target.removeprefix(str(prefix) + "/"), p.parent))
            continue
        if not p.is_file():
            continue
        if p.suffix in (".la", ".pyc"):
            p.unlink()
            continue
        if p.suffix == ".pc":
            relative = os.path.relpath(payload, p.parent)
            p.write_text(p.read_text().replace(str(prefix), "\x24{pcfiledir}/" + relative))
        with p.open("rb") as stream:
            elf = stream.read(4) == b"\x7fELF"
        if elf:
            g["run"](g["TOOL"] / "bin/llvm-strip", "--strip-unneeded", p)
            g["run"]("patchelf", "--set-rpath", "$ORIGIN/" + os.path.relpath(payload / "lib", p.parent), p)
    notice = payload / "share/licenses" / g["RECIPE"]["name"]
    notice.mkdir(parents=True, exist_ok=True)
    for p in src.iterdir():
        if p.is_file() and p.name.upper().startswith(("LICENSE","COPYING","COPYRIGHT","NOTICE")):
            shutil.copy2(p, notice / p.name)
    for path in g["RECIPE"].get("license_paths", []):
        p = src / path
        if p.is_file():
            shutil.copy2(p, notice / p.name)
    if patches:
        for name, path in patches.items():
            if name == "LICENSE":
                shutil.copy2(path, notice / name)
    shutil.copy2(g["RECIPE_DIR"] / "recipe.json", notice / "sources.json")

def build(g):
    r, run = g["RECIPE"], g["run"]
    prefix, deps, work = g["PREFIX"], g["DEPS"], g["WORK"]
    mode = r.get("native_mode", "autotools")
    ports = port_files(g)
    if r["sources"]:
        src = g["fetch"](r["sources"][0])
    else:
        src = work / "port-source"
        src.mkdir()
        for name, path in ports.items():
            shutil.copy2(path, src / name)
    apply_patches(g, src, ports)
    env = target_env(g)
    opts = [s.replace("{deps}",str(deps)).replace("{prefix}",str(prefix)) for s in r.get("options", [])]
    if r.get("autoreconf"):
        run("autoreconf", "-fi", cwd=src, env=env)
    if mode == "headers-meson":
        run("meson", "setup", work / "meson", src, "--prefix", prefix, "--libdir", "lib", *opts, env=host_env())
        run("meson", "compile", "-C", work / "meson", env=host_env())
        run("meson", "install", "-C", work / "meson", env=host_env())
    elif mode == "cmake":
        g["cmake"](src, *opts)
    elif mode == "shmem":
        run("make", "-j" + g["JOBS"], "install", "PREFIX=" + str(prefix), cwd=src, env=env)
    elif mode in ("spawn", "semaphore"):
        if mode == "spawn":
            source, header, installed, cc, soname = "posix_spawn.cpp", "posix_spawn.h", "spawn.h", g["CXX"], "libandroid-spawn"
        else:
            source, header, installed, cc, soname = "sys_sem.c", "sys_sem.h", "sys/sem.h", g["CC"], "libandroid-sysv-semaphore"
        (prefix / "lib").mkdir()
        (prefix / "include" / installed).parent.mkdir(parents=True, exist_ok=True)
        run(cc, "-O2", "-fPIC", "-shared", "-I" + str(src), "-D_GNU_SOURCE", source,
            "-Wl,-soname," + soname + ".so", "-o", prefix / "lib" / (soname + ".so"), cwd=src, env=env)
        shutil.copy2(src / header, prefix / "include" / installed)
    else:
        native = mode == "host-autotools"
        if native:
            env = host_env()
        args = ["--prefix=" + str(prefix), "--libdir=" + str(prefix / "lib")]
        if not native:
            args += ["--host=" + g["TRIPLE"], "--build=x86_64-pc-linux-gnu", "--enable-shared", "--disable-static"]
        if mode == "cups":
            env.update(CHOWNPROG="true", CHGRPPROG="true")
            env["LDFLAGS"] += " -landroid-spawn"
        run(src / "configure", *args, *opts, cwd=src, env=env)
        if mode == "cups":
            run("make", "-C", src / "cups", "-j" + g["JOBS"], "libcups.so.2", env=env)
            run("make", "-C", src / "cups", "install-headers", env=env)
            (prefix / "lib").mkdir(exist_ok=True)
            shutil.copy2(src / "cups/libcups.so.2", prefix / "lib/libcups.so.2")
            (prefix / "lib/libcups.so").symlink_to("libcups.so.2")
        else:
            run("make", "-j" + g["JOBS"], cwd=src, env=env)
            run("make", "install", cwd=src, env=env)
    finish(g, src, ports)

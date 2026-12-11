"""Resolve SDK Python dependencies and install Android-compatible wheels."""
import json
import os
import re
import shutil
import shlex
import subprocess
import tarfile
import urllib.request
import zipfile

host_python = shutil.which("python3.14")
if not host_python:
    raise RuntimeError("CI requires Python 3.14")
host_env = os.environ.copy()
for key in ("CC", "CXX", "AR", "RANLIB", "STRIP", "CFLAGS", "CPPFLAGS",
            "CXXFLAGS", "LDFLAGS", "PKG_CONFIG_LIBDIR", "PKG_CONFIG_PATH", "PYTHONPATH"):
    host_env.pop(key, None)
venv = WORK / "wheel-build-env"
run(host_python, "-m", "venv", venv, env=host_env)
python = venv / "bin/python"
pip = (python, "-m", "pip", "--isolated")
run(*pip, "install", "pip==26.1.2", "cibuildwheel==4.3.1", env=host_env)
if PROFILE["arch"] == "armv7h":
    import runpy
    runpy.run_path(str(RECIPE_DIR / "armv7_wheels.py"))["prepare"](globals(), python, host_env)
report = WORK / "resolve.json"
run(*pip, "install", "--dry-run", "--ignore-installed", "--report", report,
    "-r", RECIPE_DIR / "requirements.txt", "-c", RECIPE_DIR / "constraints.txt", env=host_env)
resolved = json.loads(report.read_text())["install"]
wheel_arch = PROFILE["abi"].replace("-", "_")
rust_target = PROFILE["rust_target"]
platforms = [f"android_{api}_{wheel_arch}" for api in range(PROFILE["api"], 20, -1)]
target_options = [option for tag in platforms for option in ("--platform", tag)]
target_options += ["--implementation", "cp", "--python-version", "3.14", "--abi", "cp314", "--abi", "abi3"]

def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()

def download(record):
    path = WORK / "downloads" / record["filename"]
    if not path.exists():
        partial = path.with_suffix(path.suffix + ".part")
        run("curl", "--fail", "--location", "--retry", "3", "--output", partial, record["url"])
        partial.replace(path)
    if digest(path) != record["digests"]["sha256"]:
        path.unlink()
        raise RuntimeError("Python artifact checksum mismatch: " + record["filename"])
    return path

def extract_source(archive, dest):
    dest.mkdir(parents=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for name in z.namelist():
                if not (dest / name).resolve().is_relative_to(dest):
                    raise RuntimeError("Invalid source archive path")
            z.extractall(dest)
    else:
        with tarfile.open(archive) as t:
            t.extractall(dest, filter="data")
    roots = list(dest.iterdir())
    if len(roots) != 1 or not roots[0].is_dir():
        raise RuntimeError("Unexpected Python source layout")
    return roots[0]

# cibuildwheel's Android setup replaces PKG_CONFIG_LIBDIR and related
# variables with the reference Python prefix. Supply an isolated pkg-config
# executable via the build-machine PATH for backends that call pkg-config
# directly, and a backend-local environment for those using PKG_CONFIG.
pkgconfig = WORK / "android-pkg-config"
pkgconfig.mkdir()
pc_dirs = os.pathsep.join(str(DEPS / name) for name in ("lib/pkgconfig", "share/pkgconfig"))
pc = pkgconfig / "pkg-config"
pc.write_text("#!/bin/sh\n"
              "unset PKG_CONFIG_SYSROOT_DIR PKG_CONFIG_PATH PKG_CONFIG_RELOCATE_PATHS\n"
              "export PKG_CONFIG_LIBDIR=" + shlex.quote(pc_dirs) + "\n"
              'exec /usr/bin/pkg-config "$@"\n')
pc.chmod(0o755)
run(pc, "--exists", "libffi", "openssl", env=host_env)
run(pc, "--cflags", "--libs", "libffi", env=host_env)

wheelhouse = WORK / "wheelhouse"
wheelhouse.mkdir()
lock = []
for item in sorted(resolved, key=lambda x: canonical(x["metadata"]["name"])):
    name, version = item["metadata"]["name"], item["metadata"]["version"]
    key = canonical(name)
    req = urllib.request.Request(f"https://pypi.org/pypi/{key}/{version}/json",
                                 headers={"User-Agent": "Lumina package builder"})
    with urllib.request.urlopen(req, timeout=60) as response:
        records = {r["filename"]: r for r in json.load(response)["urls"]}
    dest = WORK / "wheel-download" / key
    dest.mkdir(parents=True)
    if key != "pyserial":
        try:
            run(*pip, "download", "--no-deps", "--only-binary=:all:", *target_options,
                "--dest", dest, name + "==" + version, env=host_env)
        except subprocess.CalledProcessError:
            pass
    found = list(dest.glob("*.whl"))
    if found:
        if len(found) != 1 or found[0].name not in records:
            raise RuntimeError("Unexpected wheel selection: " + name)
        record = records[found[0].name]
        if digest(found[0]) != record["digests"]["sha256"]:
            raise RuntimeError("Wheel checksum mismatch: " + name)
        wheel = found[0]
    else:
        sources = [r for r in records.values() if r["packagetype"] == "sdist"]
        if len(sources) != 1:
            raise RuntimeError("Expected a single source distribution: " + name)
        record = sources[0]
        if key == "esptool" and record["digests"]["sha256"] != RECIPE["sources"][0]["sha256"]:
            raise RuntimeError("esptool source checksum differs from recipe")
        source = extract_source(download(record), WORK / "python-sources" / key)
        if key == "pyserial":
            for relative in ("serial/tools/list_ports_posix.py", "serial/serialposix.py"):
                module = source / relative
                text = module.read_text()
                old = "if plat[:5] == 'linux':"
                if text.count(old) != 1:
                    raise RuntimeError("Unexpected pySerial platform detection: " + relative)
                module.write_text(text.replace(old, "if plat.startswith(('linux', 'android')):"))
        if key == "cffi":
            setup = source / "setup.py"
            text = setup.read_text()
            old = "os.environ.get('PKG_CONFIG','pkg-config')"
            if text.count(old) != 1:
                raise RuntimeError("Unexpected CFFI pkg-config configuration")
            setup.write_text(text.replace(old, repr(str(pc))))
        if key == "psutil":
            common = source / "psutil/_common.py"
            text = common.read_text()
            old = 'LINUX = sys.platform.startswith("linux")'
            if text.count(old) != 1:
                raise RuntimeError("Unexpected psutil platform detection")
            common.write_text(text.replace(old, 'LINUX = sys.platform.startswith(("linux", "android"))'))
        if key == "pyserial" or item["download_info"]["url"].endswith((".tar.gz", ".zip", ".tar.bz2", ".tar.xz")):
            try:
                run(*pip, "wheel", "--no-deps", "--wheel-dir", dest, source, env=host_env)
            except subprocess.CalledProcessError:
                pass
        pure = [p for p in dest.glob("*.whl") if p.name.endswith("-none-any.whl")]
        if pure:
            wheel = pure[0]
        else:
            run("rustup", "target", "add", rust_target, env=host_env)
            cross = host_env.copy()
            cross.update(ANDROID_API_LEVEL=str(PROFILE["api"]),
                         CIBW_TEST_SKIP="*", CIBW_REPAIR_WHEEL_COMMAND_ANDROID="",
                         CIBW_ENVIRONMENT_ANDROID=(
                             f'OPENSSL_DIR="{DEPS}" OPENSSL_NO_VENDOR=1 '
                             f'PKG_CONFIG_ALLOW_CROSS=1 PKG_CONFIG_PATH="{pc_dirs}" '
                             f'CARGO_TARGET_{rust_target.upper().replace("-", "_")}_LINKER="{CC}"'))
            output = dest / "android"
            output.mkdir()
            run(python, "-m", "cibuildwheel", "--only", "cp314-android_" + wheel_arch,
                "--output-dir", output, source.name, cwd=source.parent, env=cross)
            built = list(output.glob("*.whl"))
            if len(built) != 1:
                raise RuntimeError("Expected exactly one Android wheel: " + name)
            wheel = built[0]
    if not (wheel.name.endswith("-none-any.whl") or any(wheel.name.endswith("-" + tag + ".whl") for tag in platforms)):
        raise RuntimeError("Incompatible wheel platform: " + wheel.name)
    final = wheelhouse / wheel.name
    shutil.copy2(wheel, final)
    lock.append({"name": name, "version": version, "source": record["url"],
                 "source_sha256": record["digests"]["sha256"], "wheel": final.name, "wheel_sha256": digest(final)})

for output_name in ("esp-idf-python", "esptool"):
    payload = WORK / "outputs" / output_name
    site = payload / "lib/python3.14/site-packages"
    site.mkdir(parents=True)
    selected = [wheelhouse / r["wheel"] for r in lock
                if (canonical(r["name"]) == "esptool") == (output_name == "esptool")]
    run(*pip, "install", "--no-index", "--no-deps", "--no-compile", "--only-binary=:all:",
        *target_options, "--target", site, *selected, env=host_env)
    bin_dir = payload / "bin"
    generated = site / "bin"
    if generated.is_dir():
        bin_dir.mkdir()
        for script in generated.iterdir():
            if not script.is_file() or script.is_symlink():
                raise RuntimeError("Invalid generated Python entry point")
            text = script.read_text()
            if not text.startswith("#!"):
                raise RuntimeError("Unexpected non-Python entry point: " + script.name)
            (bin_dir / script.name).write_text("#!/system/bin/env python3\n" + text.split("\n", 1)[1])
            (bin_dir / script.name).chmod(0o755)
        shutil.rmtree(generated)
    for path in site.rglob("*.so"):
        if path.is_file() and not path.is_symlink():
            run(TOOL / "bin/llvm-strip", "--strip-unneeded", path)
            run("patchelf", "--set-rpath", "$ORIGIN:$ORIGIN/" + os.path.relpath(payload / "lib", path.parent), path)
    notice = payload / "share/licenses" / output_name
    notice.mkdir(parents=True)
    shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")
    (notice / "wheel-lock.json").write_text(json.dumps(lock, indent=2) + "\n")
    if output_name == "esp-idf-python":
        config = payload / "share/esp-idf-tools"
        config.mkdir(parents=True)
        (config / "espidf.constraints.v6.1.txt").write_text(
            "".join(f"{r['name']}=={r['version']}\n" for r in lock))

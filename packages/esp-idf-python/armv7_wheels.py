"""Configure the Android ARMv7 wheel builder with the target Python SDK."""
import hashlib
import io
import json
from pathlib import Path
import runpy
import shlex
import subprocess
import tarfile


def replace(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise RuntimeError("Unexpected wheel builder input: " + path.name)
    path.write_text(text.replace(old, new))


def prepare(g, python, env):
    work, deps, tool = g["WORK"], g["DEPS"], g["TOOL"]
    profile = g["PROFILE"]
    cc, cxx = str(g["CC"]), str(g["CXX"])
    configs = list((deps / "lib/python3.14").glob("_sysconfigdata_*_android_*.py"))
    if len(configs) != 1:
        raise RuntimeError("Expected one ARMv7 Python sysconfig module")
    config = configs[0]
    values = runpy.run_path(str(config))["build_time_vars"]
    if values["SIZEOF_VOID_P"] != 4 or values["ANDROID_API_LEVEL"] != profile["api"]:
        raise RuntimeError("Invalid target Python ABI")
    old_deps = str(Path(values["prefix"]).parent / "dependencies")
    old_tool = str(Path(shlex.split(values["CC"])[-1]).parent.parent)
    for key, value in values.items():
        if isinstance(value, str):
            values[key] = value.replace(old_deps, str(deps)).replace(old_tool, str(tool))
    metadata = ("build_time_vars = " + repr(values) + "\n").encode()

    # cibuildwheel consumes a Python distribution containing a prefix and
    # an android.py environment entry point.
    flags = "-O2 -fPIC -D__BIONIC_NO_PAGE_SIZE_MACRO -I" + str(deps / "include")
    ldflags = ("-L" + str(deps / "lib") +
               " -Wl,--build-id=sha1 -Wl,--no-undefined -Wl,-z,max-page-size=16384 -lm")
    variables = {
        "CC": cc, "CXX": cxx, "AR": str(tool / "bin/llvm-ar"),
        "AS": str(tool / "bin/llvm-as"), "LD": str(tool / "bin/ld"),
        "NM": str(tool / "bin/llvm-nm"), "RANLIB": str(tool / "bin/llvm-ranlib"),
        "READELF": str(tool / "bin/llvm-readelf"), "STRIP": str(tool / "bin/llvm-strip"),
        "CFLAGS": flags, "CXXFLAGS": flags, "LDFLAGS": ldflags,
        "PKG_CONFIG_LIBDIR": str(deps / "lib/pkgconfig") + ":" + str(deps / "share/pkgconfig"),
        "HOST_CC": "/usr/bin/cc", "HOST_CXX": "/usr/bin/c++",
        "HOST_AR": "/usr/bin/ar", "CPU_COUNT": str(g["JOBS"]),
    }
    script = ("#!/bin/sh\nset -eu\n[ \"$1\" = env ]\n" +
              "".join("printf '%s\\n' " + shlex.quote("export " + key + "=" + shlex.quote(value)) + "\n"
                      for key, value in variables.items())).encode()
    relative = "prefix/" + config.relative_to(deps).as_posix()
    archive = work / "python-3.14-arm-linux-androideabi.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(deps, arcname="prefix", filter=lambda info: None if info.name == relative else info)
        for name, content, mode in ((relative, metadata, 0o644), ("android.py", script, 0o755)):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(content), mode
            tar.addfile(info, io.BytesIO(content))
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    package = Path(subprocess.check_output(
        [str(python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True, env=env).strip()) / "cibuildwheel"
    architecture = package / "architecture.py"
    replace(architecture, "    arm64_v8a = auto()\n",
            "    arm64_v8a = auto()\n    armeabi_v7a = auto()\n")
    replace(architecture, '"android": {cls.x86_64, cls.arm64_v8a}',
            '"android": {cls.x86_64, cls.arm64_v8a, cls.armeabi_v7a}')
    replace(package / "logger.py", '    "android_arm64_v8a": "Android arm64_v8a",\n',
            '    "android_arm64_v8a": "Android arm64_v8a",\n'
            '    "android_armeabi_v7a": "Android armeabi_v7a",\n')
    resources = package / "resources"
    record = ("  { identifier = \"cp314-android_armeabi_v7a\", version = \"3.14\", url = " +
              json.dumps(archive.as_uri()) + ", sha256 = " + json.dumps(digest) + " },\n")
    replace(resources / "build-platforms.toml", "[android]\npython_configurations = [\n",
            "[android]\npython_configurations = [\n" + record)
    android = package / "platforms/android.py"
    replace(android, 'ANDROID_TRIPLET = {\n',
            'ANDROID_TRIPLET = {\n    "armeabi_v7a": "arm-linux-androideabi",\n')
    replace(android, "    cargo_target = android_triplet(config.identifier)\n",
            "    cargo_target = (" + repr(profile["rust_target"]) +
            " if config.arch == 'armeabi_v7a' else android_triplet(config.identifier))\n")
    replace(android, '    env["PYO3_CROSS_LIB_DIR"] = str(python_dir / "prefix" / "lib")\n',
            '    env["PYO3_CROSS_LIB_DIR"] = str(python_dir / "prefix" / "lib")\n'
            '    if config.arch == "armeabi_v7a":\n'
            '        env["PYO3_CROSS"] = "1"\n'
            '        env["PYO3_CROSS_PYTHON_VERSION"] = config.version\n')
    replace(resources / "android/rust_shim.py", '    target = os.environ.get("CIBW_HOST_TRIPLET")\n',
            '    target = os.environ.get("CIBW_HOST_TRIPLET")\n'
            '    if target:\n'
            '        target = os.environ.get("CARGO_BUILD_TARGET", target)\n')

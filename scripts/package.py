#!/usr/bin/env python3
"""Create standard Pacman archives and verify their target ELF closure."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import struct
from recipes import outputs

root = Path(__file__).resolve().parents[1]
payload, out, recipe_path, profile_path = map(lambda p: Path(p).resolve(), sys.argv[1:5])
recipe = outputs(json.loads(recipe_path.read_text()))[sys.argv[5]]
dependency_libdirs = [Path(p) for p in sys.argv[6:]]
profile = json.loads(profile_path.read_text())
out.mkdir(parents=True, exist_ok=True)
tool = Path(os.environ["ANDROID_NDK_HOME"]) / "toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf"
epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
def run(*args, **kwargs):
    subprocess.run([str(x) for x in args], check=True, **kwargs)

def valid_dependency_symlink(path):
    """Resolve a relative install path in the declared package dependency closure."""
    roots = list(dict.fromkeys([payload, *(p.parent.resolve() for p in dependency_libdirs)]))
    pending = list(path.relative_to(payload).parts)
    resolved = []
    hops = 0
    while pending:
        part = pending.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            if not resolved:
                return False
            resolved.pop()
            continue
        candidates = (root.joinpath(*resolved, part) for root in roots)
        entry = next((p for p in candidates if p.is_symlink() or p.exists()), None)
        if entry is None:
            return False
        if entry.is_symlink():
            link = Path(os.readlink(entry))
            hops += 1
            if link.is_absolute() or hops > 40:
                return False
            pending = list(link.parts) + pending
        else:
            if pending and not entry.is_dir():
                return False
            resolved.append(part)
    return bool(resolved)


libs = {p.name for directory in [payload / "lib", *dependency_libdirs] for p in directory.rglob("*.so*")}
system = set(profile["system_libraries"])
for p in sorted(payload.rglob("*")):
    if p.is_symlink():
        if not p.resolve().is_relative_to(payload) or not p.exists():
            if not valid_dependency_symlink(p):
                raise RuntimeError("invalid library symlink: " + str(p))
        continue
    if not p.is_file():
        continue
    if p.relative_to(payload).parts[0] == "sysroot":
        # NDK linker stubs are target inputs, not runnable ELF payloads.
        continue
    with p.open("rb") as stream:
        if stream.read(4) != b"\x7fELF":
            continue
    info = subprocess.check_output([str(tool), "-h", "-l", "-d", str(p)], text=True)
    if not re.search(r"Machine:\s+" + re.escape(profile["elf_machine"]) + r"\s*$", info, re.MULTILINE):
        # Embedded target objects are data for a cross compiler, not host executables.
        relative = p.relative_to(payload).as_posix()
        targets = recipe.get("target_artifacts", {})
        allowed = [machine for directory, machine in targets.items()
                   if relative.startswith(directory.rstrip("/") + "/")]
        with p.open("rb") as stream:
            header = stream.read(20)
        if len(header) != 20 or header[4] != 1 or header[5] not in (1, 2):
            raise RuntimeError("invalid foreign ELF class or byte order: " + relative)
        kind, machine = struct.unpack_from("<HH" if header[5] == 1 else ">HH", header, 16)
        if (machine not in allowed or kind != 1 or
                (header[5] == 2 and machine != 94) or
                re.search(r"Shared library:|\bINTERP\b", info)):
            raise RuntimeError("wrong target ELF: " + relative)
        continue
    if not re.search(r"Class:\s+" + profile["elf_class"] + r"\s*$", info, re.MULTILINE):
        raise RuntimeError("wrong target ELF class: " + str(p))
    for name in re.findall(r"Shared library: \[([^\]]+)\]", info):
        if name not in libs | system:
            raise RuntimeError("unresolved ELF dependency: " + name + " in " + str(p))
    if "ld-linux" in info or "/lib64/ld-" in info:
        raise RuntimeError("non-Android interpreter: " + str(p))

version = recipe["version"] + "-" + str(recipe["pkgrel"])
size = sum(p.stat().st_size for p in payload.rglob("*") if p.is_file() and not p.is_symlink())
name = recipe["name"]
fields = {"pkgname": name, "pkgbase": recipe["pkgbase"], "pkgver": version,
          "pkgdesc": recipe["description"], "url": recipe["url"],
          "builddate": epoch, "packager": "Lumina CI", "size": size, "arch": profile["arch"]}
info = "".join(f"{key} = {value}\n" for key, value in fields.items())
for key, values in (("license", recipe["license"]), ("depend", recipe.get("dependencies", [])),
                    ("backup", recipe.get("backup", []))):
    info += "".join(f"{key} = {value}\n" for value in values)
(payload / ".PKGINFO").write_text(info)
(payload / ".BUILDINFO").write_text(
    f"format = 2\npkgname = {name}\npkgbase = {recipe['pkgbase']}\npkgver = {version}\n"
    f"pkgarch = {profile['arch']}\npackager = Lumina CI\nbuilddate = {epoch}\n"
)
for p in payload.rglob("*"):
    os.utime(p, (epoch, epoch), follow_symlinks=False)
entries = sorted(p.relative_to(payload).as_posix() for p in payload.rglob("*"))
# bsdtar's mtree writer records the same paths as the package.
with (payload / ".MTREE").open("wb") as dest:
    mtree = subprocess.check_output(["bsdtar", "-cnf", "-", "--format=mtree",
        "--options=!all,use-set,type,uid,gid,mode,time,size,md5,sha256,link",
        *entries], cwd=payload)
    import gzip
    dest.write(gzip.compress(mtree, mtime=0))
os.utime(payload / ".MTREE", (epoch, epoch))
filename = f"{name}-{version}-{profile['arch']}.pkg.tar.zst"
run("bsdtar", "--zstd", "-cf", out / filename, "--uid", "0", "--gid", "0",
    "--uname", "root", "--gname", "root", "-n", *sorted(entries+[".MTREE"]), cwd=payload)
run("bsdtar", "-tf", out / filename)
with (out / filename).open("rb") as f:
    sha = hashlib.file_digest(f, "sha256").hexdigest()
with (out / "SHA256SUMS").open("a") as manifest:
    manifest.write(f"{sha}  {filename}\n")
(out / (filename+".json")).write_text(json.dumps({"recipe": recipe, "profile": profile,
    "commit": os.environ.get("GITHUB_SHA"), "build_key": os.environ.get("LUMINA_BUILD_KEY"), "sha256": sha}, indent=2)+"\n")

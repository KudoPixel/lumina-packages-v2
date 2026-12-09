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

root = Path(__file__).resolve().parents[1]
recipe = json.loads((root / "packages/pacman/recipe.json").read_text())
profile = json.loads((root / "profiles/android-aarch64.json").read_text())
payload, out = map(lambda p: Path(p).resolve(), sys.argv[1:])
tool = Path(os.environ["ANDROID_NDK_HOME"]) / "toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf"
epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
def run(*args, **kwargs):
    subprocess.run([str(x) for x in args], check=True, **kwargs)

assert (payload / "bin/pacman").is_file()
libs = {p.name for p in (payload / "lib").iterdir()}
system = {"libc.so", "libm.so", "libdl.so", "liblog.so", "libz.so", "libandroid.so"}
for p in sorted(list((payload / "bin").iterdir()) + list((payload / "lib").iterdir())):
    if p.is_symlink():
        if not p.resolve().is_relative_to(payload) or not p.exists():
            raise RuntimeError("invalid library symlink: " + str(p))
        continue
    info = subprocess.check_output([str(tool), "-h", "-l", "-d", str(p)], text=True)
    if not re.search(r"Machine:\s+AArch64", info):
        raise RuntimeError("non-AArch64 ELF: " + str(p))
    for name in re.findall(r"Shared library: \[([^\]]+)\]", info):
        if name not in libs | system:
            raise RuntimeError("unresolved ELF dependency: " + name + " in " + str(p))
    if "ld-linux" in info or "/lib64/ld-" in info:
        raise RuntimeError("non-Android interpreter: " + str(p))

version = recipe["version"] + "-" + str(recipe["pkgrel"])
size = sum(p.stat().st_size for p in payload.rglob("*") if p.is_file() and not p.is_symlink())
(payload / ".PKGINFO").write_text(
    f"pkgname = pacman\npkgbase = pacman\npkgver = {version}\n"
    f"pkgdesc = Lumina experimental Android package manager\n"
    f"url = https://archlinux.org/pacman/\nbuilddate = {epoch}\n"
    f"packager = Lumina CI\nsize = {size}\narch = {profile['arch']}\nlicense = GPL-2.0-or-later\n"
)
(payload / ".BUILDINFO").write_text(
    f"format = 2\npkgname = pacman\npkgbase = pacman\npkgver = {version}\n"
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
filename = f"pacman-{version}-{profile['arch']}.pkg.tar.zst"
run("bsdtar", "--zstd", "-cf", out / filename, "--uid", "0", "--gid", "0",
    "--uname", "root", "--gname", "root", "-n", *sorted(entries+[".MTREE"]), cwd=payload)
run("bsdtar", "-tf", out / filename)
with (out / filename).open("rb") as f:
    sha = hashlib.file_digest(f, "sha256").hexdigest()
(out / "SHA256SUMS").write_text(f"{sha}  {filename}\n")
(out / "provenance.json").write_text(json.dumps({"recipe": recipe, "profile": profile,
    "commit": os.environ.get("GITHUB_SHA"), "sha256": sha, "status": "experimental; runtime not verified"}, indent=2)+"\n")
# Native host utility; the Android executable is never run on the build host.
run("repo-add", out / "lumina-preview.db.tar.gz", out / filename)

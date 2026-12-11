import shutil
src = fetch(RECIPE["sources"][0])
autotools(src, "--disable-multi-os-directory", "ac_cv_func_memfd_create=no")
payload = WORK / "payload"
shutil.copytree(PREFIX, payload, symlinks=True)
for p in payload.rglob("*"):
    if p.is_symlink() or not p.is_file():
        continue
    if p.suffix == ".pc":
        p.write_text(p.read_text().replace(str(PREFIX), "\u0024{pcfiledir}/../.."))
    elif p.suffix == ".la":
        p.unlink()
    else:
        with p.open("rb") as f:
            elf = f.read(4) == b"\x7fELF"
        if elf:
            run(TOOL / "bin/llvm-strip", "--strip-unneeded", p)
            run("patchelf", "--set-rpath", "$ORIGIN" if p.parent == payload / "lib" else "$ORIGIN/../lib", p)
notice = payload / "share/licenses" / RECIPE["name"]
notice.mkdir(parents=True, exist_ok=True)
for p in src.iterdir():
    if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING", "COPYRIGHT")):
        shutil.copy2(p, notice / p.name)

# GNU Info directory indexes are generated for the installation, not owned by packages.
(WORK / "payload/share/info/dir").unlink(missing_ok=True)

import shutil
src = fetch(RECIPE["sources"][0])
autotools(src)
root = WORK / "outputs"
tool = root / "pkgconf"
lib = root / "libpkgconf"
(tool / "bin").mkdir(parents=True)
(tool / "libexec").mkdir()
shutil.copy2(PREFIX / "bin/pkgconf", tool / "libexec/pkgconf")
run(TOOL / "bin/llvm-strip", "--strip-unneeded", tool / "libexec/pkgconf")
run("patchelf", "--set-rpath", "$ORIGIN/../lib", tool / "libexec/pkgconf")
run(CC, "-O2", RECIPE_DIR / "launcher.c", "-o", tool / "bin/pkgconf")
(tool / "bin/pkg-config").symlink_to("pkgconf")
(lib / "lib").mkdir(parents=True)
for p in (PREFIX / "lib").glob("libpkgconf.so*"):
    out = lib / "lib" / p.name
    shutil.copy2(p, out, follow_symlinks=False)
    if not out.is_symlink():
        run(TOOL / "bin/llvm-strip", "--strip-unneeded", out)
        run("patchelf", "--set-rpath", "$ORIGIN", out)
shutil.copytree(PREFIX / "include", lib / "include")
if (PREFIX / "lib/pkgconfig").exists():
    shutil.copytree(PREFIX / "lib/pkgconfig", lib / "lib/pkgconfig")
    for p in (lib / "lib/pkgconfig").glob("*.pc"):
        p.write_text(p.read_text().replace("prefix=" + str(PREFIX), "prefix=\u0024{pcfiledir}/../..").replace(str(PREFIX), "\u0024{prefix}"))
for name in ("pkgconf", "libpkgconf"):
    notice = root / name / "share/licenses" / name
    notice.mkdir(parents=True)
    for p in src.iterdir():
        if p.is_file() and p.name.upper().startswith(("COPYING", "LICENSE")):
            shutil.copy2(p, notice / p.name)

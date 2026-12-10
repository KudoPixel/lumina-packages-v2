"""SQLite amalgamation: build the library and CLI without Tcl or host readline."""
import shutil
src = fetch(RECIPE["sources"][0])
env = ENV.copy()
run(src / "configure", "--host=" + TRIPLE, "--prefix=" + str(PREFIX),
    "--disable-static", "--enable-shared", "--disable-readline",
    "--disable-tcl", "--enable-fts5", cwd=src, env=env)
run("make", "-j" + JOBS, cwd=src, env=env)
run("make", "install", cwd=src, env=env)
payload = WORK / "payload"
shutil.copytree(PREFIX, payload, symlinks=True)
for p in payload.rglob("*"):
    if p.is_file() and not p.is_symlink():
        if p.suffix == ".pc":
            p.write_text(p.read_text().replace(str(PREFIX), "\u0024{pcfiledir}/../.."))
            continue
        if p.suffix == ".la":
            p.unlink()
            continue
        with p.open("rb") as f:
            elf = f.read(4) == b"\x7fELF"
        if elf:
            run(TOOL / "bin/llvm-strip", "--strip-unneeded", p)
            run("patchelf", "--set-rpath", "$ORIGIN" if p.parent == payload / "lib" else "$ORIGIN/../lib", p)
notice = payload / "share/licenses/sqlite"
notice.mkdir(parents=True, exist_ok=True)
(notice / "PUBLIC-DOMAIN").write_text("SQLite is in the public domain. See https://sqlite.org/copyright.html\n")

from native import finish, target_env, host_env
src = fetch(RECIPE["sources"][0])
env = target_env(globals())
env["CFLAGS"] += " " + env["CPPFLAGS"]
run(src / "configure", "--host=" + TRIPLE, "--build=x86_64-pc-linux-gnu",
    "--prefix=" + str(PREFIX), "--libdir=" + str(PREFIX / "lib"),
    "--with-build-cc=gcc", "--with-shared", "--without-normal", "--without-debug",
    "--without-ada", "--without-cxx-binding", "--without-tests", "--without-progs",
    "--without-gpm", "--disable-stripping", "--disable-db-install",
    "--enable-widec", "--enable-overwrite", "--enable-pc-files",
    "--with-pkg-config-libdir=" + str(PREFIX / "lib/pkgconfig"),
    "--with-default-terminfo-dir=/nonexistent/lumina/share/terminfo",
    "--with-terminfo-dirs=/nonexistent/lumina/share/terminfo",
    "--with-fallbacks=dumb,linux,vt100,vt220,xterm,xterm-256color,screen,screen-256color,tmux,tmux-256color",
    cwd=src, env=env)
run("make", "-j" + JOBS, cwd=src, env=env)
run("make", "install", cwd=src, env=env)
# Compile the data with the native tic executable, never a target program.
terminfo = PREFIX / "share/terminfo"
terminfo.mkdir(parents=True, exist_ok=True)
run("tic", "-x", "-o", terminfo, src / "misc/terminfo.src", env=host_env())
# The wide implementation also provides the legacy narrow library interface.
for name in ("ncurses", "form", "menu", "panel"):
    alias = PREFIX / "lib" / ("lib" + name + ".so")
    target = PREFIX / "lib" / ("lib" + name + "w.so")
    if not target.is_file():
        raise RuntimeError("Missing ncurses library: " + target.name)
    if not alias.exists() and not alias.is_symlink():
        alias.symlink_to(target.name)
for name in ("curses", "tinfo", "termcap"):
    alias = PREFIX / "lib" / ("lib" + name + ".so")
    if not alias.exists() and not alias.is_symlink():
        alias.symlink_to("libncursesw.so")
# Keep configuration helpers independent of their staging prefix.
for script in (PREFIX / "bin").glob("ncurses*-config"):
    text = script.read_text()
    old = 'prefix="' + str(PREFIX) + '"'
    if old not in text:
        raise RuntimeError("Unexpected ncurses config helper")
    text = text.replace(old, 'prefix=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)', 1)
    text = text.replace(str(PREFIX), "${prefix}")
    script.write_text("#!/system/bin/sh\n" + text.split("\n", 1)[1])
finish(globals(), src)

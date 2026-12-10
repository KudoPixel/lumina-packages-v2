"""Build Xlib with Bionic's integrated POSIX thread implementation."""
from native import finish, target_env

src = fetch(RECIPE["sources"][0])
configure = src / "configure"
script = configure.read_text()
old = "XTHREADLIB=-lpthread"
if script.count(old) != 1:
    raise RuntimeError("Unexpected Xlib Linux thread linker configuration")
configure.write_text(script.replace(old, "XTHREADLIB=-pthread", 1))

env = target_env(globals())
run(configure, "--prefix=" + str(PREFIX), "--libdir=" + str(PREFIX / "lib"),
    "--host=" + TRIPLE, "--build=x86_64-pc-linux-gnu",
    "--enable-shared", "--disable-static", *RECIPE["options"], cwd=src, env=env)
run("make", "-j" + JOBS, cwd=src, env=env)
run("make", "install", cwd=src, env=env)
finish(globals(), src)

"""Native Git; no GUI, Perl, Rust, or Python build-time runtime dependency."""
import shutil
src = fetch(RECIPE["sources"][0])
env = ENV.copy()
# Lumina uses PROFILE for its target; Git uses it to enable PGO.
env.pop("PROFILE", None)
# Git uses SHELL_PATH both for installed scripts and host code generators.
# Keep the target interpreter while running generators with the host shell.
makefile = src / "Makefile"
make_text = makefile.read_text()
anchor = "\t$(QUIET_GEN)$(SHELL_PATH) "
if anchor not in make_text:
    raise RuntimeError("Git host generator anchor changed")
makefile.write_text(make_text.replace(anchor, "\t$(QUIET_GEN)$(SHELL) "))
# Configure's tests use the cross compiler; build-time shell scripts still run
# with the runner's shell. SHELL_PATH is the installed script interpreter.
run(src / "configure", "--host=" + TRIPLE, "--prefix=" + str(PREFIX),
    "--with-curl=" + str(DEPS), "--with-openssl=" + str(DEPS),
    "--without-expat", "--without-tcltk",
    "ac_cv_fread_reads_directories=yes", "ac_cv_snprintf_returns_bogus=no",
    "ac_cv_iconv_omits_bom=no", "ac_cv_header_libintl_h=no",
    cwd=src, env=env)
args = [
    "PROFILE=",  # Never consume a host or target PGO profile in this cross-build.
    "prefix=" + str(PREFIX), "CC=" + ENV["CC"], "AR=" + ENV["AR"],
    "SHELL=/bin/sh", "SHELL_PATH=/system/bin/sh",
    "PROCFS_EXECUTABLE_PATH=/proc/self/exe", "NO_GETTEXT=1", "NO_ICONV=1", "NO_EXPAT=1",
    "NO_PERL=1", "NO_PYTHON=1", "NO_TCLTK=1", "NO_RUST=1", "NO_NSEC=1",
    "NO_INSTALL_HARDLINKS=1", "INSTALL_SYMLINKS=1", "RUNTIME_PREFIX=1",
    "CSPRNG_METHOD=openssl", "DEFAULT_PAGER=cat", "DEFAULT_EDITOR=vi",
    "CURLDIR=" + str(DEPS), "OPENSSLDIR=" + str(DEPS),
    "CFLAGS=" + ENV["CFLAGS"] + " " + ENV["CPPFLAGS"],
    "LDFLAGS=" + ENV["LDFLAGS"],
]
run("make", "-j" + JOBS, *args, "all", cwd=src, env=env)
run("make", *args, "install", cwd=src, env=env)
payload = WORK / "payload"
shutil.copytree(PREFIX, payload, symlinks=True)
# Git's install may create absolute links to its staging prefix.
for p in payload.rglob("*"):
    if p.is_symlink():
        target = os.readlink(p)
        if target.startswith(str(PREFIX) + "/"):
            p.unlink()
            p.symlink_to(os.path.relpath(payload / target.removeprefix(str(PREFIX) + "/"), p.parent))
        continue
    if not p.is_file():
        continue
    with p.open("rb") as f:
        elf = f.read(4) == b"\x7fELF"
    if elf:
        run(TOOL / "bin/llvm-strip", "--strip-unneeded", p)
        run("patchelf", "--set-rpath", "$ORIGIN/" + os.path.relpath(payload / "lib", p.parent), p)
# TLS trust uses Lumina's CA bundle rather than the runner's path.
if not (payload / "libexec/git-core/git-remote-https").exists():
    raise RuntimeError("Git HTTPS transport was not built")
notice = payload / "share/licenses/git"
notice.mkdir(parents=True, exist_ok=True)
shutil.copy2(src / "COPYING", notice / "COPYING")

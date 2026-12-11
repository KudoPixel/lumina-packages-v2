"""Native Git; no GUI, Perl, Rust, or Python build-time runtime dependency."""
import shutil
import re
import shlex
src = fetch(RECIPE["sources"][0])
# Android's Bionic does not implement POSIX thread cancellation.
# Retain pthreads and the existing atfork signal mask protection, but omit
# cancellation-state handling only on Android where cancellation cannot occur.
run_command = src / "run-command.c"
run_text = run_command.read_text()
for old, new in (
    ("struct atfork_state {\n#ifndef NO_PTHREADS\n\tint cs;\n#endif",
     "struct atfork_state {\n#if !defined(NO_PTHREADS) && !defined(__ANDROID__)\n\tint cs;\n#endif"),
    ("\tCHECK_BUG(pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, &as->cs),\n\t\t\"disabling cancellation\");",
     "#ifndef __ANDROID__\n\tCHECK_BUG(pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, &as->cs),\n\t\t\"disabling cancellation\");\n#endif"),
    ("\tCHECK_BUG(pthread_setcancelstate(as->cs, NULL),\n\t\t\"re-enabling cancellation\");",
     "#ifndef __ANDROID__\n\tCHECK_BUG(pthread_setcancelstate(as->cs, NULL),\n\t\t\"re-enabling cancellation\");\n#endif"),
):
    if run_text.count(old) != 1:
        raise RuntimeError("Git atfork cancellation block changed")
    run_text = run_text.replace(old, new)
run_command.write_text(run_text)
env = ENV.copy()
# Lumina uses PROFILE for its target; Git uses it to enable PGO.
env.pop("PROFILE", None)
# The published libcurl is a library package, not a host curl-config tool.
# Read target metadata from the signed dependency's public header, and
# expose only that metadata to Git's host-side build queries.
curl_header = DEPS / "include/curl/curlver.h"
match = re.search(r"(?m)^#\s*define\s+LIBCURL_VERSION_NUM\s+0x([0-9a-fA-F]+)", curl_header.read_text())
curl_library = DEPS / "lib/libcurl.so"
if not match or not curl_library.is_file():
    raise RuntimeError("Missing staged libcurl library or version metadata")
curl_version = match.group(1).lower().zfill(6)
curl_config = WORK / "curl-config"
curl_cflags = "-I" + str(DEPS / "include")
curl_ldflags = "-L" + str(DEPS / "lib") + " -lcurl"
curl_config.write_text(
    "#!/bin/sh\ncase \"$1\" in\n"
    "  --vernum) printf '%s\\n' " + shlex.quote(curl_version) + " ;;\n"
    "  --cflags) printf '%s\\n' " + shlex.quote(curl_cflags) + " ;;\n"
    "  --libs) printf '%s\\n' " + shlex.quote(curl_ldflags) + " ;;\n"
    "  *) exit 1 ;;\nesac\n")
curl_config.chmod(0o755)
env["CURL_CONFIG"] = str(curl_config)
# Git uses SHELL_PATH both for installed scripts and host code generators.
# Keep the target interpreter while running generators with the host shell.
makefile = src / "Makefile"
make_text = makefile.read_text()
anchor = "\t$(QUIET_GEN)$(SHELL_PATH) "
if anchor not in make_text:
    raise RuntimeError("Git host generator anchor changed")
makefile.write_text(make_text.replace(anchor, "\t$(QUIET_GEN)$(SHELL) "))
# shared.mak also invokes the version generator with the target shell.
# A failed included-makefile remake can otherwise be hidden until version.o.
shared_make = src / "shared.mak"
shared_text = shared_make.read_text()
old = '$(SHELL_PATH) "$(1)/GIT-VERSION-GEN" "$(1)" "$(2)" "$(3)"'
if shared_text.count(old) != 1:
    raise RuntimeError("Git version generator anchor changed")
shared_make.write_text(shared_text.replace(old, '$(SHELL) "$(1)/GIT-VERSION-GEN" "$(1)" "$(2)" "$(3)"'))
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
    "template_dir=share/git-core/templates", "gitexecdir=libexec/git-core",
    "ETC_GITCONFIG=etc/gitconfig", "ETC_GITATTRIBUTES=etc/gitattributes",
    "SHELL=/bin/sh", "SHELL_PATH=/system/bin/sh",
    "PROCFS_EXECUTABLE_PATH=/proc/self/exe", "NO_GETTEXT=1", "NO_ICONV=1", "NO_EXPAT=1",
    "NO_PERL=1", "NO_PYTHON=1", "NO_TCLTK=1", "NO_RUST=1", "NO_NSEC=1",
    "NO_INSTALL_HARDLINKS=1", "INSTALL_SYMLINKS=1", "RUNTIME_PREFIX=1",
    "CSPRNG_METHOD=openssl", "DEFAULT_PAGER=cat", "DEFAULT_EDITOR=vi",
    "CURLDIR=" + str(DEPS), "OPENSSLDIR=" + str(DEPS),
    "CURL_CONFIG=" + str(curl_config),
    "CURL_CFLAGS=" + curl_cflags, "CURL_LDFLAGS=" + curl_ldflags,
    "CFLAGS=" + ENV["CFLAGS"] + " " + ENV["CPPFLAGS"],
    "LDFLAGS=" + ENV["LDFLAGS"],
]
# Fail early if host version generation fails, before compiling target objects.
run("make", *args, "GIT-VERSION-FILE", cwd=src, env=env)
if not (src / "GIT-VERSION-FILE").is_file():
    raise RuntimeError("Git version metadata was not generated")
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

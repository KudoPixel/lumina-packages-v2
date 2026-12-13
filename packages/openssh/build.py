import re
import shutil
from native import finish, port_files, target_env

src = fetch(RECIPE["sources"][0])
ports = port_files(globals())
for name, original in sorted(ports.items()):
    patch = WORK / name
    content = original.read_text().replace("__TERMUX__", "LUMINA_AUTH")
    content = content.replace('"@TERMUX_PREFIX@"', 'lumina_root')
    patch.write_text(content)
    run("patch", "-p1", "--batch", "--forward", "-i", patch, cwd=src)

def edit(path, old, new):
    target = src / path
    text = target.read_text()
    if old not in text:
        raise RuntimeError("Unexpected OpenSSH source: " + path)
    target.write_text(text.replace(old, new, 1))

shutil.copy2(RECIPE_DIR / "lumina-path.h", src / "lumina-path.h")
shutil.copy2(RECIPE_DIR / "lumina-path.c", src / "openbsd-compat/lumina-path.c")
edit("openbsd-compat/Makefile.in", "COMPAT= bsd-asprintf.o", "COMPAT= lumina-path.o bsd-asprintf.o")
edit("includes.h", '#include "entropy.h"', '#include "entropy.h"\n#include "lumina-path.h"')

# Each path is a stable array so upstream static initializers remain valid.
paths = {
    "SSHDIR": "/etc/ssh",
    "_PATH_SSH_PIDDIR": "/var/run",
    "_PATH_SSH_DAEMON_PID_FILE": "/var/run/sshd.pid",
    "_PATH_SSH_SYSTEM_HOSTFILE": "/etc/ssh/ssh_known_hosts",
    "_PATH_SSH_SYSTEM_HOSTFILE2": "/etc/ssh/ssh_known_hosts2",
    "_PATH_SERVER_CONFIG_FILE": "/etc/ssh/sshd_config",
    "_PATH_HOST_CONFIG_FILE": "/etc/ssh/ssh_config",
    "_PATH_HOST_ECDSA_KEY_FILE": "/etc/ssh/ssh_host_ecdsa_key",
    "_PATH_HOST_RSA_KEY_FILE": "/etc/ssh/ssh_host_rsa_key",
    "_PATH_HOST_ED25519_KEY_FILE": "/etc/ssh/ssh_host_ed25519_key",
    "_PATH_HOST_MLDSA44_ED25519_KEY_FILE": "/etc/ssh/ssh_host_mldsa44_ed25519_key",
    "_PATH_DH_MODULI": "/etc/ssh/moduli",
    "_PATH_SSH_PROGRAM": "/bin/ssh",
    "_PATH_SSHD_SESSION": "/libexec/sshd-session",
    "_PATH_SSHD_AUTH": "/libexec/sshd-auth",
    "_PATH_SSH_SYSTEM_RC": "/etc/ssh/sshrc",
    "_PATH_SSH_HOSTS_EQUIV": "/etc/ssh/shosts.equiv",
    "_PATH_RHOSTS_EQUIV": "/etc/hosts.equiv",
    "_PATH_SSH_ASKPASS_DEFAULT": "/libexec/ssh-askpass",
    "_PATH_SSH_KEY_SIGN": "/libexec/ssh-keysign",
    "_PATH_SSH_PKCS11_HELPER": "/libexec/ssh-pkcs11-helper",
    "_PATH_SSH_SK_HELPER": "/libexec/ssh-sk-helper",
    "_PATH_XAUTH": "/bin/xauth",
    "_PATH_UNIX_X": "/tmp/.X11-unix/X%u",
    "_PATH_SFTP_SERVER": "/libexec/sftp-server",
    "_PATH_PRIVSEP_CHROOT_DIR": "/var/empty",
    "_PATH_PASSWD_PROG": "/bin/passwd",
    "_PATH_NOLOGIN": "/etc/nologin",
    "_PATH_MAILDIR": "/var/mail",
}
decls, definitions, initializers = [], [], []
for macro, suffix in paths.items():
    var = "lumina_" + macro.lower().lstrip("_")
    decls.append("extern char " + var + "[PATH_MAX];")
    definitions.append("char " + var + "[PATH_MAX];")
    initializers.append('    join_path(' + var + ', lumina_root, "' + suffix + '");')
    header = src / ("defines.h" if macro in ("_PATH_NOLOGIN", "_PATH_MAILDIR") else "pathnames.h")
    with header.open("a") as stream:
        stream.write("\nextern char " + var + "[PATH_MAX];\n#undef " + macro + "\n#define " + macro + " " + var + "\n")
helper = src / "openbsd-compat/lumina-path.c"
content = helper.read_text().replace("static void\njoin_path", "\n".join(definitions) + "\n\nstatic void\njoin_path")
content = content.replace('    home = getenv("HOME");', "\n".join(initializers) + '\n    home = getenv("HOME");')
helper.write_text(content)
with (src / "defines.h").open("a") as stream:
    stream.write('\nextern char lumina_user_path[PATH_MAX];\n#undef _PATH_BSHELL\n#define _PATH_BSHELL "/system/bin/sh"\n#undef _PATH_STDPATH\n#define _PATH_STDPATH lumina_user_path\n')
# The daemon owns only the application UID; reject attempts to log in as
# another Android account, while preserving upstream authentication checks.
edit("auth.c", "pw = getpwnam(user);", "pw = getpwnam(user);\n\tif (pw != NULL && (pw->pw_uid != getuid() || getuid() == 0))\n\t\tpw = NULL;")
edit("sshd.c", "char *config_file_name = _PATH_SERVER_CONFIG_FILE;", "char *config_file_name = _PATH_SERVER_CONFIG_FILE;")
edit("sshd.c", "\tif (geteuid() == 0 && setgroups(0, NULL) == -1)", "\tif (geteuid() == 0)\n\t\tfatal(\"sshd requires an application UID on Android\");\n\tif (geteuid() == 0 && setgroups(0, NULL) == -1)")
edit("session.c", 'auth_info_file = xstrdup("/tmp/sshauth.XXXXXXXXXXXXXXX");',
     'xasprintf(&auth_info_file, "%s/tmp/sshauth.XXXXXXXXXXXXXXX", lumina_root);')
# A relocated path is a runtime string; quote it as one shell argument.
edit("session.c", "static void\ndo_rc_files(", r'''static char *
lumina_quote_rc_path(const char *path)
{
	char *quoted = xmalloc(strlen(path) * 4 + 3);
	char *out = quoted;

	*out++ = '\'';
	for (; *path != '\0'; path++) {
		if (*path == '\'') {
			memcpy(out, "'\\''", 4);
			out += 4;
		} else {
			*out++ = *path;
		}
	}
	*out++ = '\'';
	*out = '\0';
	return quoted;
}

static void
do_rc_files(''')
edit("session.c", 'f = popen(_PATH_BSHELL " " _PATH_SSH_SYSTEM_RC, "w");', '''char *rc_path = lumina_quote_rc_path(_PATH_SSH_SYSTEM_RC);
		xasprintf(&cmd, "%s %s", _PATH_BSHELL, rc_path);
		free(rc_path);
		f = popen(cmd, "w");''')
edit("misc.c", 'r = snprintf(s, len, "/tmp/ssh-XXXXXXXXXXXX");',
     'r = snprintf(s, len, "%s/tmp/ssh-XXXXXXXXXXXX", lumina_root);')

# Android exposes DNS queries but keeps resolver state private.
edit("openbsd-compat/getrrsetbyname.c", "#ifndef HAVE__RES_EXTERN\nstruct __res_state _res;",
     "#if !defined(__ANDROID__) && !defined(HAVE__RES_EXTERN)\nstruct __res_state _res;")
edit("openbsd-compat/getrrsetbyname.c",
     "\tstruct __res_state *_resp = _THREAD_PRIVATE(_res, _res, &_res);",
     "#ifndef __ANDROID__\n\tstruct __res_state *_resp = _THREAD_PRIVATE(_res, _res, &_res);\n#endif")
edit("openbsd-compat/getrrsetbyname.c", "\t/* initialize resolver */",
     "#ifndef __ANDROID__\n\t/* initialize resolver */")
edit("openbsd-compat/getrrsetbyname.c", "\t/* make query */",
     "#endif /* !__ANDROID__ */\n\n\t/* make query */")

env = target_env(globals())
env["CPPFLAGS"] += " -DLUMINA_AUTH -Dfd_mask=int -DBROKEN_SETRESGID -DHAVE_ATTRIBUTE__SENTINEL__=1"
env["LD"] = str(CC)
env["LIBS"] = "-landroid-glob"
logical = "/usr"
run(src / "configure", "--host=" + TRIPLE, "--build=x86_64-pc-linux-gnu",
    "--prefix=" + logical, "--sbindir=" + logical + "/bin",
    "--libexecdir=" + logical + "/libexec", "--sysconfdir=" + logical + "/etc/ssh",
    "--with-ssl-dir=" + str(DEPS), "--with-zlib=" + str(DEPS),
    "--with-pid-dir=" + logical + "/var/run", "--with-privsep-path=" + logical + "/var/empty",
    "--with-default-path=/system/bin", "--with-mantype=man",
    "--without-pam", "--without-kerberos5", "--without-ldns", "--without-libedit",
    "--disable-etc-default-login", "--disable-lastlog", "--disable-libutil",
    "--disable-pututline", "--disable-pututxline", "--disable-strip", "--disable-utmp",
    "--disable-utmpx", "--disable-wtmp", "--disable-wtmpx",
    "ac_cv_func_endgrent=yes", "ac_cv_func_fmt_scaled=no",
    "ac_cv_func_getlastlogxbyname=no", "ac_cv_func_readpassphrase=no",
    "ac_cv_func_strnvis=no", "ac_cv_header_sys_un_h=yes",
    "ac_cv_lib_crypt_crypt=no", "ac_cv_search_getrrsetbyname=no",
    "ac_cv_func_bzero=yes", "ac_cv_member_struct_passwd_pw_gecos=no",
    cwd=src, env=env)
run("make", "-j" + JOBS, cwd=src, env=env)
stage = WORK / "stage"
run("make", "install-nokeys", "DESTDIR=" + str(stage), cwd=src, env=env)
shutil.copytree(stage / logical.lstrip("/"), PREFIX, dirs_exist_ok=True, symlinks=True)
(PREFIX / "libexec/ssh-keysign").chmod(0o755)
shutil.copy2(src / "ssh_config", PREFIX / "etc/ssh/ssh_config")
shutil.copy2(RECIPE_DIR / "sshd_config", PREFIX / "etc/ssh/sshd_config")
for directory in ("var/run", "var/empty", "var/mail", "tmp"):
    (PREFIX / directory).mkdir(parents=True, exist_ok=True)
finish(globals(), src, ports)

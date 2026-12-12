"""Build a relocatable Android Z shell with built-in standard modules."""
from native import apply_patches, finish, port_files, target_env
import re
import shutil

src = fetch(RECIPE["sources"][0])
ports = port_files(globals())
apply_patches(globals(), src, ports)

def edit(path, old, new):
    file = src / path
    text = file.read_text()
    if text.count(old) != 1:
        raise RuntimeError("Unexpected Zsh source: " + path)
    file.write_text(text.replace(old, new))

edit("Src/exec.c", 'execve("/bin/sh", args, newenvp);',
     'execve("/system/bin/sh", args, newenvp);')

# Resolve installation paths from the running executable, without changing
# user startup-file lookup or requiring a fixed application identifier.
edit("Src/init.c", '#include "version.h"\n', '''#include "version.h"
#include <limits.h>

static char lumina_root[PATH_MAX];

static char *
lumina_path(const char *suffix)
{
    static char path[PATH_MAX];
    int len = snprintf(path, sizeof(path), "%s%s", lumina_root, suffix);
    if (len < 0 || (size_t)len >= sizeof(path)) {
        fputs("zsh: installation path too long\\n", stderr);
        exit(1);
    }
    return path;
}

static void
lumina_init_paths(void)
{
    ssize_t n = readlink("/proc/self/exe", lumina_root, sizeof(lumina_root) - 1);
    char *slash;
    const char *tmp;
    char temp[PATH_MAX];
    int len;
    if (n <= 0 || (size_t)n >= sizeof(lumina_root) - 1) {
        fputs("zsh: cannot resolve executable path\\n", stderr);
        exit(1);
    }
    lumina_root[n] = '\\0';
    slash = strrchr(lumina_root, '/');
    if (slash)
        *slash = '\\0';
    slash = strrchr(lumina_root, '/');
    if (!slash) {
        fputs("zsh: invalid installation path\\n", stderr);
        exit(1);
    }
    *slash = '\\0';
    setenv("TERMINFO", lumina_path("/share/terminfo"), 0);
    tmp = getenv("TMPDIR");
    if (!tmp || !*tmp)
        tmp = getenv("HOME");
    if (!tmp || !*tmp)
        tmp = lumina_root;
    len = snprintf(temp, sizeof(temp), "%s/zsh", tmp);
    if (len >= 0 && (size_t)len < sizeof(temp))
        setenv("TMPPREFIX", temp, 0);
}
''')
edit("Src/init.c", "    init_jobs(argv, environ);",
     "    lumina_init_paths();\n    init_jobs(argv, environ);")
edit("Src/init.c", "    *fpathptr++ = ztrdup(FPATH_DIR);",
     '    *fpathptr++ = ztrdup(lumina_path("/share/zsh/functions"));')
edit("Src/init.c", "    module_path = mkarray(ztrdup(MODULE_DIR));",
     '    module_path = mkarray(ztrdup(lumina_path("/lib/zsh")));')
for macro, filename in (("GLOBAL_ZSHENV", "zshenv"), ("GLOBAL_ZPROFILE", "zprofile"),
                        ("GLOBAL_ZSHRC", "zshrc"), ("GLOBAL_ZLOGIN", "zlogin")):
    edit("Src/init.c", "source(" + macro + ");",
         'source(lumina_path("/etc/' + filename + '"));')
edit("Src/init.c", '''    path[0] = ztrdup("/bin");
    path[1] = ztrdup("/usr/bin");
    path[2] = ztrdup("/usr/ucb");
    path[3] = ztrdup("/usr/local/bin");
    path[4] = NULL;''', '''    path[0] = ztrdup(lumina_path("/bin"));
    path[1] = ztrdup("/system/bin");
    path[2] = NULL;''')

env = target_env(globals())
# Supply the cross-built PCRE2 metadata to the host configure script.
config = WORK / "pcre2-config"
config.write_text('#!/bin/sh\ncase "$1" in\n'
                  '  --cflags) printf "%s\\n" "-I' + str(DEPS / "include") + '" ;;\n'
                  '  --libs8) printf "%s\\n" "-L' + str(DEPS / "lib") + ' -lpcre2-8" ;;\n'
                  '  *) exit 1 ;;\nesac\n')
config.chmod(0o755)
env.update(PCRE_CONFIG=str(config), zsh_cv_64_bit_type="long long",
           zsh_cv_64_bit_utype="unsigned long long", zsh_cv_printf_has_lld="yes",
           zsh_cv_rlim_t_is_longer="no", zsh_cv_type_rlim_t_is_unsigned="yes",
           zsh_cv_path_wtmp="no", ac_cv_header_utmp_h="no",
           ac_cv_func_getpwuid="yes", zsh_cv_cs_path="/system/bin")

logical = "/nonexistent/lumina"
run(src / "configure", "--host=" + TRIPLE, "--build=x86_64-pc-linux-gnu",
    "--prefix=" + logical, "--libdir=" + logical + "/lib",
    "--enable-etcdir=" + logical + "/etc",
    "--enable-fndir=" + logical + "/share/zsh/functions",
    "--enable-scriptdir=" + logical + "/share/zsh/scripts",
    "--enable-site-fndir=no", "--disable-function-subdirs",
    "--disable-dynamic", "--disable-gdbm", "--disable-cap",
    "--enable-pcre", "--enable-multibyte", "--enable-largefile",
    "--enable-zsh-secure-free", cwd=src, env=env)
run("make", "config.modules", cwd=src, env=env)
modules = src / "config.modules"
text = modules.read_text()
for name in ("curses", "deltochar", "files", "mapfile", "mathfunc",
             "param_private", "pcre", "regex", "socket", "stat", "system",
             "zprof", "zpty", "zselect"):
    pattern = r"(?m)^(\s*name=zsh/\S+\s+modfile=(?:\S*/)?"+ re.escape(name) + r"\.mdd\s+link=)(?:no|dynamic|static)\b"
    text, count = re.subn(pattern, r"\g<1>static", text)
    if count != 1:
        raise RuntimeError("Missing Zsh module: " + name)
modules.write_text(text)
run("make", "-j" + JOBS, cwd=src, env=env)
stage = WORK / "stage"
run("make", "install", "DESTDIR=" + str(stage), cwd=src, env=env)
shutil.copytree(stage / logical.lstrip("/"), PREFIX, symlinks=True, dirs_exist_ok=True)
versioned = PREFIX / "bin" / ("zsh-" + RECIPE["version"])
binary = PREFIX / "bin/zsh"
if not binary.is_file() or not versioned.is_file():
    raise RuntimeError("Missing installed Zsh binary")
versioned.unlink()
versioned.symlink_to("zsh")
if not (PREFIX / "share/zsh/functions/compinit").is_file():
    raise RuntimeError("Missing installed completion functions")
finish(globals(), src, ports)

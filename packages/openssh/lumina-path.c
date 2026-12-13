#include "includes.h"
#include "lumina-path.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#undef getpwuid
#undef getpwnam

char lumina_root[PATH_MAX];
char lumina_home[PATH_MAX];
char lumina_user_path[PATH_MAX];
char lumina_sshd_path[PATH_MAX];

static void
join_path(char *out, const char *prefix, const char *suffix)
{
    int n = snprintf(out, PATH_MAX, "%s%s", prefix, suffix);
    if (n < 0 || n >= PATH_MAX)
        abort();
}

static void __attribute__((constructor))
lumina_init_paths(void)
{
    ssize_t n = readlink("/proc/self/exe", lumina_root, sizeof(lumina_root) - 1);
    char *slash;
    const char *home;
    if (n <= 0 || n >= (ssize_t)sizeof(lumina_root) - 1)
        abort();
    lumina_root[n] = 0;
    slash = strrchr(lumina_root, '/');
    if (!slash) abort();
    *slash = 0;
    slash = strrchr(lumina_root, '/');
    if (!slash) abort();
    *slash = 0;
    home = getenv("HOME");
    join_path(lumina_home, home && home[0] == '/' ? home : lumina_root, "");
    join_path(lumina_user_path, lumina_root, "/bin:/system/bin");
    join_path(lumina_sshd_path, lumina_root, "/bin/sshd");
    if (!home || home[0] != '/')
        setenv("HOME", lumina_home, 1);
}

static struct passwd *
local_account(struct passwd *pw)
{
    if (pw && pw->pw_uid == getuid()) {
        pw->pw_dir = lumina_home;
        pw->pw_shell = "/system/bin/sh";
    }
    return pw;
}

struct passwd *lumina_getpwuid(uid_t uid)
{
    return local_account(getpwuid(uid));
}

struct passwd *lumina_getpwnam(const char *name)
{
    return local_account(getpwnam(name));
}

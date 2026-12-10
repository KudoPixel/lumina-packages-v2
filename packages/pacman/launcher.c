/* Resolve installation paths before invoking upstream Pacman. */
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void path(char *out, const char *root, const char *suffix) {
    if (snprintf(out, PATH_MAX, "%s/%s", root, suffix) >= PATH_MAX) {
        fputs("Lumina: installation path too long\n", stderr);
        exit(1);
    }
}
static void directory(const char *p) {
    if (mkdir(p, 0700) && errno != EEXIST) {
        perror(p);
        exit(1);
    }
}
int main(int argc, char **argv) {
    char root[PATH_MAX], exe[PATH_MAX], conf[PATH_MAX], db[PATH_MAX],
        cache[PATH_MAX], keyring[PATH_MAX], log[PATH_MAX], temp[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", root, sizeof(root)-1);
    if (n < 0 || n >= (ssize_t)sizeof(root)-1) {
        perror("Lumina: executable path");
        return 1;
    }
    root[n] = 0;
    char *name = strrchr(root, '/');
    if (!name) return 1;
    int is_conf = !strcmp(name+1, "pacman-conf");
    *name = 0;
    char *slash = strrchr(root, '/');
    if (!slash) return 1;
    *slash = 0;
    path(exe, root, is_conf ? "libexec/pacman-conf" : "libexec/pacman");
    path(conf, root, "etc/pacman.conf");
    char **args = calloc((size_t)argc + 16, sizeof(*args));
    if (!args) return 1;
    int i = 0;
    args[i++] = exe;
    args[i++] = "--config"; args[i++] = conf;
    if (is_conf) {
        args[i++] = "--rootdir"; args[i++] = root;
    } else {
        path(temp, root, "var"); directory(temp);
        path(temp, root, "var/lib"); directory(temp);
        path(db, root, "var/lib/pacman"); directory(db);
        path(temp, root, "var/cache"); directory(temp);
        path(temp, root, "var/cache/pacman"); directory(temp);
        path(cache, root, "var/cache/pacman/pkg"); directory(cache);
        path(temp, root, "etc/pacman.d"); directory(temp);
        path(keyring, root, "etc/pacman.d/gnupg"); directory(keyring);
        path(temp, root, "var/log"); directory(temp);
        path(log, root, "var/log/pacman.log");
        args[i++] = "--root"; args[i++] = root;
        args[i++] = "--dbpath"; args[i++] = db;
        args[i++] = "--cachedir"; args[i++] = cache;
        args[i++] = "--gpgdir"; args[i++] = keyring;
        args[i++] = "--logfile"; args[i++] = log;
    }
    for (int j = 1; j < argc; ++j) args[i++] = argv[j];
    execv(exe, args);
    perror(exe);
    return 1;
}

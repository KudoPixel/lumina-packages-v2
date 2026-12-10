/* Relocatable default pkg-config search paths. */
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(int argc, char **argv) {
    (void)argc;
    char root[PATH_MAX], paths[PATH_MAX * 2], exe[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", root, sizeof(root)-1);
    if (n < 0 || n >= (ssize_t)sizeof(root)-1) return 1;
    root[n] = 0;
    char *p = strrchr(root, '/');
    if (!p) return 1;
    *p = 0;
    p = strrchr(root, '/');
    if (!p) return 1;
    *p = 0;
    if (snprintf(paths, sizeof(paths), "%s/lib/pkgconfig:%s/share/pkgconfig", root, root) >= (int)sizeof(paths)) return 1;
    if (setenv("PKG_CONFIG_LIBDIR", paths, 0)) return 1;
    if (snprintf(exe, sizeof(exe), "%s/libexec/pkgconf", root) >= (int)sizeof(exe)) return 1;
    execv(exe, argv);
    perror(exe);
    return 1;
}

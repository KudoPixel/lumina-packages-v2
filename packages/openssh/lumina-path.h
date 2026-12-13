#ifndef LUMINA_SSH_PATH_H
#define LUMINA_SSH_PATH_H

#include <limits.h>
#include <pwd.h>
#include <sys/types.h>

extern char lumina_root[PATH_MAX];
extern char lumina_home[PATH_MAX];
extern char lumina_user_path[PATH_MAX];
extern char lumina_sshd_path[PATH_MAX];
struct passwd *lumina_getpwuid(uid_t uid);
struct passwd *lumina_getpwnam(const char *name);

#define getpwuid lumina_getpwuid
#define getpwnam lumina_getpwnam
#endif

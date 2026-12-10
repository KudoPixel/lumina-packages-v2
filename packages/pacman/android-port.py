#!/usr/bin/env python3
"""Android application-owned prefix support for upstream Pacman/libalpm.

The Android process keeps its actual UID. No system privileges are granted.
Changes are applied to the locked upstream source during the package build.
"""
from pathlib import Path
import re
import sys

src = Path(sys.argv[1])

def edit(relative, old, new):
    p = src / relative
    text = p.read_text()
    if text.count(old) != 1:
        raise RuntimeError("upstream source changed: " + relative)
    p.write_text(text.replace(old, new, 1))

# The native frontend allows mutations in an explicitly selected directory
# owned and writable by the calling user, rather than requiring system UID 0.
p = src / "src/pacman/pacman.c"
text = p.read_text()
anchor = "if(myuid > 0 && needs_root()) {"
if text.count(anchor) != 1:
    raise RuntimeError("upstream permission check changed")
text = "#include <sys/stat.h>\n#include <unistd.h>\n" + text
text = text.replace(anchor, """if(myuid > 0 && needs_root()) {
#ifdef __ANDROID__
        struct stat root_stat;
        if(config->rootdir && config->rootdir[0] == '/'
                && strcmp(config->rootdir, "/") != 0
                && stat(config->rootdir, &root_stat) == 0
                && S_ISDIR(root_stat.st_mode) && root_stat.st_uid == myuid
                && access(config->rootdir, W_OK | X_OK) == 0) {
            /* Application-owned installation: use the real Android UID. */
        } else
#endif
        {""", 1)
# Close the conditional immediately after the original error branch.
at = text.index("if(myuid > 0 && needs_root())")
end = text.index("cleanup(EXIT_FAILURE);", at) + len("cleanup(EXIT_FAILURE);")
text = text[:end] + "\n        }" + text[end:]
p.write_text(text)

# Archive ownership is meaningful for system installs, not private Android
# prefixes. Preserve normal mode/time and path checks.
p = src / "lib/libalpm/add.c"
text = p.read_text()
if "ARCHIVE_EXTRACT_OWNER |" not in text:
    raise RuntimeError("upstream archive flags changed")
text = "#include <unistd.h>\n" + text.replace(
    "ARCHIVE_EXTRACT_OWNER |",
    "(geteuid() == 0 ? ARCHIVE_EXTRACT_OWNER : 0) |")
p.write_text(text)

# Select the bundled OpenPGP engine through GPGME's public configuration API.
p = src / "lib/libalpm/signing.c"
text = p.read_text()
anchor = "version = gpgme_check_version(NULL);"
if text.count(anchor) != 1:
    raise RuntimeError("upstream GPGME initialization changed")
text = "#include <limits.h>\n#include <stdio.h>\n" + text.replace(anchor, """#ifdef __ANDROID__
    char gpgpath[PATH_MAX], confpath[PATH_MAX];
    if(snprintf(gpgpath, sizeof(gpgpath), "%s/bin/gpg", handle->root)
            >= (int)sizeof(gpgpath)
            || snprintf(confpath, sizeof(confpath), "%s/bin/gpgconf", handle->root)
            >= (int)sizeof(confpath)) {
        RET_ERR(handle, ALPM_ERR_GPGME, -1);
    }
    if(gpgme_set_global_flag("gpg-name", gpgpath)
            || gpgme_set_global_flag("gpgconf-name", confpath)) {
        RET_ERR(handle, ALPM_ERR_GPGME, -1);
    }
#endif
    version = gpgme_check_version(NULL);""",1)
p.write_text(text)


# libcurl uses a relocatable PEM bundle rather than an Android-specific
# hashed CA directory. Leave peer and hostname verification at curl defaults.
edit("lib/libalpm/dload.c",
     "curl_easy_reset(curl);",
     """curl_easy_reset(curl);
#ifdef __ANDROID__
    char ca_bundle[PATH_MAX];
    int ca_len = snprintf(ca_bundle, sizeof(ca_bundle),
            "%s/etc/ssl/certs/ca-certificates.crt", handle->root);
    if(ca_len >= 0 && (size_t)ca_len < sizeof(ca_bundle)) {
        curl_easy_setopt(curl, CURLOPT_CAINFO, ca_bundle);
    }
#endif""")
p = src / "lib/libalpm/dload.c"
p.write_text("#include <limits.h>\n#include <stdio.h>\n" + p.read_text())


# Bionic's faccessat rejects AT_SYMLINK_NOFOLLOW with EINVAL, even
# for ordinary readable files. Retain real permission checks using
# flags=0 on Android; keep upstream behavior on other platforms.
edit("lib/libalpm/util.c",
     "#ifdef AT_SYMLINK_NOFOLLOW",
     "#if defined(AT_SYMLINK_NOFOLLOW) && !defined(__ANDROID__)")

import shutil
from native import finish, target_env

src = fetch(RECIPE["sources"][0])
header = src / "termux-auth.h"
text = header.read_text()
text = text.replace('# define AUTH_HASH_FILE_PATH TERMUX_HOME "/.termux_authinfo"',
                    'const char *lumina_auth_hash_path(void);\n# define AUTH_HASH_FILE_PATH lumina_auth_hash_path()')
header.write_text(text)
auth = src / "termux-auth.c"
text = auth.read_text().replace('#include <errno.h>', '#include <errno.h>\n#include <limits.h>\n#include <sys/stat.h>\n#include <openssl/crypto.h>')
marker = '#include "termux-auth.h"'
text = text.replace(marker, marker + '''
const char *lumina_auth_hash_path(void) {
    static char path[PATH_MAX];
    const char *home = getenv("HOME");
    if (!home || home[0] != '/') return "";
    int n = snprintf(path, sizeof(path), "%s/.termux_authinfo", home);
    return n > 0 && (size_t)n < sizeof(path) ? path : "";
}
''')
text = text.replace('memcmp(auth_info, hashed_password, SHA_DIGEST_LENGTH)',
                    'CRYPTO_memcmp(auth_info, hashed_password, SHA_DIGEST_LENGTH)')
text = text.replace('if ((termux_auth_file = fopen(AUTH_HASH_FILE_PATH, "w")) != NULL) {',
                    'mode_t old_mask = umask(077);\n    termux_auth_file = fopen(AUTH_HASH_FILE_PATH, "w");\n    umask(old_mask);\n    if (termux_auth_file != NULL) {\n        if (fchmod(fileno(termux_auth_file), 0600) != 0) { fclose(termux_auth_file); free(hashed_password); return false; }')
auth.write_text(text)
passwd = src / "passwd.c"
text = passwd.read_text().replace('printf("Unexpectedly found directory where hashed password should be ("\n                   AUTH_HASH_FILE_PATH\n                   "), ignoring\\n");',
                                  'printf("Unexpectedly found directory where hashed password should be (%s), ignoring\\n", AUTH_HASH_FILE_PATH);')
text = text.replace('#include <unistd.h>', '#include <unistd.h>\n#include <openssl/ui.h>\n#include <openssl/crypto.h>')
old = '''    char *password;

    password = strdup(getpass(prompt));

    if (!password) {
        fprintf(stderr, "Failed to read password input.\\n");
        return NULL;
    }

    if (strlen(password) == 0) {
        fprintf(stderr, "Password cannot be empty.\\n");
        return NULL;
    }

    return password;'''
new = '''    char input[1024] = {0};
    char *password = NULL;

    if (UI_UTIL_read_pw_string(input, sizeof(input), prompt, 0) != 0) {
        fprintf(stderr, "Failed to read password input.\\n");
    } else if (input[0] == '\\0') {
        fprintf(stderr, "Password cannot be empty.\\n");
    } else {
        password = strdup(input);
        if (!password)
            fprintf(stderr, "Failed to allocate password input.\\n");
    }

    OPENSSL_cleanse(input, sizeof(input));
    return password;'''
if old not in text:
    raise RuntimeError("Unexpected termux-auth password reader")
text = text.replace(old, new, 1)
text = text.replace('if (!password_confirmation) {\n        return ret;',
                    'if (!password_confirmation) {\n        erase_ptr(password, strlen(password));\n        free(password);\n        return ret;')
passwd.write_text(text)
env = target_env(globals())
lib = PREFIX / "lib"
bin_dir = PREFIX / "bin"
inc = PREFIX / "include"
for directory in (lib, bin_dir, inc):
    directory.mkdir()
run(CC, "-O2", "-fPIC", "-shared", "-I" + str(DEPS / "include"), src / "termux-auth.c",
    "-L" + str(DEPS / "lib"), "-lcrypto", "-Wl,-soname,libtermux-auth.so",
    "-o", lib / "libtermux-auth.so", env=env)
run(CC, "-O2", "-I" + str(DEPS / "include"), src / "passwd.c",
    "-L" + str(lib), "-L" + str(DEPS / "lib"), "-ltermux-auth", "-lcrypto",
    "-o", bin_dir / "passwd", env=env)
shutil.copy2(header, inc / header.name)
finish(globals(), src)

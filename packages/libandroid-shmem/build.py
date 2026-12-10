"""Build the Android System V shared memory compatibility library."""
from native import finish, target_env

src = fetch(RECIPE["sources"][0])
source = src / "shmem.c"
text = source.read_text()

def replace_once(old, new):
    global text
    if text.count(old) != 1:
        raise RuntimeError("Unexpected shared-memory source: " + old)
    text = text.replace(old, new, 1)

replace_once('#define ASHV_KEY_SYMLINK_PATH _PATH_TMP "ashv_key_%d"\n', '')
replace_once('sprintf(symlink_path, ASHV_KEY_SYMLINK_PATH, key);', '''const char *tmp = getenv("TMPDIR");
        if (!tmp || !*tmp) tmp = "/data/local/tmp";
        int n = snprintf(symlink_path, sizeof(symlink_path), "%s/ashv_key_%d", tmp, key);
        if (n < 0 || (size_t)n >= sizeof(symlink_path)) {
            pthread_mutex_unlock(&mutex);
            errno = ENAMETOOLONG;
            return -1;
        }''')
replace_once('int path_length = readlink(symlink_path, path_buffer, sizeof(path_buffer) - 1);', '''int path_length = readlink(symlink_path, path_buffer, sizeof(path_buffer) - 1);
            if (path_length < 0 && errno != ENOENT) {
                int saved = errno;
                pthread_mutex_unlock(&mutex);
                errno = saved;
                return -1;
            }''')
replace_once('if (symlink(num_buffer, symlink_path) == 0) break;', '''if (symlink(num_buffer, symlink_path) == 0) break;
            if (errno != EEXIST) {
                int saved = errno;
                pthread_mutex_unlock(&mutex);
                errno = saved;
                return -1;
            }''')
source.write_text(text)
run("make", "-j" + JOBS, "install", "PREFIX=" + str(PREFIX),
    cwd=src, env=target_env(globals()))
finish(globals(), src)

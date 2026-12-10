import shutil
from native import port_files, finish
ports = port_files(globals())
src = WORK / "compat"
src.mkdir()
for name, file in ports.items():
    shutil.copy2(file, src / name)
# Use the caller's private temporary directory when memfd is unavailable.
source = src / "execinfo.c"
text = source.read_text()
start = text.index("static inline int __tmpfile_crate() {")
end = text.index("\nstruct StackState", start)
source.write_text(text[:start] + """static inline int __tmpfile_crate() {
  const char* tmp = getenv("TMPDIR");
  if (tmp == NULL || tmp[0] == '\\0') {
    errno = ENOENT;
    return -1;
  }
  size_t len = strlen(tmp) + sizeof("/.backtrace-XXXXXX");
  char* name = malloc(len);
  if (name == NULL) return -1;
  snprintf(name, len, "%s/.backtrace-XXXXXX", tmp);
  int fd = mkstemp(name);
  int saved_errno = errno;
  if (fd != -1) {
    unlink(name);
    fcntl(fd, F_SETFD, FD_CLOEXEC);
  }
  free(name);
  if (fd == -1) errno = saved_errno;
  return fd;
}
""" + text[end:])
(PREFIX / "include").mkdir()
(PREFIX / "lib").mkdir()
shutil.copy2(src / "execinfo.h", PREFIX / "include/execinfo.h")
run(CC, "-O2", "-fPIC", "-shared", "-I" + str(src), src / "execinfo.c",
    "-ldl", "-Wl,-soname,libandroid-execinfo.so", "-o", PREFIX / "lib/libandroid-execinfo.so")
(PREFIX / "lib/libexecinfo.so").symlink_to("libandroid-execinfo.so")
finish(globals(), src)

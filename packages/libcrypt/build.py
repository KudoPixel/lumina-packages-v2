import shutil
from native import port_files, finish
ports = port_files(globals())
src = WORK / "compat"
src.mkdir()
for name, file in ports.items():
    shutil.copy2(file, src / name)
(PREFIX / "include").mkdir()
(PREFIX / "lib").mkdir()
shutil.copy2(src / "crypt.h", PREFIX / "include/crypt.h")
run(CC, "-O2", "-fPIC", "-shared", "-I" + str(src), "-I" + str(DEPS / "include"),
    src / "crypt3.c", "-L" + str(DEPS / "lib"), "-lcrypto",
    "-Wl,-soname,libcrypt.so", "-o", PREFIX / "lib/libcrypt.so")
finish(globals(), src)

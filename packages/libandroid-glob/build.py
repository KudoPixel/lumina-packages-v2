import shutil
from native import port_files, finish
ports = port_files(globals())
src = WORK / "compat"
src.mkdir()
for name, file in ports.items():
    shutil.copy2(file, src / name)
(PREFIX / "include").mkdir()
(PREFIX / "lib").mkdir()
shutil.copy2(src / "glob.h", PREFIX / "include/glob.h")
run(CC, "-O2", "-fPIC", "-shared", "-I" + str(src), src / "glob.c",
    "-Wl,-soname,libandroid-glob.so", "-o", PREFIX / "lib/libandroid-glob.so")

finish(globals(), src)

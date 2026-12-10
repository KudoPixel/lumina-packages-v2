import shutil
from native import port_files, finish
ports = port_files(globals())
src = WORK / "compat"
src.mkdir()
for name, file in ports.items():
    shutil.copy2(file, src / name)
(PREFIX / "include").mkdir()
(PREFIX / "lib").mkdir()
shutil.copy2(src / "execinfo.h", PREFIX / "include/execinfo.h")
run(CC, "-O2", "-fPIC", "-shared", "-I" + str(src), src / "execinfo.c",
    "-Wl,-soname,libandroid-execinfo.so", "-o", PREFIX / "lib/libandroid-execinfo.so")
(PREFIX / "lib/libexecinfo.so").symlink_to("libandroid-execinfo.so")
finish(globals(), src)

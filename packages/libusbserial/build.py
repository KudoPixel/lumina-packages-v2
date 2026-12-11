import shutil
from native import finish

(PREFIX / "include").mkdir()
(PREFIX / "lib/pkgconfig").mkdir(parents=True)
shutil.copy2(RECIPE_DIR / "usbserial.h", PREFIX / "include/usbserial.h")
run(CC, "-std=c11", "-D_GNU_SOURCE", "-O2", "-fPIC", "-Wall", "-Wextra", "-Werror",
    "-I" + str(DEPS / "include"), "-shared", RECIPE_DIR / "usbserial.c",
    "-L" + str(DEPS / "lib"), "-lusb-1.0", "-Wl,--no-undefined",
    "-Wl,-soname,libusbserial.so.1", "-o", PREFIX / "lib/libusbserial.so.1")
(PREFIX / "lib/libusbserial.so").symlink_to("libusbserial.so.1")
(PREFIX / "lib/pkgconfig/libusbserial.pc").write_text(
    "prefix=${pcfiledir}/../..\nlibdir=${prefix}/lib\nincludedir=${prefix}/include\n"
    "Name: libusbserial\nDescription: USB serial transport\nVersion: " + RECIPE["version"] +
    "\nLibs: -L${libdir} -lusbserial\nCflags: -I${includedir}\n")
finish(globals(), RECIPE_DIR)

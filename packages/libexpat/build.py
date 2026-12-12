import re
import shutil
import subprocess
src = fetch(RECIPE["sources"][0])
autotools(src, "--without-xmlwf", "--without-docbook")
payload = WORK / "payload"
shutil.copytree(PREFIX, payload, symlinks=True)
for p in payload.rglob("*"):
    if p.is_symlink() or not p.is_file():
        continue
    if p.suffix == ".pc":
        p.write_text(p.read_text().replace(str(PREFIX), "\u0024{pcfiledir}/../.."))
    elif p.suffix == ".la":
        p.unlink()
    else:
        with p.open("rb") as f:
            elf = f.read(4) == b"\x7fELF"
        if elf:
            run(TOOL / "bin/llvm-strip", "--strip-unneeded", p)
            run("patchelf", "--set-rpath", "$ORIGIN" if p.parent == payload / "lib" else "$ORIGIN/../lib", p)
# Export the installed Android library identity in the CMake package.
library = (payload / "lib/libexpat.so").resolve(strict=True)
if library.parent != payload / "lib":
    raise RuntimeError("Expat library is outside its installation directory")
dynamic = subprocess.check_output([str(TOOL / "bin/llvm-readelf"), "-d", str(library)], text=True)
soname = re.search(r"\(SONAME\).*?\[([^\]]+)\]", dynamic)
if not soname or not (payload / "lib" / soname.group(1)).is_file():
    raise RuntimeError("Missing installed Expat SONAME")
config_dir = payload / "lib/cmake" / ("expat-" + RECIPE["version"])
config = config_dir / "expat-noconfig.cmake"
content = config.read_text()
content, locations = re.subn(r'(/lib/)libexpat\.so(?:\.\d+)*"', lambda match: match.group(1) + library.name + '"', content)
content, sonames = re.subn(r'(IMPORTED_SONAME_NOCONFIG ")libexpat\.so(?:\.\d+)*"', lambda match: match.group(1) + soname.group(1) + '"', content)
if locations != 2 or sonames != 1:
    raise RuntimeError("Unexpected Expat CMake export")
config.write_text(content)

check = WORK / "cmake-export-check"
check.mkdir()
(check / "CMakeLists.txt").write_text(
    'cmake_minimum_required(VERSION 3.15)\n'
    'project(expat_export NONE)\n'
    'find_package(expat CONFIG REQUIRED NO_DEFAULT_PATH PATHS "${EXPAT_CONFIG_DIR}")\n'
    'get_target_property(location expat::expat IMPORTED_LOCATION_NOCONFIG)\n'
    'if(NOT EXISTS "${location}")\n'
    '  message(FATAL_ERROR "Invalid Expat imported location: ${location}")\n'
    'endif()\n')
run("cmake", "-S", check, "-B", WORK / "cmake-export-build",
    "-DEXPAT_CONFIG_DIR=" + str(config_dir))

notice = payload / "share/licenses" / RECIPE["name"]
notice.mkdir(parents=True, exist_ok=True)
for p in src.iterdir():
    if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING", "COPYRIGHT")):
        shutil.copy2(p, notice / p.name)

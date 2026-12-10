import shutil
src = fetch(RECIPE["sources"][0])
p = src / "src/subprocess-posix.cc"
text = p.read_text()
if '"/bin/sh"' not in text:
    raise RuntimeError("upstream ninja shell default changed")
p.write_text(text.replace('"/bin/sh"', '"/system/bin/sh"'))
cmake(src, "-DBUILD_TESTING=OFF", "-DANDROID_STL=c++_shared")
dest = WORK / "payload"
(dest / "bin").mkdir(parents=True)
shutil.copy2(PREFIX / "bin/ninja", dest / "bin/ninja")
run(TOOL / "bin/llvm-strip", "--strip-unneeded", dest / "bin/ninja")
run("patchelf", "--set-rpath", "$ORIGIN/../lib", dest / "bin/ninja")
notice = dest / "share/licenses/ninja"
notice.mkdir(parents=True)
shutil.copy2(src / "COPYING", notice / "COPYING")

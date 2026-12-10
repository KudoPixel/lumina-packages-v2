import shutil
src = fetch(RECIPE["sources"][0])
p = src / "src/job.c"
text = p.read_text()
if 'default_shell = "/bin/sh"' not in text:
    raise RuntimeError("upstream make shell default changed")
p.write_text(text.replace('default_shell = "/bin/sh"', 'default_shell = "/system/bin/sh"'))
autotools(src, "--without-guile", "ac_cv_lib_elf_elf_begin=no", "am_cv_func_iconv=no")
dest = WORK / "payload"
(dest / "bin").mkdir(parents=True)
shutil.copy2(PREFIX / "bin/make", dest / "bin/make")
run(TOOL / "bin/llvm-strip", "--strip-unneeded", dest / "bin/make")
notice = dest / "share/licenses/make"
notice.mkdir(parents=True)
shutil.copy2(src / "COPYING", notice / "COPYING")

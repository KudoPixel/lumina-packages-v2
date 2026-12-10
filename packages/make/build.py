import shutil
src = fetch(RECIPE["sources"][0])
p = src / "src/job.c"
text = p.read_text()
if 'default_shell = "/bin/sh"' not in text:
    raise RuntimeError("upstream make shell default changed")
text = text.replace('default_shell = "/bin/sh"', 'default_shell = "/system/bin/sh"')
# Bionic does not provide the POSIX _CS_PATH selector. Use Android's
# normal system executable directories only when no PATH was supplied.
old = """        size_t l = confstr (_CS_PATH, NULL, 0);
        if (l)
          {
            char *dp = alloca (l);
            confstr (_CS_PATH, dp, l);
            p = dp;
          }"""
if old not in text:
    raise RuntimeError("upstream make default PATH logic changed")
text = text.replace(old, """#if defined (__ANDROID__)
        p = "/system/bin:/system/xbin";
#else
""" + old + """
#endif""")
p.write_text(text)
autotools(src, "--without-guile", "ac_cv_lib_elf_elf_begin=no", "am_cv_func_iconv=no")
dest = WORK / "payload"
(dest / "bin").mkdir(parents=True)
shutil.copy2(PREFIX / "bin/make", dest / "bin/make")
run(TOOL / "bin/llvm-strip", "--strip-unneeded", dest / "bin/make")
notice = dest / "share/licenses/make"
notice.mkdir(parents=True)
shutil.copy2(src / "COPYING", notice / "COPYING")

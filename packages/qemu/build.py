"""Cross-build and split native QEMU emulators and tools."""
from native import apply_patches, port_files, target_env
import os
import shutil
import subprocess
from recipes import outputs

# The EDK2 Unix host emulator uses this XQuartz include link. The
# packaged firmware is supplied by QEMU in pc-bios.
src = fetch(RECIPE["sources"][0], omit_symlinks=(
    ("qemu-" + RECIPE["version"] + "/roms/edk2/EmulatorPkg/Unix/Host/X11IncludeHack",
     "/opt/X11/include"),
))
cache = WORK / "downloads" / ("port-" + RECIPE["port"]["revision"])
(cache / "setjmp-aarch64").mkdir(parents=True, exist_ok=True)
ports = port_files(globals())
apply_patches(globals(), src, ports)

def edit(relative, old, new):
    path = src / relative
    text = path.read_text()
    if text.count(old) != 1:
        raise RuntimeError("Unexpected QEMU source: " + relative + ": " + old)
    path.write_text(text.replace(old, new))

# Android API 28 already supplies System V IPC and setdomainname in libc.
# Use Bionic's semid64_ds layout and semun instead of legacy syscall shims.
edit("linux-user/syscall.c", "#include <linux/sem.h>", "#include <sys/sem.h>\n#include <linux/mqueue.h>")
edit("linux-user/syscall.c", "#ifdef __NR_msgctl\n_syscall3(int, msgctl, int, msqid, int, cmd, struct msqid_ds *, buf)\n#else\nstatic int\nmsgctl (int msqid, int cmd, struct msqid_ds *buf)\n{\n    return syscall (__NR_ipc, IPCOP_msgctl, msqid, cmd | 0x100, 0, buf);\n}\n#endif\n\n#ifdef __NR_semget\n_syscall3(int, semget, key_t, key, int, nsems, int, semflg)\n#else\nstatic int\nsemget (key_t key, int nsems, int semflg)\n{\n    return syscall (__NR_ipc, IPCOP_semget, key, nsems, semflg, NULL);\n}\n#endif\n\n_syscall2(int, setdomainname, const char *, name, size_t, len)\n#ifdef __NR_msgget\n_syscall2(int, msgget, key_t, key, int, msgflg)\n#else\nstatic int\nmsgget (key_t key, int msgflg)\n{\n    return syscall(__NR_ipc, 5, IPCOP_msgget, key, msgflg, 0, NULL);\n}\n#endif\n\n", "")
edit("linux-user/syscall.c", "#define semid_ds __kernel_legacy_semid_ds\n\n", "")
edit("linux-user/syscall.c", "union semun {\n\tint val;\n\tstruct semid_ds *buf;\n\tunsigned short *array;\n\tstruct seminfo *__buf;\n};\n\n", "")
edit("linux-user/syscall.c", "#ifdef __NR_semctl\n_syscall4(int, semctl, int, semid, int, semnum, int, cmd, union semun, arg4)\n#else\nstatic int semctl(int semid, int semnum, int cmd, union semun arg4)\n{\n    return syscall(__NR_ipc, IPCOP_semctl, semid, semnum, cmd | 0x100,\n          arg4.__buf);\n}\n#endif\n\n", "")
edit("linux-user/syscall.c", "#if defined(TARGET_NR_mq_open) && defined(__NR_mq_open)\n#include <linux/mqueue.h>\n", "#if defined(TARGET_NR_mq_open) && defined(__NR_mq_open)\n")

# Android's application-private temporary directory is selected at runtime.
edit("linux-user/syscall.c", 'tmpdir = "/tmp";', 'tmpdir = g_get_tmp_dir();')
edit("block.c", 'tmpdir = "/var/tmp";', 'tmpdir = g_get_tmp_dir();')
edit("migration/channel.c", 'g_strdup("/bin/sh")', 'g_strdup("/system/bin/sh")')
# Bionic has no POSIX shm_open/shm_unlink. QEMU needs anonymous shared
# file descriptors, so use a private temporary file and unlink immediately.
edit("util/oslib-posix.c", 'fd = shm_open(shm_name->str, oflag, mode);', '''
    {
        g_autofree char *name = g_build_filename(g_get_tmp_dir(),
                                                "qemu-shm-XXXXXX", NULL);
        fd = g_mkstemp_full(name, oflag | O_CLOEXEC, mode);
        if (fd >= 0 && unlink(name) < 0) {
            int saved = errno;
            close(fd);
            errno = saved;
            fd = -1;
        }
    }''')
edit("util/oslib-posix.c", 'shm_unlink(shm_name->str);', '/* The backing file is already unlinked. */')

# Realtime functions are part of Bionic; POSIX shared memory is handled above.
edit("meson.build", '''rt = not_found
if host_os != 'windows'
  have_shm_open = cc.has_function('shm_open')
  if not have_shm_open
    rt = cc.find_library('rt', required: true)
  endif
endif''', '''rt = not_found
if cc.get_define('__ANDROID__') != ''
  # Bionic provides the realtime APIs in libc. Shared memory allocation
  # uses QEMU's private temporary-file implementation on Android.
  rt = declare_dependency()
elif host_os != 'windows'
  have_shm_open = cc.has_function('shm_open')
  if not have_shm_open
    rt = cc.find_library('rt', required: true)
  endif
endif''')

# Resolve the resolver configuration relative to the same installation
# root as the upstream firmware and data paths.
edit("system/vl.c", '    qemu_init_exec_dir(argv[0]);', '''    qemu_init_exec_dir(argv[0]);
    {
        g_autofree char *resolv = get_relocated_path(CONFIG_PREFIX "/etc/resolv.conf");
        if (g_file_test(resolv, G_FILE_TEST_IS_REGULAR))
            g_setenv("LUMINA_RESOLV_CONF", resolv, FALSE);
    }
    {
        g_autofree char *terminfo = get_relocated_path(CONFIG_PREFIX "/share/terminfo");
        if (g_file_test(terminfo, G_FILE_TEST_IS_DIR))
            g_setenv("TERMINFO", terminfo, FALSE);
    }''')

# These firmware images are for guest targets outside this build. Keep
# the selected machines' original firmware unmodified.
bios = src / "pc-bios/meson.build"
text = bios.read_text()
for name in ("openbios-sparc32", "openbios-sparc64", "openbios-ppc",
             "palcode-clipper", "hppa-firmware.img", "hppa-firmware64.img",
             "s390-ccw.img", "slof.bin", "skiboot.lid", "pnv-pnor.bin",
             "u-boot.e500", "u-boot-sam460.bin", "qemu_vga.ndrv",
             "vof.bin", "vof-nvram.bin", "QEMU,tcx.bin", "QEMU,cgthree.bin"):
    text = text.replace("  '" + name + "',\n", "")
bios.write_text(text)

env = target_env(globals())
env.pop("PYTHONPATH", None)
env["CFLAGS"] += " " + env["CPPFLAGS"]
env["CXXFLAGS"] += " " + env["CPPFLAGS"]
env["LDFLAGS"] += " -landroid-shmem -llog"
env["AS"] = str(CC) + " -c -x assembler"
for key, executable in (("NM", "llvm-nm"),
                        ("OBJCOPY", "llvm-objcopy"), ("READELF", "llvm-readelf"),
                        ("LD", "ld.lld")):
    env[key] = str(TOOL / "bin" / executable)
if PROFILE["arch"] == "aarch64":
    compat = WORK / "setjmp"
    (compat / "private").mkdir(parents=True)
    for name, path in ports.items():
        if name.startswith("setjmp-aarch64/"):
            relative = path.name.replace("private-", "private/", 1)
            shutil.copy2(path, compat / relative)
    run(CC, "-O2", "-fPIC", "-I" + str(compat), "-c", compat / "setjmp.S",
        "-o", compat / "setjmp.o", env=env)
    run(TOOL / "bin/llvm-ar", "rcs", compat / "libandroid-setjmp.a", compat / "setjmp.o")
    env["LDFLAGS"] += " -L" + str(compat) + " -l:libandroid-setjmp.a"

build = WORK / "build"
build.mkdir()
logical = "/nonexistent/lumina"
targets = [g + "-" + mode for g in RECIPE["guest_targets"]
           for mode in ("softmmu", "linux-user")]
run(src / "configure", "--prefix=" + logical, "--libdir=lib",
    "--cross-prefix=" + TRIPLE + "-", "--host-cc=gcc",
    "--cc=" + env["CC"], "--cxx=" + env["CXX"], "--objcc=" + env["CC"],
    "--python=/usr/bin/python3", "--disable-download", "--disable-containers",
    "--target-list=" + ",".join(targets), "--without-default-features",
    "--enable-tcg", "--enable-kvm", "--enable-tools", "--disable-rust",
    "--disable-docs", "--disable-guest-agent", "--disable-plugins",
    "--enable-relocatable", "--enable-fdt=system", "--enable-pixman",
    "--enable-slirp", "--enable-vnc", "--enable-png", "--enable-curses",
    "--enable-iconv", "--enable-gcrypt", "--enable-curl", "--enable-bzip2",
    "--enable-zstd", "--enable-qcow1", "--enable-vdi", "--enable-vhdx",
    "--enable-vmdk", "--enable-vpc", "--enable-qed", "--enable-bochs",
    "--enable-cloop", "--enable-dmg", "--enable-parallels", "--enable-vvfat",
    "--disable-virtfs", "--disable-vhost-user", "--disable-vhost-kernel",
    "--disable-libvduse", "--disable-vduse-blk-export",
    "--enable-trace-backends=nop", "--audio-drv-list=",
    "--disable-werror", cwd=build, env=env)
run("make", "-j" + JOBS, cwd=build, env=env)
stage = WORK / "stage"
run("make", "install", "DESTDIR=" + str(stage), cwd=build, env=env)
installed = stage / logical.lstrip("/")

# Each guest executable owns its package. Shared firmware is independent
# of host executables, and is never stripped or rewritten.
roots = {name: WORK / "outputs" / name for name in outputs(RECIPE)}
def executable(name, package):
    source = installed / "bin" / name
    if not source.is_file():
        raise RuntimeError("Missing QEMU executable: " + name)
    dest = roots[package] / "bin" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    run(TOOL / "bin/llvm-strip", "--strip-unneeded", dest)
    run("patchelf", "--set-rpath", "$ORIGIN/../lib", dest)

for guest in RECIPE["guest_targets"]:
    executable("qemu-" + guest, "qemu-user-" + guest)
    executable("qemu-system-" + guest, "qemu-system-" + guest)
for name in ("qemu-img", "qemu-io", "qemu-nbd", "qemu-storage-daemon", "qemu-edid"):
    executable(name, "qemu-utils")
data = roots["qemu-common"] / "share/qemu"
shutil.copytree(installed / "share/qemu", data, symlinks=True)
for name in ("bios-256k.bin", "opensbi-riscv64-generic-fw_dynamic.bin",
             "opensbi-riscv32-generic-fw_dynamic.bin", "edk2-aarch64-code.fd"):
    if not (data / name).is_file():
        raise RuntimeError("Missing QEMU firmware: " + name)
for name, root in roots.items():
    notice = root / "share/licenses" / name
    notice.mkdir(parents=True)
    for file in src.iterdir():
        if file.is_file() and file.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")):
            shutil.copy2(file, notice / file.name)
    if name == "qemu-common":
        for file in (src / "pc-bios").glob("*license*"):
            if file.is_file():
                shutil.copy2(file, notice / file.name)
    shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

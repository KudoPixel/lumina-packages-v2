"""Meson cross-build support for native Android recipes."""
import shlex
import sys
from native import target_env, host_env

def cross_setup(g, src, *options, meson=None):
    env = target_env(g)
    # Host-side generators must use native compilers and native Python.
    env.pop("PYTHONPATH", None)
    for key in ("CC", "CXX", "AR", "RANLIB", "STRIP"):
        env.pop(key, None)
    def args(value):
        return repr(shlex.split(value))
    cross = g["WORK"] / "android.cross"
    cross.write_text(
        "[binaries]\n"
        "c = " + args(g["ENV"]["CC"]) + "\n"
        "cpp = " + args(g["ENV"]["CXX"]) + "\n"
        "ar = " + repr(g["ENV"]["AR"]) + "\n"
        "strip = " + repr(g["ENV"]["STRIP"]) + "\n"
        "pkg-config = '/usr/bin/pkg-config'\n"
        "[host_machine]\n"
        "system = 'android'\n"
        "cpu_family = " + repr(g["PROFILE"]["meson_cpu"]) + "\n"
        "cpu = " + repr(g["PROFILE"]["meson_cpu"]) + "\n"
        "endian = 'little'\n"
        "[properties]\n"
        "needs_exe_wrapper = true\n"
        "pkg_config_libdir = " + repr(g["ENV"]["PKG_CONFIG_LIBDIR"].split(":")) + "\n"
        "[built-in options]\n"
        "c_args = " + args(env["CFLAGS"] + " " + env["CPPFLAGS"]) + "\n"
        "cpp_args = " + args(env["CFLAGS"] + " " + env["CPPFLAGS"]) + "\n"
        "c_link_args = " + args(env["LDFLAGS"]) + "\n"
        "cpp_link_args = " + args(env["LDFLAGS"]) + "\n")
    # Target flags are contained in the cross file, not native tool invocations.
    env = host_env()
    env.pop("PROFILE", None)
    build = g["WORK"] / "meson"
    command = meson or "meson"
    g["run"](command, "setup", build, src, "--cross-file", cross,
             "--prefix", g["PREFIX"], "--libdir", "lib", "--buildtype=release",
             "--wrap-mode=nodownload", "-Ddefault_library=shared", *options, env=env)
    g["run"](command, "compile", "-C", build, "-j", g["JOBS"], env=env)
    g["run"](command, "install", "-C", build, "--no-rebuild", env=env)

import shutil
import json
import sys
src = fetch(RECIPE["sources"][0])
from native import port_files, finish, target_env, host_env
ports = port_files(globals())
for name, path in sorted(ports.items()):
    patch = WORK / name
    data = path.read_text().replace("@TERMUX_PREFIX@/bin/sh", "/system/bin/sh").replace("@TERMUX_PREFIX@/tmp", "/data/local/tmp").replace("@TERMUX_PREFIX@", "/system")
    patch.write_text(data)
    run("patch", "-p1", "--batch", "--forward", "-i", patch, cwd=src)

# Use Android's native auxiliary vector for ARM CPU feature detection.
cpu = src / "deps/zlib/cpu_features.c"
text = cpu.read_text()
old = "#if defined(ARMV8_OS_ANDROID)\\n#include <cpu-features.h>".replace("\\n", "\n")
new = "#if defined(ARMV8_OS_ANDROID) && defined(__aarch64__)\n#include <asm/hwcap.h>\n#include <sys/auxv.h>\n#elif defined(ARMV8_OS_ANDROID)\n#include <cpu-features.h>"
if PROFILE["arch"] == "armv7h":
    new = "#if defined(ARMV8_OS_ANDROID)\n#include <asm/hwcap.h>\n#include <sys/auxv.h>"
if text.count(old) != 1:
    raise RuntimeError("Unexpected zlib CPU feature include")
text = text.replace(old, new)
old = """    uint64_t features = android_getCpuFeatures();
    arm_cpu_enable_crc32 = !!(features & ANDROID_CPU_ARM64_FEATURE_CRC32);
    arm_cpu_enable_pmull = !!(features & ANDROID_CPU_ARM64_FEATURE_PMULL);"""
new = """    unsigned long features = getauxval(AT_HWCAP);
    arm_cpu_enable_crc32 = !!(features & HWCAP_CRC32);
    arm_cpu_enable_pmull = !!(features & HWCAP_PMULL);"""
if text.count(old) != 1:
    raise RuntimeError("Unexpected zlib AArch64 CPU feature detection")
text = text.replace(old, new)
if PROFILE["arch"] == "armv7h":
    old = """    uint64_t features = android_getCpuFeatures();
    arm_cpu_enable_crc32 = !!(features & ANDROID_CPU_ARM_FEATURE_CRC32);
    arm_cpu_enable_pmull = !!(features & ANDROID_CPU_ARM_FEATURE_PMULL);"""
    new = """    unsigned long features = getauxval(AT_HWCAP2);
    arm_cpu_enable_crc32 = !!(features & HWCAP2_CRC32);
    arm_cpu_enable_pmull = !!(features & HWCAP2_PMULL);"""
    if text.count(old) != 1:
        raise RuntimeError("Unexpected zlib ARM CPU feature detection")
    text = text.replace(old, new)
cpu.write_text(text)
# Select OpenSSL's generated ELF configurations for the Android target.
for config in (src / "deps/openssl").glob("openssl*.gypi"):
    text = config.read_text()
    original = text
    text = text.replace('target_arch=="arm64" and OS in "linux openharmony"',
                        'target_arch=="arm64" and OS in ("linux", "openharmony", "android")')
    text = text.replace('target_arch=="arm64" and OS in ("linux", "openharmony")',
                        'target_arch=="arm64" and OS in ("linux", "openharmony", "android")')
    text = text.replace('target_arch=="arm64" and OS=="linux"',
                        'target_arch=="arm64" and OS in ("linux", "android")')
    if PROFILE["arch"] == "x86_64":
        text = text.replace('target_arch=="x64" and OS=="linux"',
                            'target_arch=="x64" and OS in ("linux", "android")')
    elif PROFILE["arch"] == "armv7h":
        text = text.replace('target_arch=="arm" and OS=="linux"',
                            'target_arch=="arm" and OS in ("linux", "android")')
    if text != original:
        config.write_text(text)
if PROFILE["arch"] in ("x86_64", "armv7h"):
    # Keep generated public and internal OpenSSL headers on the same ABI.
    old = "#if defined(__linux) && !defined(__ANDROID__)"
    arch_macro = "__arm__" if PROFILE["arch"] == "armv7h" else "__x86_64__"
    new = f"#if defined(__linux) && (!defined(__ANDROID__) || defined({arch_macro}))"
    selectors = set()
    for config in sorted((src / "deps/openssl/config").glob("*.h")):
        text = config.read_text()
        if old in text:
            text = text.replace(old, new)
            if PROFILE["arch"] == "armv7h":
                text = text.replace(
                    "#elif defined(OPENSSL_LINUX) && defined(__ILP32__)",
                    "#elif defined(OPENSSL_LINUX) && defined(__x86_64__) && defined(__ILP32__)")
            config.write_text(text)
            selectors.add(config.name)
    required = {"configuration_asm.h", "configuration_no-asm.h",
                "bn_conf_asm.h", "bn_conf_no-asm.h"}
    if not required <= selectors:
        raise RuntimeError("Missing OpenSSL architecture selectors: " +
                           ", ".join(sorted(required - selectors)))
for name in ("openssl_asm.gypi", "openssl_asm_avx2.gypi"):
    if '"android"' not in (src / "deps/openssl" / name).read_text():
        raise RuntimeError("Missing Android OpenSSL architecture mapping: " + name)
env = target_env(globals())
env.update(CC=ENV["CC"], CXX=ENV["CXX"], CC_host="/usr/bin/clang", CXX_host="/usr/bin/clang++",
           LINK_host="/usr/bin/clang++", AR_host="/usr/bin/ar", GYP_DEFINES="host_os=linux",
           CC_target=ENV["CC"], CXX_target=ENV["CXX"], AR_target=ENV["AR"], LINK_target=str(CXX))
if PROFILE["arch"] == "armv7h":
    for key in ("CC_host", "CXX_host", "LINK_host"):
        env[key] += " -m32"
if shutil.which("ccache") and env.get("CCACHE_DIR"):
    for key in ("CC_host", "CXX_host"):
        env[key] = "ccache " + env[key]
# Node's bundled dependencies isolate the native code generators from target libraries.
for key in ("CPPFLAGS", "LDFLAGS", "CFLAGS", "CXXFLAGS"):
    env.pop(key, None)
env["LDFLAGS"] = "-Wl,--no-undefined"
arm_options = ["--with-arm-float-abi=softfp", "--with-arm-fpu=vfpv3-d16"] if PROFILE["arch"] == "armv7h" else []
run(sys.executable, "configure", "--prefix=" + str(PREFIX), "--dest-cpu=" + PROFILE["node_cpu"],
    "--dest-os=android", "--cross-compiling", "--without-npm", "--with-intl=small-icu",
    "--openssl-use-def-ca-store", "--ninja", *arm_options, cwd=src, env=env)
run("ninja", "-C", "out/Release", "-j", JOBS, "node", cwd=src, env=env)
run(sys.executable, "tools/install.py", "install", "--dest-dir=", "--prefix=" + str(PREFIX),
    "--build-dir=out/Release/", cwd=src, env=env)
finish(globals(), src)
root = WORK / "outputs"
(root).mkdir()
(WORK / "payload").rename(root / "nodejs")
npm = root / "npm"
module = npm / "lib/node_modules/npm"
module.parent.mkdir(parents=True)
shutil.copytree(src / "deps/npm", module, symlinks=True)
if json.loads((module / "package.json").read_text())["version"] != RECIPE["outputs"][1]["version"]:
    raise RuntimeError("Bundled npm version mismatch")
(npm / "bin").mkdir()
for name in ("npm", "npx"):
    script = npm / "bin" / name
    script.write_text('#!/system/bin/sh\nexec "$(dirname "$0")/node" "$(dirname "$0")/../lib/node_modules/npm/bin/${0##*/}-cli.js" "$@"\n'.replace("${0##*/}", name))
    script.chmod(0o755)
notice = npm / "share/licenses/npm"
notice.mkdir(parents=True)
shutil.copy2(module / "LICENSE", notice / "LICENSE")

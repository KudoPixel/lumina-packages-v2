"""Build Gradle's version-matched JNI libraries for Android OpenJDK."""
import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile

from native import host_env, target_env


def pinned_port_files(g):
    """Read verified Git blobs directly from the pinned upstream commit."""
    spec = g["RECIPE"]["port"]
    work = g["WORK"] / "jansi-git"
    work.mkdir()
    env = host_env()
    run = g["run"]
    run("git", "init", "--quiet", work, env=env)
    run("git", "-C", work, "fetch", "--quiet", "--depth=1", "--no-tags",
        "https://github.com/" + spec["repository"] + ".git", spec["revision"], env=env)
    revision = subprocess.check_output(
        ["git", "-C", str(work), "rev-parse", "FETCH_HEAD"],
        text=True, env=env).strip()
    if revision != spec["revision"]:
        raise RuntimeError("Unexpected Jansi source revision")
    result = {}
    for name, expected in sorted(spec["files"].items()):
        object_name = revision + ":" + spec["directory"] + "/" + name
        data = subprocess.check_output(
            ["git", "-C", str(work), "cat-file", "blob", object_name], env=env)
        actual = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        if actual != expected:
            raise RuntimeError("Port input checksum mismatch: " + name)
        path = g["WORK"] / "jansi-source" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        result[name] = path
    return result


def replace_source(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise RuntimeError("Unexpected source layout: " + str(path))
    path.write_text(text.replace(old, new, 1))


def jar_at(home, filename):
    matches = list((home / "lib").rglob(filename))
    if len(matches) != 1:
        raise RuntimeError("Expected one bundled JAR: " + filename)
    return matches[0]


def constant(jdk, jar, cls, name):
    output = subprocess.check_output(
        [str(jdk / "bin/javap"), "-classpath", str(jar), "-constants", cls],
        text=True, env=host_env())
    match = re.search(r"\b" + re.escape(name) + r'\s*=\s*"([^"]+)";', output)
    if not match:
        raise RuntimeError("Missing JNI version constant: " + cls + "." + name)
    return match.group(1)


def update_jar(path, replacements, remove=()):
    """Replace resources/classes without duplicate ZIP entries."""
    temporary = path.with_suffix(".jar.tmp")
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(
            temporary, "w", compression=zipfile.ZIP_DEFLATED) as output:
        names = set()
        for item in source.infolist():
            name = item.filename
            if name in names:
                raise RuntimeError("Duplicate JAR entry: " + name)
            names.add(name)
            if name in replacements or name in remove:
                continue
            # The rebuilt distribution is authenticated by the package signature.
            # An upstream JAR signature does not cover modified entries.
            if re.fullmatch(r"META-INF/[^/]+\.(SF|RSA|DSA|EC)", name, re.I):
                continue
            output.writestr(item, source.read(item))
        for name, file in sorted(replacements.items()):
            output.write(file, name)
    temporary.replace(path)


def version_header(path, macro, version):
    if not re.fullmatch(r"[A-Za-z0-9._+-]+", version):
        raise RuntimeError("Invalid JNI version")
    path.write_text('#pragma once\n#define ' + macro + ' "' + version + '"\n')


def build_native(g, home, ports):
    run, work, recipe = g["run"], g["WORK"], g["RECIPE"]
    arch = g["PROFILE"]["arch"]
    platform, events_arch, jna_arch = {
        "aarch64": ("aarch64", "aarch64-linux-gnu", "aarch64"),
        "x86_64": ("amd64", "x86_64-linux-gnu", "x86-64"),
    }[arch]
    cache_id = "lumina-android-" + recipe["version"] + "-" + str(recipe["pkgrel"])
    jdk = Path(shutil.which("javac")).resolve().parent.parent
    java_env = host_env()
    env = target_env(g)
    classpath = os.pathsep.join((str(home / "lib/*"), str(home / "lib/plugins/*")))
    jni = ["-I" + str(jdk / "include"), "-I" + str(jdk / "include/linux")]
    cflags = shlex.split(env["CFLAGS"]) + shlex.split(env["CPPFLAGS"])
    ldflags = shlex.split(env["LDFLAGS"])
    deps = g["DEPS"]
    output = work / "gradle-native"
    output.mkdir()

    def headers(name, sources, cp=classpath):
        directory = output / name
        classes = directory / "classes"
        includes = directory / "headers"
        classes.mkdir(parents=True)
        includes.mkdir()
        run(jdk / "bin/javac", "-encoding", "UTF-8", "-classpath", cp,
            "-sourcepath", "", "-d", classes, "-h", includes, *sources, env=java_env)
        return classes, includes

    def compile_library(name, sources, compiler, includes=(), flags=(), libraries=()):
        target = output / name
        run(compiler, *cflags, *jni, "-shared", "-fPIC", *flags,
            *["-I" + str(path) for path in includes], *sources, *ldflags,
            "-Wl,--no-undefined", "-Wl,-soname," + name,
            "-Wl,-z,max-page-size=16384", *libraries, "-o", target, env=env)
        run(g["TOOL"] / "bin/llvm-strip", "--strip-unneeded", target)
        # These objects live inside JARs, so check the ABI before embedding.
        info = subprocess.check_output(
            [str(g["TOOL"] / "bin/llvm-readelf"), "-h", "-d", str(target)],
            text=True, env=java_env)
        if ("ELF64" not in info or g["PROFILE"]["elf_machine"] not in info
                or re.search(r"\[(?:libc\.so\.6|libstdc\+\+\.so\.6|libpthread\.so\.0|libdl\.so\.2|libm\.so\.6)\]", info)):
            raise RuntimeError("Non-Android native library: " + name)
        return target

    # Gradle native-platform: use the exact API compiled into the distribution.
    specs = {spec["name"]: spec for spec in recipe["sources"]}
    np = g["fetch"](specs["native-platform"])
    np_src = np / "native-platform/src"
    np_jar = jar_at(home, "native-platform-0.22-milestone-30.jar")
    np_version = constant(jdk, np_jar,
                          "net.rubygrapefruit.platform.internal.jni.NativeVersion", "VERSION")
    np_java = np_src / "main/java/net/rubygrapefruit/platform/internal"
    _, np_headers = headers("native-platform", sorted((np_java / "jni").glob("*.java")))
    version_header(np_headers / "native_platform_version.h", "NATIVE_VERSION", np_version)
    common = [np_src / "shared/cpp" / name for name in
              ("generic.cpp", "generic_posix.cpp", "unix_strings.cpp")]
    native = compile_library(
        "libnative-platform.so",
        common + [np_src / "main/cpp" / name for name in ("linux.cpp", "posix.cpp")],
        g["CXX"], [np_headers, np_src / "shared/headers"], ["-std=c++17"])
    curses = compile_library(
        "libnative-platform-curses.so", common + [np_src / "curses/cpp/curses.cpp"],
        g["CXX"], [np_headers, np_src / "shared/headers", deps / "include/ncursesw"],
        ["-std=c++17"], ["-lncursesw"])
    platform_dir = "net/rubygrapefruit/platform/linux-" + platform
    update_jar(jar_at(home, "native-platform-linux-" + platform + "-0.22-milestone-30.jar"),
               {platform_dir + "/libnative-platform.so": native})
    update_jar(jar_at(home, "native-platform-linux-" + platform + "-ncurses6-0.22-milestone-30.jar"),
               {platform_dir + "-ncurses6/libnative-platform-curses.so": curses})
    # The upstream loader tries ncurses5 first; retain its JAR identity but
    # use the available Bionic ncurses6 resource instead.
    for jar in (home / "lib").rglob(
            "native-platform-linux-" + platform + "-ncurses5-0.22-milestone-30.jar"):
        update_jar(jar, {}, {platform_dir + "-ncurses5/libnative-platform-curses.so"})

    # Keep extracted Bionic libraries separate from upstream Linux caches.
    locator = np_java / "NativeLibraryLocator.java"
    replace_source(locator, "this.version = version;",
                   'this.version = version + "-' + cache_id + '";')
    classes, _ = headers("native-locator", [locator])
    locator_class = "net/rubygrapefruit/platform/internal/NativeLibraryLocator.class"
    update_jar(np_jar, {locator_class: classes / locator_class})

    # Gradle file events: JNI for Linux inotify/eventfd on Bionic.
    fe = g["fetch"](specs["gradle-fileevents"])
    fe_src = fe / "src/main"
    fe_jar = jar_at(home, "gradle-fileevents-0.2.8.jar")
    fe_version = constant(jdk, fe_jar,
                          "org.gradle.fileevents.internal.FileEventsVersion", "VERSION")
    _, fe_headers = headers("fileevents", sorted(
        (fe_src / "java/org/gradle/fileevents/internal").glob("*.java")))
    version_header(fe_headers / "fileevents_version.h", "FILE_EVENTS_VERSION", fe_version)
    events = compile_library(
        "libgradle-fileevents.so", sorted((fe_src / "cpp").glob("*.cpp")),
        g["CXX"], [fe_headers, fe_src / "headers"], ["-std=c++17"])
    update_jar(fe_jar, {"net/rubygrapefruit/platform/" + events_arch
                         + "/libgradle-fileevents.so": events})

    # Jansi: rebuild the native terminal interface and identify the Android
    # resource explicitly, including its package-specific extraction identity.
    jansi_jar = jar_at(home, "jansi-2.4.2.jar")
    jansi_src = output / "jansi-src"
    jansi_src.mkdir()
    for name, path in ports.items():
        if name.startswith("native/"):
            shutil.copy2(path, jansi_src / Path(name).name)
    jansi = compile_library(
        "libjansi.so", sorted(jansi_src.glob("*.c")),
        g["CC"], [jansi_src], ["-fvisibility=hidden"])
    osinfo = jansi_src / "OSInfo.java"
    shutil.copy2(ports["java/org/fusesource/jansi/internal/OSInfo.java"], osinfo)
    jansi_platform = "Android/" + arch + "-" + cache_id
    replace_source(osinfo, 'return getOSName() + "/" + getArchName();',
                   'return "' + jansi_platform + '";')
    classes, _ = headers("jansi-platform", [osinfo], str(jansi_jar))
    osinfo_class = "org/fusesource/jansi/internal/OSInfo.class"
    update_jar(jansi_jar, {
        osinfo_class: classes / osinfo_class,
        "org/fusesource/jansi/internal/native/" + jansi_platform + "/libjansi.so": jansi,
    })

    # JNA: compile its JNI dispatcher against Lumina's Bionic libffi.
    # OpenJDK supplies the desktop JNI/JAWT interface rather than ART.
    jna_src = g["fetch"](specs["jna"])
    jna_jar = jar_at(home, "jna-5.17.0.jar")
    jna_version = constant(jdk, jna_jar, "com.sun.jna.Version", "VERSION_NATIVE")
    properties = {p.attrib["name"]: p.attrib["value"]
                  for p in ET.parse(jna_src / "common.xml").iter("property")
                  if "name" in p.attrib and "value" in p.attrib}
    declared = ".".join(properties["jni." + part] for part in ("major", "minor", "revision"))
    if declared != jna_version:
        raise RuntimeError("JNA native interface version mismatch")
    java_src = jna_src / "src/com/sun/jna"
    _, jna_headers = headers("jna", [java_src / "Native.java", java_src / "Function.java"],
                             str(jna_jar))
    ffi_headers = list((deps / "include").rglob("ffi.h"))
    if not ffi_headers:
        ffi_headers = list((deps / "lib").rglob("ffi.h"))
    if len(ffi_headers) != 1:
        raise RuntimeError("Expected one libffi header")
    jna = compile_library(
        "libjnidispatch.so",
        [jna_src / "native/dispatch.c", jna_src / "native/callback.c"],
        g["CC"], [jna_headers, jna_src / "native", ffi_headers[0].parent],
        ["-D_GNU_SOURCE", "-D_REENTRANT", "-fno-strict-aliasing",
         '-DJNA_JNI_VERSION="' + jna_version + '"',
         '-DCHECKSUM="' + properties["jni.md5"] + '"'],
        ["-lffi", "-ldl", "-lm"])
    update_jar(jna_jar, {
        "com/sun/jna/linux-" + jna_arch + "/libjnidispatch.so": jna,
        "com/sun/jna/android-" + jna_arch + "/libjnidispatch.so": jna,
    })

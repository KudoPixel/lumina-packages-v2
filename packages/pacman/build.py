"""Pacman and its private native dependencies."""
import json
import os
import shutil
import subprocess
import sys
installed_headers = {}
def build_one(spec, src):
    name = spec["name"]
    if name == "zlib":
        run("./configure", "--prefix=" + str(PREFIX), "--shared", cwd=src, env=ENV)
        run("make", "-j" + JOBS, cwd=src, env=ENV)
        run("make", "install", cwd=src, env=ENV)
    elif name == "zstd":
        cmake(src / "build/cmake", "-DZSTD_BUILD_PROGRAMS=OFF", "-DZSTD_BUILD_TESTS=OFF",
              "-DZSTD_BUILD_STATIC=OFF", "-DZSTD_BUILD_SHARED=ON")
    elif name == "openssl":
        env = ENV.copy()
        env["ANDROID_NDK_ROOT"] = str(TOOL.parents[3])
        env["PATH"] = str(TOOL / "bin") + os.pathsep + env["PATH"]
        for key in ("CC","CXX","AR","RANLIB","STRIP","CFLAGS","CPPFLAGS","LDFLAGS"):
            env.pop(key, None)
        run("./Configure", PROFILE["openssl_target"], "-D__ANDROID_API__=" + str(PROFILE["api"]),
            "--prefix=" + str(PREFIX), "--openssldir=/system/etc/security",
            "--libdir=lib", "shared", "no-tests", "no-module", cwd=src, env=env)
        run("make", "-j" + JOBS, cwd=src, env=env)
        run("make", "install_sw", cwd=src, env=env)
    elif name == "libarchive":
        cmake(src, "-DENABLE_TEST=OFF", "-DENABLE_TAR=OFF", "-DENABLE_CPIO=OFF",
              "-DENABLE_CAT=OFF", "-DENABLE_XATTR=OFF", "-DENABLE_ACL=OFF",
              "-DENABLE_ZSTD=ON", "-DENABLE_ZLIB=ON", "-DENABLE_OPENSSL=ON",
              "-DENABLE_LIBXML2=OFF", "-DENABLE_EXPAT=OFF", "-DENABLE_ICONV=OFF",
              "-DENABLE_LZMA=OFF", "-DENABLE_BZip2=OFF", "-DENABLE_LZ4=OFF")
    elif name == "curl":
        cmake(src, "-DBUILD_CURL_EXE=OFF", "-DBUILD_TESTING=OFF", "-DBUILD_LIBCURL_DOCS=OFF",
              "-DCURL_USE_OPENSSL=ON", "-DCURL_USE_LIBPSL=OFF", "-DCURL_USE_LIBSSH2=OFF",
              "-DCURL_BROTLI=OFF", "-DCURL_ZSTD=OFF", "-DUSE_NGHTTP2=OFF",
              "-DCURL_CA_BUNDLE=none", "-DCURL_CA_PATH=none")
    elif name == "libgpg-error":
        lock = RECIPE_DIR / "compat/lock-obj-pub.aarch64-unknown-linux-android.h"
        syscfg = src / "src/syscfg"
        if PROFILE["arch"] == "aarch64":
            shutil.copy2(lock, syscfg / lock.name)
        elif PROFILE["arch"] == "x86_64":
            shutil.copy2(lock, syscfg / "lock-obj-pub.linux-android.h")
        autotools(src, "--disable-doc", "--disable-tests", "--enable-install-gpg-error-config")
    elif name == "libassuan":
        autotools(src, "--with-libgpg-error-prefix=" + str(PREFIX))
    elif name == "libgcrypt":
        # Android clang/lld and libgcrypt's assembly/version scripts.
        saved = ENV["LDFLAGS"]
        ENV["LDFLAGS"] += " -Wl,--undefined-version"
        try:
            autotools(src, "--disable-jent-support", "--with-libgpg-error-prefix=" + str(PREFIX))
        finally:
            ENV["LDFLAGS"] = saved
    elif name == "libksba":
        autotools(src, "--with-libgpg-error-prefix=" + str(PREFIX))
    elif name == "libnpth":
        autotools(src, "ac_cv_search_pthread_cancel=none required")
    elif name == "gnupg":
        # Generate documentation with the native host utility, not a target executable.
        import tarfile
        spec_error = next(s for s in RECIPE["sources"] if s["name"] == "libgpg-error")
        host_source = WORK / "host-gpg-error-source"
        host_source.mkdir()
        archive = WORK / "downloads" / spec_error["url"].split("/")[-1]
        with tarfile.open(archive) as tar:
            tar.extractall(host_source, filter="data")
        gpg_error = next(host_source.iterdir())
        host = WORK / "host-gpg-error"
        host.mkdir()
        run(gpg_error / "configure", cwd=host)
        run("make", "-C", host / "doc", "yat2m")
        autotools(src, "--disable-doc", "--disable-dirmngr", "--disable-gpgsm",
                  "--disable-scdaemon", "--disable-keyboxd", "--disable-tpm2d",
                  "--disable-gpgtar", "--disable-wks-tools", "--disable-tofu",
                  "--disable-sqlite", "--disable-bzip2", "--disable-ldap",
                  "--disable-ntbtls", "--disable-gnutls", "--disable-nls",
                  "--with-libgpg-error-prefix=" + str(PREFIX),
                  "--with-libgcrypt-prefix=" + str(PREFIX),
                  "--with-libassuan-prefix=" + str(PREFIX),
                  "--with-ksba-prefix=" + str(PREFIX), "--with-npth-prefix=" + str(PREFIX),
                  "ac_cv_path_YAT2M=" + str(host / "doc/yat2m"))
    elif name == "gpgme":
        autotools(src, "--disable-gpg-test", "--with-gpg=gpg",
                  "--without-gpgsm", "--without-g13", "--with-gpgconf=gpgconf",
                  "--with-libgpg-error-prefix=" + str(PREFIX),
                  "--with-libassuan-prefix=" + str(PREFIX), "ac_cv_path_YAT2M=:")
    elif name == "pacman":
        run(sys.executable, RECIPE_DIR / "android-port.py", src)
        cross = WORK / "android.ini"
        cross.write_text("[binaries]\n" + "c = " + repr(str(CC)) + "\n" +
                         "ar = " + repr(str(TOOL / "bin/llvm-ar")) + "\n" +
                         "strip = " + repr(str(TOOL / "bin/llvm-strip")) + "\n" +
                         "pkg-config = '/usr/bin/pkg-config'\n" +
                         "[host_machine]\nsystem = 'android'\ncpu_family = " + repr(PROFILE["meson_cpu"]) + "\n" +
                         "cpu = " + repr(PROFILE["meson_cpu"]) + "\nendian = 'little'\n"
                         "[properties]\nneeds_exe_wrapper = true\n"
                         "pkg_config_libdir = " + repr(str(PREFIX / "lib/pkgconfig")) + "\n")
        build = src.parent / "build"
        run("meson", "setup", build, src, "--cross-file", cross, "--buildtype=release",
            "--prefix=/nonexistent/lumina", "--libdir=lib", "-Droot-dir=/nonexistent/lumina",
            "-Dscriptlet-shell=/system/bin/sh", "-Dcurl=enabled", "-Dgpgme=enabled",
            "-Dcrypto=openssl", "-Di18n=false", "-Ddoc=disabled", "-Ddoxygen=disabled",
            "-Dpkg-ext=.pkg.tar.zst", env=ENV)
        run("meson", "compile", "-C", build, "-j", JOBS, env=ENV)
        stage = WORK / "pacman-install"
        run("meson", "install", "-C", build, "--destdir", stage, env=ENV)
        installed = stage / "nonexistent/lumina"
        payload = WORK / "payload"
        (payload / "bin").mkdir(parents=True)
        (payload / "lib").mkdir()
        for name in ("pacman", "pacman-conf", "vercmp", "testpkg"):
            p = installed / "bin" / name
            if p.is_file():
                shutil.copy2(p, payload / "bin" / name)
        for name in ("gpg", "gpgv", "gpgconf", "gpg-agent", "gpg-connect-agent"):
            shutil.copy2(PREFIX / "bin" / name, payload / "bin" / name)
        for source in (PREFIX / "lib", installed / "lib"):
            for p in source.glob("*.so*"):
                if p.is_symlink() or p.is_file():
                    target = payload / "lib" / p.name
                    if target.exists() or target.is_symlink():
                        raise RuntimeError("duplicate library: " + p.name)
                    shutil.copy2(p, target, follow_symlinks=False)
        # Only ELF runtime objects, no host tools or non-relocatable helper scripts.
        for folder, rpath in (("bin", "$ORIGIN/../lib"), ("lib", "$ORIGIN")):
            for p in (payload / folder).iterdir():
                if p.is_symlink():
                    continue
                run(TOOL / "bin/llvm-strip", "--strip-unneeded", p)
                run("patchelf", "--set-rpath", rpath, p)
        (payload / "etc").mkdir()
        conf = (RECIPE_DIR / "pacman.conf").read_text()
        if PROFILE["arch"] == "armv7h":
            conf = conf.replace("Architecture = auto", "Architecture = " + PROFILE["arch"])
        (payload / "etc/pacman.conf").write_text(conf)
        # Use the maintained distribution CA bundle, independently of Android's
        # certificate directory layout and OpenSSL subject-hash naming.
        ca_dir = payload / "etc/ssl/certs"
        ca_dir.mkdir(parents=True)
        shutil.copy2("/etc/ssl/certs/ca-certificates.crt", ca_dir / "ca-certificates.crt")
        # GnuPG's native relocation control file. The launcher supplies LUMINA_ROOT.
        (payload / "bin/gpgconf.ctl").write_text(
            "rootdir = ${LUMINA_ROOT}\nsysconfdir = ${LUMINA_ROOT}/etc/gnupg\n")
        keydir = payload / "share/pacman/keyrings"
        keydir.mkdir(parents=True)
        key = keydir / "lumina.asc"
        run("curl", "--fail", "--location", "--retry", "3", "--output", key,
            "https://github.com/" + os.environ["GITHUB_REPOSITORY"]
            + "/releases/download/aarch64/lumina-signing.asc")
        expected = os.environ["GPG_FINGERPRINT"].strip().upper()
        listing = subprocess.check_output(["gpg", "--batch", "--with-colons",
            "--show-keys", str(key)], text=True)
        primary = []
        pending = False
        for line in listing.splitlines():
            fields = line.split(":")
            if fields[0] == "pub":
                pending = True
            elif fields[0] == "fpr" and pending:
                primary.append(fields[9])
                pending = False
        if primary != [expected]:
            raise RuntimeError("Lumina key fingerprint mismatch")
        (keydir / "lumina-trusted").write_text(expected + ":6:\n")
        (payload / "libexec").mkdir()
        for name in ("pacman", "pacman-conf"):
            (payload / "bin" / name).rename(payload / "libexec" / name)
            run(CC, "-O2", "-Wall", "-Wextra", RECIPE_DIR / "launcher.c", "-o", payload / "bin" / name)
            run(TOOL / "bin/llvm-strip", "--strip-unneeded", payload / "bin" / name)
        license_dir = payload / "share/licenses/pacman"
        license_dir.mkdir(parents=True)
        shutil.copy2("/usr/share/doc/ca-certificates/copyright", license_dir / "ca-certificates-copyright")
        for s in RECIPE["sources"]:
            source_dir = next((WORK / "sources" / s["name"]).iterdir())
            target = license_dir / s["name"]
            target.mkdir()
            for p in source_dir.iterdir():
                if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING", "COPYRIGHT", "NOTICE")):
                    shutil.copy2(p, target / p.name)
        shutil.copy2(RECIPE_DIR / "recipe.json", license_dir / "sources.json")
        # Split the previously self-contained bootstrap into ordinary packages.
        from recipes import outputs
        dests = {name: WORK / "outputs" / name for name in outputs(RECIPE)}
        for dest in dests.values():
            dest.mkdir(parents=True)
        def put(source, name, relative):
            target = dests[name] / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target, follow_symlinks=False)
        prefixes = {
            "libz.so": "zlib", "libzstd.so": "zstd",
            "libcrypto.so": "openssl", "libssl.so": "openssl",
            "libarchive.so": "libarchive", "libcurl.so": "libcurl",
            "libgpg-error.so": "libgpg-error", "libassuan.so": "libassuan",
            "libgcrypt.so": "libgcrypt", "libksba.so": "libksba",
            "libnpth.so": "libnpth", "libgpgme.so": "gpgme", "libalpm.so": "libalpm",
        }
        for lib in (payload / "lib").iterdir():
            name = next((v for k, v in prefixes.items()
                         if lib.name == k or lib.name.startswith(k + ".")), None)
            if name is None:
                raise RuntimeError("unassigned library: " + lib.name)
            put(lib, name, "lib/" + lib.name)
        for item in (payload / "bin").iterdir():
            name = "gnupg" if item.name in ("gpg", "gpgv", "gpgconf", "gpg-agent",
                "gpg-connect-agent", "gpgconf.ctl") else "pacman"
            put(item, name, "bin/" + item.name)
        for item in (payload / "libexec").iterdir():
            put(item, "pacman", "libexec/" + item.name)
        put(payload / "etc/pacman.conf", "pacman", "etc/pacman.conf")
        put(ca_dir / "ca-certificates.crt", "ca-certificates", "etc/ssl/certs/ca-certificates.crt")
        shutil.copytree(keydir, dests["pacman"] / "share/pacman/keyrings")
        # Public development headers and pkg-config metadata belong to the
        # library package that installed them. No build-host prefix survives.
        for source, paths in installed_headers.items():
            name = "libcurl" if source == "curl" else source
            if name not in dests:
                continue
            for relative in paths:
                item = PREFIX / relative
                if not item.is_file():
                    continue
                put(item, name, relative)
                if item.suffix == ".pc":
                    pc = dests[name] / relative
                    text = pc.read_text()
                    text = text.replace("prefix=" + str(PREFIX), "prefix=\u0024{pcfiledir}/../..")
                    text = text.replace(str(PREFIX), "\u0024{prefix}")
                    pc.write_text(text)
        for item in (installed / "include").rglob("*"):
            if item.is_file():
                put(item, "libalpm", item.relative_to(installed).as_posix())
        for name, dest in dests.items():
            source = {"libcurl": "curl", "libalpm": "pacman"}.get(name, name)
            notices = dest / "share/licenses" / name
            notices.mkdir(parents=True)
            if (license_dir / source).is_dir():
                shutil.copytree(license_dir / source, notices, dirs_exist_ok=True)
            if name == "ca-certificates":
                shutil.copy2(license_dir / "ca-certificates-copyright", notices / "copyright")
            shutil.copy2(RECIPE_DIR / "recipe.json", notices / "sources.json")

    else:
        raise RuntimeError("unknown build adapter: " + name)

def dev_files():
    result = set()
    for folder in ("include", "lib/pkgconfig"):
        for item in (PREFIX / folder).rglob("*"):
            if item.is_file():
                result.add(item.relative_to(PREFIX).as_posix())
    return result

for spec in RECIPE["sources"]:
    before = dev_files()
    build_one(spec, fetch(spec))
    installed_headers[spec["name"]] = dev_files() - before

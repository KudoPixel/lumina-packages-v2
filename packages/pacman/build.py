"""Pacman and its private native dependencies."""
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
        run("./Configure", "android-arm64", "-D__ANDROID_API__=" + str(PROFILE["api"]),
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
              "-DCURL_CA_BUNDLE=none", "-DCURL_CA_PATH=/system/etc/security/cacerts")
    elif name == "libgpg-error":
        # AArch64 Android lock layout is supplied by the upstream-compatible port reference.
        shutil.copy2(RECIPE_DIR / "compat/lock-obj-pub.aarch64-unknown-linux-android.h",
                     src / "src/syscfg/lock-obj-pub.aarch64-unknown-linux-android.h")
        autotools(src, "--disable-doc", "--disable-tests", "--enable-install-gpg-error-config")
    elif name == "libassuan":
        autotools(src, "--with-libgpg-error-prefix=" + str(PREFIX))
    elif name == "gpgme":
        autotools(src, "--disable-gpg-test", "--with-gpg=gpg",
                  "--without-gpgsm", "--without-g13", "--without-gpgconf",
                  "--with-libgpg-error-prefix=" + str(PREFIX),
                  "--with-libassuan-prefix=" + str(PREFIX), "ac_cv_path_YAT2M=:")
    elif name == "pacman":
        cross = WORK / "android.ini"
        cross.write_text("[binaries]\n" + "c = " + repr(str(CC)) + "\n" +
                         "ar = " + repr(str(TOOL / "bin/llvm-ar")) + "\n" +
                         "strip = " + repr(str(TOOL / "bin/llvm-strip")) + "\n" +
                         "pkg-config = '/usr/bin/pkg-config'\n" +
                         "[host_machine]\nsystem = 'android'\ncpu_family = 'aarch64'\n"
                         "cpu = 'aarch64'\nendian = 'little'\n"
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
        shutil.copy2(RECIPE_DIR / "pacman.conf", payload / "etc/pacman.conf")
        (payload / "libexec").mkdir()
        for name in ("pacman", "pacman-conf"):
            (payload / "bin" / name).rename(payload / "libexec" / name)
            run(CC, "-O2", "-Wall", "-Wextra", RECIPE_DIR / "launcher.c", "-o", payload / "bin" / name)
            run(TOOL / "bin/llvm-strip", "--strip-unneeded", payload / "bin" / name)
        license_dir = payload / "share/licenses/pacman"
        license_dir.mkdir(parents=True)
        for s in RECIPE["sources"]:
            source_dir = next((WORK / "sources" / s["name"]).iterdir())
            target = license_dir / s["name"]
            target.mkdir()
            for p in source_dir.iterdir():
                if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING", "COPYRIGHT", "NOTICE")):
                    shutil.copy2(p, target / p.name)
        shutil.copy2(RECIPE_DIR / "recipe.json", license_dir / "sources.json")
    else:
        raise RuntimeError("unknown build adapter: " + name)

for spec in RECIPE["sources"]:
    build_one(spec, fetch(spec))

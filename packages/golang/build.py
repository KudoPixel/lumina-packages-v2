import shutil
from native import host_env, port_files, apply_patches

src = fetch(RECIPE["sources"][0])
bootstrap = fetch(RECIPE["sources"][1])
cache = WORK / "downloads" / ("port-" + RECIPE["port"]["revision"])
(cache / "patch-script").mkdir(parents=True, exist_ok=True)
ports = port_files(globals())
for original, android in (
    ("src/net/conf.go", "src/net/conf_android.go"),
    ("src/net/dnsclient_unix.go", "src/net/dnsclient_android.go"),
    ("src/net/interface_linux.go", "src/net/interface_android.go"),
    ("src/syscall/netlink_linux.go", "src/syscall/netlink_android.go"),
):
    shutil.copy2(src / original, src / android)
for name in sorted(ports):
    if name.endswith(".diff"):
        run("patch", "-p1", "--batch", "--forward", "-i", ports[name], cwd=src)
apply_patches(globals(), src, ports)
for filename in ("dnsclient_android.go", "conf_android.go"):
    path = src / "src/net" / filename
    content = path.read_text().replace('"@TERMUX_PREFIX@/etc/resolv.conf"', 'luminaDNSPath("resolv.conf")')
    path.write_text(content.replace('"@TERMUX_PREFIX@/etc/mdns.allow"', 'luminaDNSPath("mdns.allow")'))
shutil.copy2(RECIPE_DIR / "resolver_android.go", src / "src/net/lumina_resolver_android.go")
temp = src / "src/os/file_unix.go"
content = temp.read_text()
old = 'dir = "/data/local/tmp"'
if old not in content:
    raise RuntimeError("Unexpected Android temporary directory")
temp.write_text(content.replace(old, 'dir = Getenv("HOME")\n\t\t\tif dir == "" { dir = "/data/local/tmp" }', 1))

arch = {"aarch64": "arm64", "x86_64": "amd64", "armv7h": "arm"}[PROFILE["arch"]]
env = host_env()
env.update(GOROOT_BOOTSTRAP=str(bootstrap), GOROOT_FINAL="/nonexistent/lumina/lib/go",
           GOOS="android", GOARCH=arch, CGO_ENABLED="1", GOENV="off", GOTOOLCHAIN="local",
           CC="gcc", CXX="g++", CC_FOR_TARGET=str(CC), CXX_FOR_TARGET=str(CXX),
           GO_LDSO="/system/bin/linker" + ("64" if arch != "arm" else ""),
           GO_LDFLAGS="-extldflags=-pie", PKG_CONFIG="")
if arch == "arm":
    env["GOARM"] = "7"
run("bash", "make.bash", cwd=src / "src", env=env)

payload = WORK / "payload"
home = payload / "lib/go"
home.mkdir(parents=True)
for directory in ("src", "doc", "lib", "misc", "pkg/include"):
    source = src / directory
    if source.is_dir():
        shutil.copytree(source, home / directory, symlinks=True)
tool = "android_" + arch
shutil.copytree(src / "pkg/tool" / tool, home / "pkg/tool" / tool)
(home / "bin").mkdir()
bin_source = src / "bin" / tool
if not bin_source.is_dir():
    bin_source = src / "bin"
for name in ("go", "gofmt"):
    shutil.copy2(bin_source / name, home / "bin" / name)
for name in ("VERSION", "go.env", "LICENSE", "PATENTS"):
    if (src / name).is_file():
        shutil.copy2(src / name, home / name)
config = home / "go.env"
config.write_text(config.read_text().replace("GOTOOLCHAIN=auto", "GOTOOLCHAIN=local") + "\nCC=clang\nCXX=clang++\n")
for path in sorted((home / "src").rglob("testdata"), reverse=True):
    if path.is_dir():
        shutil.rmtree(path)
(home / "src/cmd/dist/dist").unlink(missing_ok=True)
# These upstream prebuilt runtimes target non-Android platforms.
# Native Android builds use Go's standard crypto and do not support -race.
for directory in ("crypto/internal/boring/syso", "runtime/race"):
    for path in (home / "src" / directory).rglob("*.syso"):
        path.unlink()
bin_dir = payload / "bin"
bin_dir.mkdir()
for name in ("go", "gofmt"):
    (bin_dir / name).symlink_to("../lib/go/bin/" + name)
notice = payload / "share/licenses/golang"
notice.mkdir(parents=True)
for name in ("LICENSE", "PATENTS"):
    if (src / name).is_file():
        shutil.copy2(src / name, notice / name)
shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

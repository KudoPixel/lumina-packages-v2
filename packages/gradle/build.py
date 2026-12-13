import shutil
from native import finish, port_files
import sys
sys.path.insert(0, str(RECIPE_DIR))
from gradle_native import build_native

spec = RECIPE["sources"][0]
archive = WORK / "downloads" / spec["url"].rsplit("/", 1)[-1]
if not archive.is_file() or digest(archive) != spec["sha256"]:
    partial = archive.with_suffix(".part")
    run("curl", "--fail", "--location", "--retry", "3", "-o", partial, spec["url"])
    if digest(partial) != spec["sha256"]:
        partial.unlink()
        raise RuntimeError("Gradle distribution checksum mismatch")
    partial.replace(archive)

run("unzip", "-q", archive, "-d", WORK)
src = WORK / ("gradle-" + RECIPE["version"])
home = PREFIX / "lib/gradle"
home.parent.mkdir(parents=True)
shutil.copytree(src, home)
(home / "bin/gradle.bat").unlink()

# Source revisions and blob hashes are part of the recipe identity.
port = RECIPE["port"]
port_cache = WORK / "downloads" / ("port-" + port["revision"])
for name in port["files"]:
    (port_cache / name).parent.mkdir(parents=True, exist_ok=True)
ports = port_files(globals())
build_native(globals(), home, ports)
launcher = home / "bin/gradle"
content = launcher.read_text()
content = content.replace("#!/bin/sh", "#!/system/bin/sh", 1)
start = content.index('# Stop when "xargs" is not available.')
end = content.index('exec "$JAVACMD" "$@"', start) + len('exec "$JAVACMD" "$@"')
content = content[:start] + (RECIPE_DIR / "jvm-options.sh").read_text().rstrip("\n") + content[end:]
launcher.write_text(content)
launcher.chmod(0o755)
bin_dir = PREFIX / "bin"
bin_dir.mkdir()
(bin_dir / "gradle").symlink_to("../lib/gradle/bin/gradle")

finish(globals(), src)

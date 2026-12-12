import shutil
from native import finish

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
launcher = home / "bin/gradle"
content = launcher.read_text()
launcher.write_text(content.replace("#!/bin/sh", "#!/system/bin/sh", 1))
launcher.chmod(0o755)
bin_dir = PREFIX / "bin"
bin_dir.mkdir()
(bin_dir / "gradle").symlink_to("../lib/gradle/bin/gradle")

finish(globals(), src)

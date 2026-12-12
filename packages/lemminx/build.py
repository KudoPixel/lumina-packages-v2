import hashlib
import shutil

spec = RECIPE["sources"][0]
archive = WORK / "downloads" / spec["url"].rsplit("/", 1)[-1]
algorithm = "sha256" if "sha256" in spec else "sha512"


def verified(path):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest() == spec[algorithm]


if not verified(archive):
    partial = archive.with_suffix(archive.suffix + ".part")
    run("curl", "--fail", "--location", "--retry", "3", "--output", partial, spec["url"])
    if not verified(partial):
        partial.unlink()
        raise RuntimeError("Source checksum mismatch: " + spec["name"])
    partial.replace(archive)

payload = WORK / "payload"
bindir = payload / "bin"
bindir.mkdir(parents=True)

data = payload / "share" / RECIPE["name"]
data.mkdir(parents=True)
shutil.copy2(archive, data / "lemminx.jar")
launcher = bindir / RECIPE["name"]
launcher.write_text(
    '#!/system/bin/sh\n'
    'prefix=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)\n'
    "exec \"$prefix/bin/java\" -Duser.home=\"$HOME\" -Djava.io.tmpdir=\"${TMPDIR:-$HOME}\" -jar \"$prefix/share/lemminx/lemminx.jar\" \"$@\"\n"
)
launcher.chmod(0o755)
notice = payload / "share/licenses" / RECIPE["name"]
notice.mkdir(parents=True)
shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

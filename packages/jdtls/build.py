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

import tarfile

source = WORK / "sdk"
source.mkdir()
with tarfile.open(archive) as tar:
    tar.extractall(source, filter="data")

roots = [p for p in (source, *source.iterdir()) if (p / "plugins").is_dir()
         and (p / "config_linux").is_dir() and (p / "bin/jdtls.py").is_file()]
if len(roots) != 1:
    raise RuntimeError("Unexpected JDT LS distribution layout")
source = roots[0]
data = payload / "share/jdtls"
data.mkdir(parents=True)
for name in ("plugins", "features", "config_linux"):
    shutil.copytree(source / name, data / name, symlinks=True)
(data / "bin").mkdir()
for name in ("jdtls", "jdtls.py"):
    shutil.copy2(source / "bin" / name, data / "bin" / name)

wrapper = data / "bin/jdtls.py"
text = wrapper.read_text()
for old, new in (
    ("if system in ['Linux', 'FreeBSD']:", "if system in ['Linux', 'FreeBSD', 'Android']:"),
    ("elif system == 'Linux' and 'HOME' in os.environ:",
     "elif system in ('Linux', 'Android') and 'HOME' in os.environ:"),
    ('"-Xms1G"', '"-Xms128m"'),
):
    if text.count(old) != 1:
        raise RuntimeError("Unexpected JDT LS launcher source: " + old)
    text = text.replace(old, new, 1)
compile(text, str(wrapper), "exec")
wrapper.write_text(text)

launcher = bindir / "jdtls"
launcher.write_text(
    '#!/system/bin/sh\n'
    'prefix=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)\n'
    'export JAVA_HOME="$prefix/lib/jvm/java-25-openjdk"\n'
    'exec "$prefix/bin/python3" "$prefix/share/jdtls/bin/jdtls" '
    '--java-executable "$prefix/bin/java" --jvm-arg="-Duser.home=$HOME" '
    '--jvm-arg="-Djava.io.tmpdir=${TMPDIR:-$HOME}" "$@"\n'
)
launcher.chmod(0o755)
notice = payload / "share/licenses/jdtls"
notice.mkdir(parents=True)
for path in source.iterdir():
    if path.is_file() and path.name.upper().startswith(("LICENSE", "NOTICE", "COPYING", "ABOUT")):
        shutil.copy2(path, notice / path.name)
shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

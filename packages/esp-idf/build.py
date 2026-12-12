"""Package the complete Espressif SDK release with its source submodules."""
import shutil

spec = RECIPE["sources"][0]
archive = WORK / "downloads" / spec["url"].rsplit("/", 1)[1]
if not archive.is_file():
    partial = archive.with_suffix(".part")
    run("curl", "--fail", "--location", "--retry", "3", "--output", partial, spec["url"])
    partial.replace(archive)
if digest(archive) != spec["sha256"]:
    archive.unlink()
    raise RuntimeError("ESP-IDF source checksum mismatch")
source = WORK / "sdk-source"
source.mkdir()
run("bsdtar", "-xf", archive, "-C", source, "--no-same-owner")
roots = [p for p in source.iterdir() if p.is_dir() and (p / "tools/idf.py").is_file()]
if (source / "tools/idf.py").is_file():
    roots = [source]
if len(roots) != 1:
    raise RuntimeError("Unexpected ESP-IDF source layout")
payload = WORK / "payload"
sdk = payload / "share/esp-idf"
shutil.copytree(roots[0], sdk, symlinks=True, ignore=shutil.ignore_patterns(".git"))
for relative in ("tools/esp_app_trace/test", "tools/test_idf_tools"):
    shutil.rmtree(sdk / relative, ignore_errors=True)
(sdk / "version.txt").write_text("v" + RECIPE["version"] + "\n")

# Reuse upstream Linux tool-version metadata without installing glibc binaries.
platform_file = sdk / "tools/idf_tools.py"
text = platform_file.read_text()
for old, new in (
    ("        'Linux-x86_64': PLATFORM_LINUX64,\n",
     "        'Linux-x86_64': PLATFORM_LINUX64,\n        'Android-x86_64': PLATFORM_LINUX64,\n"),
    ("        'Linux-aarch64': PLATFORM_LINUX_ARM64,\n",
     "        'Linux-aarch64': PLATFORM_LINUX_ARM64,\n        'Android-aarch64': PLATFORM_LINUX_ARM64,\n        'Android-arm64': PLATFORM_LINUX_ARM64,\n"),
    ("        'Linux-armv7l': PLATFORM_LINUX_ARM32,\n",
     "        'Linux-armv7l': PLATFORM_LINUX_ARM32,\n        'Android-armv7l': PLATFORM_LINUX_ARM32,\n        'Android-armv8l': PLATFORM_LINUX_ARM32,\n        'Android-arm': PLATFORM_LINUX_ARM32,\n"),
    ("        url = download_obj.url\n        archive_name = download_obj.rename_dist",
     "        if sys.platform == 'android' and download_obj.platform_name != 'any':\n            fatal(f'Tool {self.name} must be installed through the Lumina package manager on Android.')\n            raise SystemExit(1)\n\n        url = download_obj.url\n        archive_name = download_obj.rename_dist"),
    ("        if tool_version in tool_obj.versions_installed:\n            info(f'Skipping {tool_spec} (already installed)')",
     "        if sys.platform == 'android' and tool_obj.version_in_path == tool_version:\n            info(f'Skipping {tool_spec} (provided by PATH)')\n            continue\n        if tool_version in tool_obj.versions_installed:\n            info(f'Skipping {tool_spec} (already installed)')"),
):
    if text.count(old) != 1:
        raise RuntimeError("Unexpected ESP-IDF platform or tool installer source: " + old)
    text = text.replace(old, new, 1)
compile(text, str(platform_file), "exec")
platform_file.write_text(text)
bindir = payload / "bin"
bindir.mkdir()
launcher = bindir / "idf.py"
idf_version = ".".join(RECIPE["version"].split(".")[:2])
launcher.write_text("""#!/system/bin/sh
set -eu
prefix=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export IDF_PATH="$prefix/share/esp-idf"
export PATH="$prefix/bin:$PATH"
export IDF_PYTHON_ENV_PATH="$prefix"
export ESP_IDF_VERSION="__IDF_VERSION__"
export IDF_TOOLS_PATH="${IDF_TOOLS_PATH:-$HOME/.lumina/esp-idf/6.1}"
mkdir -p "$IDF_TOOLS_PATH"
constraints="$IDF_TOOLS_PATH/espidf.constraints.v6.1.txt"
if [ ! -f "$constraints" ]; then
    cp "$prefix/share/esp-idf-tools/espidf.constraints.v6.1.txt" "$constraints"
fi
exec "$prefix/bin/python3" "$IDF_PATH/tools/idf.py" "$@"
""".replace("__IDF_VERSION__", idf_version))
launcher.chmod(0o755)
notice = payload / "share/licenses/esp-idf"
notice.mkdir(parents=True)
shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")
if (sdk / "LICENSE").exists():
    shutil.copy2(sdk / "LICENSE", notice / "LICENSE")

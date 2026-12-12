"""Package a pinned production npm dependency tree without host lifecycle scripts."""
import json
from pathlib import Path
import shutil


def build(context):
    recipe = context["RECIPE"]
    payload = context["WORK"] / "payload"
    root = payload / recipe["npm_root"]
    fetch = context["fetch"]

    for spec in recipe["sources"]:
        relative = Path(spec["install_path"])
        if relative.is_absolute() or ".." in relative.parts or relative.parts[0] != "node_modules":
            raise RuntimeError("Invalid npm installation path")
        source = fetch(spec)
        metadata = json.loads((source / "package.json").read_text())
        if metadata["name"] != spec["npm_name"] or metadata["version"] != spec["version"]:
            raise RuntimeError("Unexpected npm package identity: " + spec["npm_name"])
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, destination, symlinks=True)

    module = root / "node_modules" / recipe["name"]
    metadata = json.loads((module / "package.json").read_text())
    commands = metadata["bin"]
    if isinstance(commands, str):
        commands = {recipe["name"]: commands}
    bindir = payload / "bin"
    bindir.mkdir()
    for name, entry in sorted(commands.items()):
        if Path(name).name != name or not name:
            raise RuntimeError("Invalid npm command name")
        script = (module / entry).resolve()
        if not script.is_relative_to(module.resolve()) or not script.is_file():
            raise RuntimeError("Missing npm command: " + name)
        relative = script.relative_to(payload.resolve()).as_posix()
        launcher = bindir / name
        launcher.write_text(
            '#!/system/bin/sh\n'
            'prefix=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)\n'
            'exec "$prefix/bin/node" "$prefix/' + relative + '" "$@"\n'
        )
        launcher.chmod(0o755)

    notice = payload / "share/licenses" / recipe["name"]
    notice.mkdir(parents=True)
    for path in module.iterdir():
        if path.is_file() and path.name.upper().startswith(
            ("LICENSE", "COPYING", "COPYRIGHT", "NOTICE", "THIRDPARTY")
        ):
            shutil.copy2(path, notice / path.name)
    shutil.copy2(context["RECIPE_DIR"] / "recipe.json", notice / "sources.json")

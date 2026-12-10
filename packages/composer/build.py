import shutil
spec = RECIPE["sources"][0]
archive = WORK / "downloads" / "composer.phar"
if not archive.exists() or digest(archive) != spec["sha256"]:
    tmp = archive.with_suffix(".part")
    run("curl", "--fail", "--location", "--retry", "3", "-o", tmp, spec["url"])
    if digest(tmp) != spec["sha256"]:
        tmp.unlink()
        raise RuntimeError("Composer checksum mismatch")
    tmp.replace(archive)
payload = WORK / "payload"
(payload / "share/composer").mkdir(parents=True)
(payload / "bin").mkdir()
shutil.copy2(archive, payload / "share/composer/composer.phar")
launcher = payload / "bin/composer"
launcher.write_text('#!/system/bin/sh\nexec "$(dirname "$0")/php" "$(dirname "$0")/../share/composer/composer.phar" "$@"\n')
launcher.chmod(0o755)
notice = payload / "share/licenses/composer"
notice.mkdir(parents=True)
shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

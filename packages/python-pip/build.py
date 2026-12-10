"""Install the upstream universal pip wheel into the target Python prefix."""
import shutil
import sys

spec = RECIPE["sources"][0]
wheel = WORK / "downloads" / spec["url"].rsplit("/", 1)[1]
if not wheel.exists():
    partial = wheel.with_suffix(".part")
    run("curl", "--fail", "--location", "--retry", "3", "--output", partial, spec["url"])
    partial.replace(wheel)
if digest(wheel) != spec["sha256"]:
    wheel.unlink()
    raise RuntimeError("pip wheel checksum mismatch")
stdlibs = sorted(p for p in (DEPS / "lib").glob("python*") if p.is_dir())
if len(stdlibs) != 1:
    raise RuntimeError("Expected one target Python standard library")
payload = WORK / "payload"
site = payload / "lib" / stdlibs[0].name / "site-packages"
site.mkdir(parents=True)
run(sys.executable, "-m", "pip", "--isolated", "install", "--no-index",
    "--no-deps", "--no-compile", "--target", site, wheel)
bin_dir = payload / "bin"
bin_dir.mkdir()
generated = site / "bin"
if generated.is_dir():
    shutil.rmtree(generated)
for name in ("pip", "pip3", "pip" + stdlibs[0].name.removeprefix("python")):
    script = bin_dir / name
    script.write_text("#!/system/bin/env python3\nfrom pip._internal.cli.main import main\nraise SystemExit(main())\n")
    script.chmod(0o755)
notice = payload / "share/licenses/python-pip"
notice.mkdir(parents=True)
shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

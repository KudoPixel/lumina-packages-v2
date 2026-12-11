import shutil
import sys
for name in ("pyserial-usbfd", "esptool-usbfd"):
    payload = WORK / "outputs" / name
    site = payload / "lib/python3.14/site-packages"
    site.mkdir(parents=True)
    if name == "pyserial-usbfd":
        module = site / "usbfd_serial"
        module.mkdir()
        for file in ("__init__.py", "protocol_usbfd.py"):
            shutil.copy2(RECIPE_DIR / file, module / file)
    else:
        shutil.copy2(RECIPE_DIR / "esptool_usbfd.py", site / "esptool_usbfd.py")
        (payload / "bin").mkdir()
        entry = payload / "bin/esptool-usbfd"
        entry.write_text('#!/system/bin/sh\nexec "$(dirname "$0")/python3" -m esptool_usbfd "$@"\n')
        entry.chmod(0o755)
    for source in site.rglob("*.py"):
        compile(source.read_text(), str(source), "exec")
    notice = payload / "share/licenses" / name
    notice.mkdir(parents=True)
    shutil.copy2(RECIPE_DIR / "LICENSE", notice / "LICENSE")
    shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

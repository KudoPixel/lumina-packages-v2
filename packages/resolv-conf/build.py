import shutil

payload = WORK / "payload"
etc = payload / "etc"
etc.mkdir(parents=True)
shutil.copy2(RECIPE_DIR / "resolv.conf", etc / "resolv.conf")
notice = payload / "share/licenses/resolv-conf"
notice.mkdir(parents=True)
shutil.copy2(RECIPE_DIR / "LICENSE", notice / "LICENSE")
shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

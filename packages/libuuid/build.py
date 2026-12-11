from native import build

if PROFILE["elf_class"] == "ELF32":
    RECIPE = {**RECIPE, "options": [*RECIPE.get("options", []), "--disable-year2038"]}
build(globals())

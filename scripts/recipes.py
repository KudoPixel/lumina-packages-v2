"""Shared recipe/output identities and dependency graph."""
import re

def supports_profile(recipe, profile):
    return profile in recipe.get("profiles", [recipe.get("profile")])

def outputs(recipe):
    result = {}
    for item in recipe.get("outputs", [recipe["name"]]):
        item = {"name": item} if isinstance(item, str) else item
        output = {**recipe, **item, "pkgbase": recipe["name"]}
        name = output["name"]
        if name in result:
            raise ValueError("duplicate output: " + name)
        result[name] = output
    return result

def depname(dep):
    return re.split(r"[<>=]", dep, maxsplit=1)[0]

def filename(meta, profile):
    return f"{meta['name']}-{meta['version']}-{meta['pkgrel']}-{profile['arch']}.pkg.tar.zst"

def closure(names, catalog):
    result = []
    active = set()
    def visit(name):
        if name in result:
            return
        if name in active:
            raise ValueError("dependency cycle: " + name)
        if name not in catalog:
            raise ValueError("unknown package dependency: " + name)
        active.add(name)
        for dep in catalog[name].get("dependencies", []):
            visit(depname(dep))
        active.remove(name)
        result.append(name)
    for name in names:
        visit(depname(name))
    return result

#!/usr/bin/env python3
"""Generate the public catalog and versioned read-only API."""
import argparse
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit
from markupsafe import Markup
from xml.etree import ElementTree

from jinja2 import Environment, FileSystemLoader, select_autoescape
from repository import read_repository

ROOT = Path(__file__).resolve().parent


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n",
                    encoding="utf-8")


def size_label(value):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{value:d} B"
        value /= 1024


def depname(value):
    return re.split(r"[<>=:]", value, maxsplit=1)[0]


def safe_url(value):
    parsed = urlsplit(value)
    return value if parsed.scheme in ("https", "http") and parsed.netloc else ""


def generate(packages, output, base_url, repo, verification=None):
    base_url = base_url.rstrip("/") + "/"
    parsed = urlsplit(base_url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.query or parsed.fragment:
        raise ValueError("Invalid Pages base URL")
    prefix = parsed.path.rstrip("/")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("Site output directory must be empty")
    shutil.copytree(ROOT / "static", output / "assets")
    environment = Environment(loader=FileSystemLoader(ROOT / "templates"),
                              autoescape=select_autoescape(["html"]),
                              trim_blocks=True, lstrip_blocks=True)
    environment.filters["size"] = size_label
    environment.filters["date"] = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
    environment.filters["safe_url"] = safe_url

    def url(path=""):
        return prefix + "/" + path.lstrip("/")

    repository_url = "https://github.com/" + repo
    environment.globals.update(url=url, repository_url=repository_url,
                               verification=verification or {})
    routes = []

    def page(template, path, title, description, section="", index=True,
             structured=None, **context):
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        relative = path.removesuffix("index.html") if path.endswith("index.html") else path
        canonical = base_url + "/".join(quote(part, safe="") for part in relative.split("/"))
        if index:
            routes.append(canonical)
        data = None
        if index:
            graph = [{"@type": "WebPage", "@id": canonical + "#webpage",
                      "url": canonical, "name": title, "description": description,
                      "isPartOf": {"@id": base_url + "#website"}}]
            if structured:
                graph.extend(structured(canonical))
            # JSON in a script element must not be able to close that element.
            data = Markup(json.dumps({"@context": "https://schema.org", "@graph": graph},
                                     ensure_ascii=True, separators=(",", ":"))
                          .replace("<", "\\u003c").replace(">", "\\u003e")
                          .replace("&", "\\u0026"))
        target.write_text(environment.get_template(template).render(
            title=title, description=description, canonical=canonical, section=section,
            index=index, structured_data=data, **context), encoding="utf-8")

    by_identity = {(p["repository_architecture"], p["name"]): p for p in packages}
    for package in packages:
        arch = package["repository_architecture"]
        name = package["name"]
        segment = quote(name, safe="")
        package["path"] = f"packages/{arch}/{segment}/"
        package["api_path"] = f"api/v1/packages/{arch}/{segment}.json"
        package["files_path"] = package["path"] + "files/"
        package["file_list_path"] = package["files_path"] + "list.txt"
        package["required_by"] = []
    for package in packages:
        arch = package["repository_architecture"]
        for dependency in package["dependencies"]:
            target = by_identity.get((arch, depname(dependency)))
            if target and package["name"] not in target["required_by"]:
                target["required_by"].append(package["name"])

    def dependency_path(package, dependency):
        target = by_identity.get((package["repository_architecture"], depname(dependency)))
        return target["path"] if target else None

    environment.globals["dependency_path"] = dependency_path
    architectures = sorted({p["repository_architecture"] for p in packages})
    home_description = ("Native tools and libraries for Android (Bionic). "
                        "Browse Pacman-compatible packages, dependencies and signed downloads "
                        "for application-owned installations.")

    def website_data(canonical):
        return [{"@type": "WebSite", "@id": base_url + "#website",
                 "name": "Lumina Packages", "url": base_url,
                 "description": home_description}]

    def breadcrumbs(items):
        return {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, "item": address}
            for i, (name, address) in enumerate(items, 1)]}

    page("home.html", "index.html", "Lumina Packages | Native Android Software",
         home_description, "home", structured=website_data, architectures=architectures)
    page("packages.html", "packages/index.html", "Native Android Packages | Lumina",
         "Browse native Android (Bionic) tools and libraries, package versions, dependencies and signed downloads.",
         "packages", packages=packages, architectures=architectures)
    for package in packages:
        arch, name = package["repository_architecture"], package["name"]
        folder = f"packages/{arch}/{name}/"
        api = f"api/v1/packages/{arch}/{name}.json"
        package_url = base_url + package["path"]
        package_description = " ".join(filter(None, (
            package["description"].strip(),
            f"Native Android (Bionic) package for {arch}, version {package['version']}.",
            "Dependencies, file list and signed download."
        )))
        package_breadcrumbs = [("Packages", base_url + "packages/"), (name, package_url)]

        def package_data(canonical):
            return [breadcrumbs(package_breadcrumbs),
                    {"@type": "CreativeWork", "@id": canonical + "#package",
                     "name": name, "version": package["version"],
                     "description": package["description"], "url": canonical,
                     "mainEntityOfPage": {"@id": canonical + "#webpage"}}]

        def file_data(canonical):
            return [breadcrumbs(package_breadcrumbs + [("Files", canonical)])]

        page("package.html", folder + "index.html",
             f"{name} for Android ({arch}) | Lumina Packages",
             package_description, "packages", structured=package_data, package=package)
        page("files.html", folder + "files/index.html",
             f"{name} Android package files ({arch}) | Lumina",
             f"Files installed by {name} {package['version']} on Android ({arch}).",
             "packages", structured=file_data, package=package)
        (output / folder / "files/list.txt").write_text(
            "".join(path + "\n" for path in package["files"]), encoding="utf-8")
        write_json(output / api, {k: v for k, v in package.items() if k != "files"})
    search_fields = ("name", "version", "description", "architecture",
                     "repository_architecture", "path", "api_path")
    write_json(output / "api/v1/search-index.json",
               [{k: p[k] for k in search_fields} for p in packages])
    page("api.html", "docs/api/index.html", "API reference — Lumina",
         "Read-only package lookup and search index API.", "docs")
    page("not_found.html", "404.html", "Page not found — Lumina",
         "The requested page could not be found.", index=False)
    sitemap = ElementTree.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    for route in routes:
        ElementTree.SubElement(ElementTree.SubElement(sitemap, "url"), "loc").text = route
    ElementTree.ElementTree(sitemap).write(output / "sitemap.xml", encoding="utf-8",
                                            xml_declaration=True)
    if not prefix:
        (output / "robots.txt").write_text("User-agent: *\nAllow: /\nSitemap: " +
                                           base_url + "sitemap.xml\n", encoding="utf-8")
    (output / ".nojekyll").touch()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base-url", required=True)
    args = parser.parse_args()
    repo = os.environ["GITHUB_REPOSITORY"]
    fingerprint = os.environ["GPG_FINGERPRINT"]
    profiles = Path(__file__).resolve().parents[1] / "profiles"
    architectures = sorted({json.loads(p.read_text())["arch"] for p in profiles.glob("*.json")})
    if not architectures:
        raise ValueError("No repository architectures")
    packages = [p for arch in architectures for p in read_repository(repo, arch, fingerprint)]
    verification = {key: value for key, value in (
        ("google-site-verification", os.environ.get("GOOGLE_SITE_VERIFICATION", "").strip()),
        ("msvalidate.01", os.environ.get("BING_SITE_VERIFICATION", "").strip())
    ) if value}
    generate(packages, args.output, args.base_url, repo, verification)


if __name__ == "__main__":
    main()

from native import build
build(globals())

# GNU Info directory indexes are generated for the installation, not owned by packages.
(WORK / "payload/share/info/dir").unlink(missing_ok=True)

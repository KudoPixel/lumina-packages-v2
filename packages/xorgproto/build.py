from native import build
build(globals())

# XKBgeom.h uses Xlib types and is provided by libX11.
(WORK / "payload/include/X11/extensions/XKBgeom.h").unlink(missing_ok=True)

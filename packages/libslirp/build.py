from native import finish, port_files, apply_patches
from meson_android import cross_setup
src = fetch(RECIPE["sources"][0])
ports = port_files(globals())
apply_patches(globals(), src, ports)
path = src / "src/slirp.c"
text = path.read_text()
old = '#define RESOLV_CONF_PATH "@TERMUX_PREFIX@/etc/resolv.conf"'
if text.count(old) != 1:
    raise RuntimeError("Unexpected resolver path")
path.write_text(text.replace(old, '#define RESOLV_CONF_PATH (g_getenv("LUMINA_RESOLV_CONF") ? g_getenv("LUMINA_RESOLV_CONF") : "/system/etc/resolv.conf")'))
cross_setup(globals(), src)
finish(globals(), src, ports)

from native import finish
from meson_android import cross_setup
src = fetch(RECIPE["sources"][0])
cross_setup(globals(), src, "-Dlibpng=disabled", "-Dtests=disabled")
finish(globals(), src)

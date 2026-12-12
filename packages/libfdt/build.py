from native import finish
from meson_android import cross_setup
src = fetch(RECIPE["sources"][0])
cross_setup(globals(), src, "-Dtests=false", "-Dtools=false",
            "-Dyaml=disabled", "-Dpython=disabled")
finish(globals(), src)

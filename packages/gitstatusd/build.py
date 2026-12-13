import shutil
import subprocess
from native import finish, target_env

source = RECIPE["git_source"]
src = WORK / "source"
run("git", "init", src)
run("git", "-C", src, "fetch", "--depth=1", source["url"], source["revision"])
run("git", "-C", src, "checkout", "--detach", "FETCH_HEAD")
if subprocess.check_output(["git", "-C", str(src), "rev-parse", "HEAD"], text=True).strip() != source["revision"]:
    raise RuntimeError("Source revision mismatch")

gitstatus = src / "gitstatus"
libgit2 = fetch(RECIPE["sources"][0])
build = WORK / "libgit2-build"
env = target_env(globals())
run("cmake", "-S", libgit2, "-B", build, "-G", "Ninja",
    "-DCMAKE_TOOLCHAIN_FILE=" + str(TOOL.parents[3] / "build/cmake/android.toolchain.cmake"),
    "-DANDROID_ABI=" + PROFILE["abi"], "-DANDROID_PLATFORM=android-" + str(PROFILE["api"]),
    "-DCMAKE_BUILD_TYPE=Release", "-DZERO_NSEC=ON", "-DTHREADSAFE=ON",
    "-DUSE_BUNDLED_ZLIB=ON", "-DREGEX_BACKEND=builtin", "-DUSE_HTTP_PARSER=builtin",
    "-DUSE_SSH=OFF", "-DUSE_HTTPS=OFF", "-DBUILD_CLAR=OFF", "-DUSE_GSSAPI=OFF",
    "-DUSE_NTLMCLIENT=OFF", "-DBUILD_SHARED_LIBS=OFF", env=env)
run("cmake", "--build", build, "--parallel", JOBS, env=env)
library = next(build.rglob("libgit2.a"))
env.update(CXX=str(CXX), CXXFLAGS="-I" + str(libgit2 / "include") +
           " -DGITSTATUS_ZERO_NSEC -D_GNU_SOURCE",
           LDFLAGS="-L" + str(library.parent) + " -L" + str(DEPS / "lib"),
           LDLIBS="-lc++_shared")
run("make", "-j" + JOBS, cwd=gitstatus, env=env)
(PREFIX / "bin").mkdir()
shutil.copy2(gitstatus / "usrbin/gitstatusd", PREFIX / "bin/gitstatusd")
finish(globals(), gitstatus)
notice = WORK / "payload/share/licenses/gitstatusd/libgit2"
notice.mkdir()
for path in libgit2.iterdir():
    if path.is_file() and path.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")):
        shutil.copy2(path, notice / path.name)

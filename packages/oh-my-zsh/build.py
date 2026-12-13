import shutil
import subprocess
from native import finish

source = RECIPE["git_source"]
src = WORK / "source"
run("git", "init", src)
run("git", "-C", src, "fetch", "--depth=1", source["url"], source["revision"])
run("git", "-C", src, "checkout", "--detach", "FETCH_HEAD")
if subprocess.check_output(["git", "-C", str(src), "rev-parse", "HEAD"], text=True).strip() != source["revision"]:
    raise RuntimeError("Source revision mismatch")

home = PREFIX / "share/oh-my-zsh"
home.parent.mkdir(parents=True)
shutil.copytree(src, home, ignore=shutil.ignore_patterns(".git", ".github"), symlinks=True)
finish(globals(), src)

import datetime
import shutil
import os
from native import host_env

src = fetch(RECIPE["sources"][0])
bootstrap = fetch(RECIPE["sources"][1])
shutil.rmtree(bootstrap / "src")
shutil.copytree(DEPS / "lib/go/src", bootstrap / "src", symlinks=True)
arch = {"aarch64": "arm64", "x86_64": "amd64", "armv7h": "arm"}[PROFILE["arch"]]
env = host_env()
env.update(GOROOT=str(bootstrap), GOOS="android", GOARCH=arch, CGO_ENABLED="1",
           CC=str(CC), CXX=str(CXX), GOENV="off", GOTOOLCHAIN="local",
           GOCACHE=str(WORK / "go-cache"), GOMODCACHE=str(WORK / "modules"))
if arch == "arm":
    env["GOARM"] = "7"
payload = WORK / "payload"
bin_dir = payload / "bin"
bin_dir.mkdir(parents=True)
date = datetime.datetime.fromtimestamp(int(os.environ.get("SOURCE_DATE_EPOCH", "0")),
                                      datetime.timezone.utc).strftime("%Y.%m.%d-%H:%M UTC")
flags = '-X "main.Version=' + RECIPE["version"] + '" -X "main.BuildTime=' + date + '"'
run(bootstrap / "bin/go", "build", "-mod=" + ("vendor" if (src / "vendor/modules.txt").is_file() else "readonly"),
    "-trimpath", "-ldflags", flags, "-o", bin_dir / "cloudflared", "./cmd/cloudflared",
    cwd=src, env=env)
notice = payload / "share/licenses/cloudflared"
notice.mkdir(parents=True)
for path in src.iterdir():
    if path.is_file() and path.name.upper().startswith(("LICENSE", "NOTICE", "COPYING")):
        shutil.copy2(path, notice / path.name)
if (src / "vendor").is_dir():
    for path in (src / "vendor").rglob("*"):
        if path.is_file() and path.name.upper().startswith(("LICENSE", "NOTICE", "COPYING")):
            dest = notice / path.relative_to(src)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
shutil.copy2(RECIPE_DIR / "recipe.json", notice / "sources.json")

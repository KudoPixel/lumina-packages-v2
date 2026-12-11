"""Read GitHub release metadata and assets with bounded transient retries."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

API = "https://api.github.com/"
ATTEMPTS = 5
MAX_RETRY_DELAY = 300

def retry(operation):
    deadline = time.monotonic() + MAX_RETRY_DELAY
    for attempt in range(ATTEMPTS):
        try:
            return operation()
        except HTTPError as exc:
            headers = exc.headers
            body = exc.read(8192).lower()
            exc.close()
            limited = (exc.code == 429 or
                       (exc.code == 403 and
                        (headers.get("X-RateLimit-Remaining") == "0" or
                         headers.get("Retry-After") is not None or
                         b"rate limit" in body)))
            if not limited and exc.code not in (408, 500, 502, 503, 504):
                raise
            delay = min(2 ** attempt, 30)
            if limited:
                delay = max(delay, 60)
                after = headers.get("Retry-After")
                reset = headers.get("X-RateLimit-Reset")
                if after and after.isdigit():
                    delay = max(delay, int(after))
                elif headers.get("X-RateLimit-Remaining") == "0" and reset and reset.isdigit():
                    delay = max(1, int(reset) - time.time() + 1)
            reason = "HTTP " + str(exc.code)
            if attempt + 1 == ATTEMPTS or time.monotonic() + delay > deadline:
                raise
        except (URLError, TimeoutError, http.client.HTTPException) as exc:
            delay = min(2 ** attempt, 30)
            reason = type(exc).__name__
            if attempt + 1 == ATTEMPTS or time.monotonic() + delay > deadline:
                raise
        print(f"Release read retry ({reason}) in {delay:.0f}s", flush=True)
        time.sleep(delay)

def request(url, accept=None, authenticated=False):
    req = Request(url, headers={"User-Agent": "Lumina-Release"})
    if accept:
        req.add_header("Accept", accept)
    if authenticated:
        if urlsplit(url).netloc != "api.github.com":
            raise ValueError("Invalid GitHub API origin")
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if token:
            # Credentials must not follow redirects to the asset CDN.
            req.add_unredirected_header("Authorization", "Bearer " + token)
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
    return urlopen(req, timeout=60)

def api_get(path):
    def read():
        with request(API + path, "application/vnd.github+json", True) as response:
            return json.load(response)
    return retry(read)

def release_by_tag(repo, tag, required=False):
    attempts = 6 if required else 1
    for attempt in range(attempts):
        try:
            release = api_get(f"repos/{repo}/releases/tags/{tag}")
        except HTTPError as exc:
            if exc.code != 404:
                raise
            if attempt + 1 < attempts:
                time.sleep(min(2 ** attempt, 8))
            continue
        if release.get("tag_name") != tag or not release.get("id"):
            raise ValueError("Unexpected release identity: " + tag)
        return release
    if required:
        raise RuntimeError("Release not visible after creation: " + tag)
    return None

def list_assets(repo, release):
    result = {}
    page = 1
    while True:
        batch = api_get(f"repos/{repo}/releases/{release['id']}/assets?per_page=100&page={page}")
        for asset in batch:
            result[asset["name"]] = asset
        if len(batch) < 100:
            return result
        page += 1

def download_asset(repo, asset, dest):
    """Download directly from the public release CDN, or use the asset API for private assets."""
    path = Path(dest)
    if path.name != asset["name"]:
        raise ValueError("Release asset name mismatch")
    if path.is_symlink():
        raise ValueError("Unexpected release asset symlink: " + path.name)

    def validate(candidate):
        if not candidate.is_file() or candidate.is_symlink():
            raise ValueError("Missing release asset: " + path.name)
        if candidate.stat().st_size != asset["size"]:
            raise ValueError("Release asset size mismatch: " + path.name)
        digest = asset.get("digest")
        if digest:
            with candidate.open("rb") as stream:
                actual = "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != actual:
                raise ValueError("Release asset digest mismatch: " + path.name)

    if path.exists():
        validate(path)
        return path

    url = asset["browser_download_url"]
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "github.com":
        raise ValueError("Invalid public release asset URL")
    part = path.with_name(path.name + ".part")

    def transfer(url, authenticated=False):
        def read():
            with request(url, "application/octet-stream" if authenticated else None,
                         authenticated) as response, part.open("wb") as out:
                shutil.copyfileobj(response, out, length=1024 * 1024)
        retry(read)

    try:
        try:
            transfer(url)
        except HTTPError as exc:
            if exc.code not in (401, 403, 404):
                raise
            transfer(API + f"repos/{repo}/releases/assets/{asset['id']}", True)
        validate(part)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    return path


def download_named_asset(repo, release, assets, dest):
    """Resolve an uploaded asset, refreshing stale release metadata on a 404."""
    path = Path(dest)
    for attempt in range(ATTEMPTS):
        asset = assets.get(path.name)
        if asset is not None and asset["state"] == "uploaded":
            try:
                return download_asset(repo, asset, path)
            except HTTPError as exc:
                if exc.code != 404 or attempt + 1 == ATTEMPTS:
                    raise
        elif attempt + 1 == ATTEMPTS:
            raise RuntimeError("Release asset not visible: " + path.name)
        delay = min(2 ** attempt, 8)
        print(f"Release asset visibility retry for {path.name} in {delay}s", flush=True)
        time.sleep(delay)
        fresh = list_assets(repo, release)
        assets.clear()
        assets.update(fresh)

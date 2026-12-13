#!/usr/bin/env python3
"""Schedule selected recipes through independent GitHub Actions runs."""
import argparse
from datetime import datetime, timedelta, timezone
import http.client
import json
import os
import signal
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from plan import ROOT, command, plan_builds
from release_io import api_get

POLL_INTERVAL = 20
SCHEDULE_BUDGET = 345 * 60
ACTIVE_STATUSES = ("requested", "waiting", "pending", "queued", "in_progress")


def log(message):
    print(message, flush=True)


def label(node):
    return "/".join(node)


class GitHub:
    def __init__(self):
        self.repo = os.environ["GITHUB_REPOSITORY"]
        self.ref = os.environ["GITHUB_REF_NAME"]
        self.source = command("git", "rev-parse", "HEAD")
        self.parent = os.environ["GITHUB_RUN_ID"] + "." + os.environ["GITHUB_RUN_ATTEMPT"]
        self.prefix = f"Recipe {self.parent} / "
        self.root = f"repos/{self.repo}/actions"
        self.workflow = self.root + "/workflows/recipe.yml"
        self.since = (datetime.now(timezone.utc) - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.deadline = time.monotonic() + SCHEDULE_BUDGET

    def post(self, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else b""
        req = Request("https://api.github.com/" + path, data=data, method="POST",
                      headers={"Accept": "application/vnd.github+json",
                               "Content-Type": "application/json",
                               "User-Agent": "Lumina-Scheduler",
                               "X-GitHub-Api-Version": "2026-03-10"})
        req.add_unredirected_header("Authorization", "Bearer " + os.environ["GH_TOKEN"])
        with urlopen(req, timeout=30) as response:
            raw = response.read()
            return json.loads(raw) if raw else None

    def runs(self, **filters):
        page = 1
        while True:
            query = urlencode({"event": "workflow_dispatch", "per_page": 100,
                               "page": page, **filters})
            batch = api_get(self.workflow + "/runs?" + query)["workflow_runs"]
            yield from batch
            if len(batch) < 100:
                return
            page += 1

    def outstanding(self, current_only=False):
        result = {}
        for status in ACTIVE_STATUSES:
            for run in self.runs(status=status):
                title = run.get("display_title", "")
                if title.startswith(self.prefix if current_only else "Recipe "):
                    result[run["id"]] = run
        return result

    def dispatch(self, node, key):
        profile, recipe = node
        title = f"{self.prefix}{profile} / {recipe}"
        payload = {"ref": self.ref, "inputs": {
            "profile": profile, "recipe": recipe, "build_key": key,
            "source_sha": self.source, "parent_run": self.parent,
        }}
        while True:
            check_deadline(self.deadline)
            try:
                result = self.post(self.workflow + "/dispatches", payload)
                if result and result.get("workflow_run_id"):
                    return int(result["workflow_run_id"])
                break
            except HTTPError as exc:
                headers = exc.headers
                body = exc.read(8192).lower()
                exc.close()
                limited = exc.code == 429 or (exc.code == 403 and (
                    headers.get("Retry-After") is not None
                    or headers.get("X-RateLimit-Remaining") == "0"
                    or b"rate limit" in body))
                if limited:
                    after = headers.get("Retry-After", "")
                    reset = headers.get("X-RateLimit-Reset", "")
                    if after.isdigit():
                        delay = max(1, int(after))
                    elif headers.get("X-RateLimit-Remaining") == "0" and reset.isdigit():
                        delay = max(1, int(reset) - time.time() + 1)
                    else:
                        delay = 60
                    if time.monotonic() + delay >= self.deadline:
                        raise TimeoutError("Dispatch rate limit exceeds scheduling window") from exc
                    log(f"Dispatch rate limited; retry in {delay:.0f}s")
                    time.sleep(delay)
                    continue
                if exc.code < 500 and exc.code != 408:
                    raise RuntimeError(f"Dispatch rejected (HTTP {exc.code})") from exc
                log(f"Dispatch response uncertain for {label(node)} (HTTP {exc.code})")
                break
            except (URLError, TimeoutError, http.client.HTTPException, ValueError) as exc:
                log(f"Dispatch response uncertain for {label(node)} ({type(exc).__name__})")
                break
        # A POST may have succeeded even when its response was lost. Resolve
        # its unique title rather than creating a second execution.
        for _ in range(6):
            check_deadline(self.deadline)
            for run in self.runs(created=">=" + self.since):
                if run.get("display_title") == title:
                    return int(run["id"])
            time.sleep(10)
        raise RuntimeError("Dispatch could not be confirmed: " + label(node))

    def results(self, ids):
        missing = set(ids)
        result = {}
        if not missing:
            return result
        # Resolve active children in batches, using individual reads only
        # for runs not yet visible in the workflow listing.
        for run in self.runs(created=">=" + self.since):
            if run["id"] in missing:
                result[run["id"]] = run
                missing.remove(run["id"])
                if not missing:
                    break
        for run_id in missing:
            try:
                result[run_id] = api_get(self.root + f"/runs/{run_id}")
            except HTTPError as exc:
                if exc.code != 404:
                    raise
        return result

    def cancel(self, run_id):
        try:
            self.post(self.root + f"/runs/{run_id}/cancel")
        except HTTPError as exc:
            if exc.code not in (404, 409, 422):
                raise


def check_deadline(deadline):
    if time.monotonic() >= deadline:
        raise TimeoutError("Scheduling time limit reached; rerun to resume pending packages")


def wait_previous(client, deadline):
    """Let any children left by an earlier cancelled coordinator settle."""
    while True:
        check_deadline(deadline)
        previous = client.outstanding()
        if not previous:
            return
        log(f"Waiting for {len(previous)} outstanding recipe runs")
        time.sleep(POLL_INTERVAL)


def cancel_outstanding(client, active=()):
    ids = set(active)
    try:
        ids.update(client.outstanding(current_only=True))
    except Exception as exc:
        log(f"Could not list outstanding runs: {exc}")
    for run_id in sorted(ids):
        try:
            client.cancel(run_id)
        except Exception as exc:
            log(f"Could not cancel run {run_id}: {exc}")


def collect_plan(profile_selection, package, before):
    available = sorted(path.stem for path in (ROOT / "profiles").glob("*.json"))
    profiles = available if profile_selection == "all" else [profile_selection]
    if not profiles or any(profile not in available for profile in profiles):
        raise ValueError("Unknown target profile: " + profile_selection)
    tasks, dependencies = {}, {}
    for profile in profiles:
        log("Plan " + profile)
        selected, keys, graph = plan_builds(profile, package, before,
                                           allow_unsupported=profile_selection == "all")
        for base, enabled in selected.items():
            if enabled:
                node = (profile, base)
                tasks[node] = keys[base]
                dependencies[node] = {(profile, dep) for dep in graph[base]}
    return tasks, dependencies


def schedule(tasks, dependencies, client, deadline, pause=time.sleep):
    """Dispatch ready recipes; only successful publication releases dependents."""
    if set(tasks) != set(dependencies):
        raise ValueError("Invalid scheduling plan")
    if any(not deps <= tasks.keys() for deps in dependencies.values()):
        raise ValueError("Scheduling plan references an unselected dependency")
    pending = set(tasks)
    active, finished = {}, {}
    try:
        while pending or active:
            check_deadline(deadline)
            runs = client.results(active.values()) if active else {}
            for node, run_id in list(active.items()):
                run = runs.get(run_id)
                if run and run["status"] == "completed":
                    finished[node] = run.get("conclusion") or "failure"
                    del active[node]
                    log(f"{label(node)}: {finished[node]} (run {run_id})")

            # Propagate failures through the selected dependency graph, while
            # independent recipes remain eligible for execution.
            while True:
                blocked = {node for node in pending if any(
                    dep in finished and finished[dep] != "success"
                    for dep in dependencies[node])}
                if not blocked:
                    break
                for node in sorted(blocked):
                    finished[node] = "blocked"
                    log(f"{label(node)}: blocked by unsuccessful dependency")
                pending -= blocked

            ready = sorted(node for node in pending if all(
                finished.get(dep) == "success" for dep in dependencies[node]))
            dispatched = False
            for node in ready:
                check_deadline(deadline)
                pending.remove(node)
                dispatched = True
                try:
                    run_id = client.dispatch(node, tasks[node])
                except TimeoutError:
                    raise
                except Exception as exc:
                    finished[node] = "dispatch_failed"
                    log(f"{label(node)}: {exc}")
                else:
                    active[node] = run_id
                    log(f"{label(node)}: dispatched run {run_id}")

            if active:
                pause(POLL_INTERVAL)
            elif pending and not dispatched:
                raise ValueError("Selected recipes contain a dependency cycle")
        return finished
    except BaseException:
        cancel_outstanding(client, active.values())
        raise


def summarize(results):
    counts = {}
    for status in results.values():
        counts[status] = counts.get(status, 0) + 1
    log("Recipe results: " + (", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none"))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as out:
            out.write("## Package publication\n\n")
            if not results:
                out.write("No pending recipes selected.\n")
            else:
                out.write("| Profile | Recipe | Result |\n| --- | --- | --- |\n")
                for (profile, recipe), status in sorted(results.items()):
                    out.write(f"| {profile} | {recipe} | {status} |\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default="all")
    parser.add_argument("--package", default="")
    parser.add_argument("--before", default="")
    parser.add_argument("--cancel", action="store_true")
    args = parser.parse_args()
    client = GitHub()
    if args.cancel:
        cancel_outstanding(client)
        return
    deadline = client.deadline
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    wait_previous(client, deadline)
    tasks, dependencies = collect_plan(args.profile, args.package, args.before)
    log(f"Selected {len(tasks)} recipe/profile pairs")
    results = schedule(tasks, dependencies, client, deadline)
    summarize(results)
    if any(status != "success" for status in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Watch GitHub pull requests and print one line per new comment, review, state change or failed check.

Read-only: it only runs `gh api` GET requests and `gh pr view`.

Each event is printed once. What was already reported is kept in the state file, so the script can be
stopped and started again without repeating anything. The first run also reports existing comments,
reviews and failed checks.

Usage:
    watch-prs.py --state FILE [--interval SECONDS] [--once] PR [PR ...]

    PR          a pull request URL, or owner/repo#number
    --state     JSON file to remember reported events in; use one per set of pull requests
    --interval  seconds between polls (default: 60, minimum: 30)
    --once      poll once and exit

Exit codes:
    0  every pull request is merged or closed, or --once completed
    1  --once could not read at least one pull request
    2  bad arguments
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time

FAILURES_BEFORE_WARNING = 5


def parse_pr(value):
    match = re.fullmatch(r"(?:https://github\.com/)?([\w.-]+/[\w.-]+)(?:/pull/|#)(\d+)(?:[/?#].*)?", value)
    if not match:
        raise argparse.ArgumentTypeError(f"not a pull request URL or owner/repo#number: {value}")
    return match[1], int(match[2])


def gh(*args):
    result = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=45)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:200])
    return json.loads(result.stdout)


def list_all(path):
    return [item for page in gh("api", "--paginate", "--slurp", f"{path}?per_page=100") for item in page]


def events(repo, number):
    """Yields (key, message) for everything to report, and returns whether the pull request is still open."""
    pr = f"{repo}#{number}"
    for kind, path in (
        ("comment", f"issues/{number}/comments"),
        ("inline", f"pulls/{number}/comments"),
        ("review", f"pulls/{number}/reviews"),
    ):
        for c in list_all(f"repos/{repo}/{path}"):
            if kind == "review" and (c["state"] == "PENDING" or c["state"] == "COMMENTED" and not c["body"]):
                continue
            author = (c.get("user") or {}).get("login", "ghost")
            details = " ".join(filter(None, [c.get("state"), c.get("path")]))
            # an edited comment is reported again
            yield (
                f"{pr} {kind} {c['id']} {c.get('updated_at', '')}",
                f"{pr} {kind} {c['id']} by {author} {details}: {c['body'] or ''}",
            )

    view = gh(
        "pr", "view", str(number), "-R", repo, "--json", "state,isDraft,mergeable,statusCheckRollup,headRefOid"
    )
    head = view["headRefOid"][:8]
    yield f"{pr} {view['state']} {view['isDraft']}", f"{pr} state {view['state']} draft={view['isDraft']}"
    if view["mergeable"] == "CONFLICTING":
        yield f"{pr} {head} conflict", f"{pr} has merge conflicts"

    checks = view["statusCheckRollup"] or []
    pending = 0
    for check in checks:
        name = check.get("name") or check.get("context")
        result = check.get("conclusion") or check.get("state")
        url = check.get("detailsUrl") or check.get("targetUrl")
        if not result or result in ("PENDING", "EXPECTED"):
            pending += 1
        # the URL of the Incrementals check has the version that was published
        elif result not in ("SUCCESS", "NEUTRAL", "SKIPPED") or name == "Incrementals":
            finished = check.get("completedAt") or check.get("startedAt")
            yield f"{pr} {head} {name} {result} {finished}", f"{pr} check {name}: {result} {url}"
    if checks and not pending:
        finished = max(c.get("completedAt") or c.get("startedAt") or "" for c in checks)
        yield f"{pr} {head} finished {finished}", f"{pr} all {len(checks)} checks finished at {head}"
    return view["state"] == "OPEN"


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("prs", metavar="PR", nargs="+", type=parse_pr)
    parser.add_argument("--state", required=True)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    seen = set()
    if os.path.exists(args.state):
        with open(args.state) as f:
            seen = set(json.load(f))

    def save():
        with open(args.state + ".tmp", "w") as f:
            json.dump(sorted(seen), f)
        os.replace(args.state + ".tmp", args.state)

    def report(key, message):
        if key not in seen:
            print(" ".join(message.split())[:400], flush=True)
            seen.add(key)

    watched = dict.fromkeys(args.prs, 0)  # consecutive failures
    while watched:
        for (repo, number), failures in list(watched.items()):
            try:
                found = events(repo, number)
                while True:
                    try:
                        report(*next(found))
                    except StopIteration as end:
                        is_open = end.value
                        break
                watched[repo, number] = 0
                if not is_open:
                    del watched[repo, number]
            except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as e:
                # one failed request is normal; silence would look like nothing happening
                watched[repo, number] = failures + 1
                if args.once or failures + 1 == FAILURES_BEFORE_WARNING:
                    print(f"{repo}#{number} cannot be read: {e}", flush=True)
            # after each pull request: a pass can take long while GitHub is slow
            save()
        if args.once:
            return 1 if any(watched.values()) else 0
        if watched:
            time.sleep(max(args.interval, 30))
    print("every pull request is merged or closed", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

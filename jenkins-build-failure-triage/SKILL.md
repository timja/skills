---
name: jenkins-build-failure-triage
description: >-
  Diagnoses a failing Jenkins build by pulling the build result, failing tests, error lines and
  static-analysis warnings from a Jenkins server through the MCP Server plugin, instead of reading
  the whole console log. Use when a Jenkins check on a pull request is red, when given a
  ci.jenkins.io URL or a job and build number, when asked why a build failed, whether a failure is
  a known flake, or what SpotBugs/CheckStyle/PMD flagged — including for jenkinsci plugin PRs
  where the failing check is continuous-integration/jenkins/pr-head.
license: MIT
compatibility: >-
  Requires Python 3.8+, and a Jenkins server running the `mcp-server` plugin plus an API token
  (JENKINS_USER / JENKINS_API_TOKEN). Defaults to https://ci.jenkins.io. The gh CLI is needed only
  to resolve a GitHub pull request to a Jenkins job.
metadata:
  author: jenkinsci
  version: "1.0"
---

# Triage a failing Jenkins build

Jenkins console logs for a plugin build run to tens of thousands of lines across several agents.
Do not fetch them wholesale. Query the server for the specific signal you need.

Everything below runs through `scripts/jenkins-mcp.py`, which speaks to the Jenkins MCP Server
plugin over HTTP. If a `jenkins` MCP server is already registered in the harness you may call its
tools directly instead — the tool names and arguments are identical. If credentials are not set,
read `references/mcp-setup.md` and tell the user what to configure; do not guess a token.

## Step 1 — Resolve the job

The tools address a build by `jobFullName` plus an optional `buildNumber` (omit it for the last
build).

**From a GitHub pull request:**

```sh
gh pr checks <pr-number-or-url> --repo <owner>/<repo>
```

Jenkins-backed checks point at URLs like

```
https://ci.jenkins.io/job/Plugins/job/ant-plugin/job/PR-170/1/spotbugs
                          └ folder ┘  └── repo ──┘  └ branch ┘ └ build
```

which maps to `jobFullName = Plugins/ant-plugin/PR-170`, `buildNumber = 1`. The general rule: take
the path after the host, drop every `/job/` segment separator, and join the names with `/`.

**From a ci.jenkins.io URL the user pasted:** same transformation.

If the job is not found, the PR branch was probably deleted after merge — Jenkins prunes the
`PR-<n>` job with it. Say so rather than retrying.

## Step 2 — Work down the triage ladder

Stop as soon as you have the cause. Each rung is cheaper than the one below it.

```sh
S="scripts/jenkins-mcp.py"; J="Plugins/ant-plugin/PR-170"

# 1. Is it actually finished, and did it fail?
$S getBuild --jobFullName "$J" --tree 'number,result,building,url,duration'

# 2. Failing tests -- by far the most common cause
$S getTestResults --jobFullName "$J" --onlyFailingTests true

# 3. Is it a known flake? Do not "fix" a flake.
$S getFlakyFailures --jobFullName "$J"

# 4. Static analysis, when a spotbugs/checkstyle/pmd/java check is the red one.
#    ALWAYS pass --checkId; without it you get every analyser including open-tasks.
$S getWarnings --jobFullName "$J" --checkId spotbugs

# 5. Maven or infrastructure failure -- search, do not dump
$S searchBuildLog --jobFullName "$J" --pattern '\[ERROR\]' --useRegex true \
    --maxMatches 20 --contextLines 3

# 6. Last resort: the tail of the log
$S getBuildLog --jobFullName "$J" --skip -300 --limit 300
```

`--checkId` accepts: `spotbugs`, `checkstyle`, `pmd`, `cpd`, `java`, `javadoc-warnings`, `eslint`,
`maven-warnings`, `open-tasks`.

## Step 3 — Read the result

`getBuild.result` is `SUCCESS`, `FAILURE`, `UNSTABLE`, `ABORTED`, or absent while `building` is
true. **`UNSTABLE` almost always means failing tests, not a compile error** — go to
`getTestResults` first.

Common Jenkins plugin build failures and what they actually mean:

| Log signal | Cause | Fix |
|---|---|---|
| `Use Commons Lang 2 (org.apache.commons.lang.*)` | the `ban-commons-lang-2` enforcer rule; an `org.apache.commons.lang.*` import survived | remove the import; the rule scans imports only, so also grep resources |
| `Could not resolve dependencies … -SNAPSHOT-999999-SNAPSHOT` | an incrementals dependency that was never published | usually infrastructure, not your change; re-run |
| `Could not resolve dependencies for project` (real version) | a dependency you added is not in the BOM, or the version is wrong | make the dependency versionless and let the BOM manage it |
| `The following files had format violations` / `spotless:check` | formatting | run `mvn spotless:apply` |
| `[ERROR] Failed to execute goal … enforcer:enforce` | a banned dependency or a banned import | read the `reason` text in the message |
| `SpotBugs: … bug(s) found` | new SpotBugs findings | `getWarnings --checkId spotbugs` for file and line |
| failures only on `windows-17` | path separators, line endings, file locking | look at the failing test, not the log |
| `Process leaked file descriptors` | noise on ci.jenkins.io | ignore |

## Gotchas

- **Log lines are timestamp-prefixed.** ci.jenkins.io emits
  `[2024-09-03T06:08:49.361Z] [ERROR] …`, so a regex anchored with `^\[ERROR\]` matches nothing.
  Search unanchored, or anchor with `^\[[0-9T:.Z-]*\] \[ERROR\]`.
- **`getBuildLog` returns the whole Pipeline flow log**, so the `linux-21` and `windows-17` stages
  are interleaved in one stream. Filter by the stage banner rather than assuming which agent
  produced a line.
- **`getWarnings` without `--checkId` is enormous** — it includes `open-tasks`, i.e. every TODO
  comment in the repository. Always name the analyser.
- **A missing job reads as success, not error.** The server replies `status: COMPLETED` with
  "no results were found"; the script turns that into exit 1 and an explanation. Do not report a
  build as passing on that basis.
- **`getTestResults` with `--onlyFailingTests true` returning `failingTests: []` while the build is
  `FAILURE`** means the failure was before or after the tests — go to `searchBuildLog`.
- **Anonymous access is refused** on ci.jenkins.io (`anonymous is missing the Overall/Read
  permission`), so a token is mandatory even for public jobs.
- **Do not paste raw log output into your reply.** Report the cause and the few relevant lines.

## Available scripts

- `scripts/jenkins-mcp.py` — MCP client. `--list-tools` enumerates the server's tools with their
  arguments; `--help` for options. Tool arguments pass through as `--name value`. Exit codes:
  0 success, 1 tool error or job/build not found, 2 credentials or connectivity, 3 bad arguments.
  Output is truncated at 30000 characters with a note on stderr; raise with `--max-chars`.

## References

- `references/mcp-setup.md` — read when credentials are missing or the server is unreachable. Token
  creation, environment variables, and how to register the server with the harness.

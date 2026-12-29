---
name: jenkins-plugin-baseline-update
description: >-
  Raises a Jenkins plugin's core baseline (jenkins.version / jenkins.baseline) to a currently
  recommended version, moves the plugin BOM to the matching line, fixes the Jenkinsfile JDK matrix
  to the Java versions the new baseline supports, verifies with a local Maven build, and opens a
  pull request from a fork with an AI-assistance disclosure. Use when asked to update, bump or
  modernise a plugin's Jenkins baseline, minimum required version, jenkins.version or core
  dependency, to move onto a newer LTS line or a newer plugin BOM, or when a plugin still builds
  against a baseline the update centre no longer supports.
license: MIT
compatibility: >-
  Requires git, Maven, a JDK matching the target baseline (Java 21+ for 2.555 and newer), Python 3,
  and the gh CLI authenticated against github.com with permission to fork. Network access to
  jenkins.io and repo.jenkins-ci.org is needed to resolve the recommended versions.
metadata:
  author: jenkinsci
  version: "1.0"
---

# Update a Jenkins plugin to the recommended baseline

A plugin's baseline is the oldest Jenkins it supports. Leaving it stale keeps the plugin on an old
plugin BOM, blocks APIs added since, and eventually lands it below what the update centre still
supports. Jenkins publishes the current answer at
[Choosing a Jenkins version to build against](https://www.jenkins.io/doc/developer/plugin-development/choosing-jenkins-baseline/#currently-recommended-versions).

The bump is three coordinated edits, not one:

1. `jenkins.version` / `jenkins.baseline` in `pom.xml`
2. the `io.jenkins.tools.bom` line **and** its version
3. the `Jenkinsfile` JDK matrix — because **a newer baseline can drop a Java version**. Jenkins
   2.555.1 and newer will not start on Java 17, so a plugin moving to a 2.555 baseline with
   `[platform: 'windows', jdk: 17]` still in the Jenkinsfile fails its own tests.

Miss the third and CI goes red for a reason that looks unrelated to the diff.

## Step 1 — Sync the checkout, then branch from the remote

**Do this before anything else.** Local clones go stale, and a bump computed from stale code
produces a PR that is either redundant or unmergeable. The local default branch may also still be
`master` after the remote was renamed to `main`.

Never work on the local default branch. Branch from the **remote** tip:

```sh
git status --porcelain                       # must be empty -- stop and report if not
git fetch origin --prune
git remote set-head origin --auto            # refresh after a master -> main rename

DEFAULT=$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name) ||
DEFAULT=$(git symbolic-ref --short refs/remotes/origin/HEAD | cut -d/ -f2-)

git switch -c update-jenkins-baseline "origin/$DEFAULT"
```

That single `git switch` makes the state of the local default branch irrelevant. Remember
`$DEFAULT` — step 7 needs it for `gh pr create --base`.

If an `update-jenkins-baseline` branch already exists from an earlier attempt, delete it
(`git branch -D`) and recreate it from `origin/$DEFAULT`.

## Step 2 — Get the plan

```sh
scripts/baseline-status.py          # from the plugin checkout
```

It scrapes the recommended versions and the Java support table from jenkins.io, resolves the latest
BOM for the target line and the latest parent POM from repo.jenkins-ci.org, and prints current →
target for every value, including the JDK matrix:

```
recommended by jenkins.io: 2.541.3, 2.555.3   (newer, only with a reason: 2.568.1)

                    current                        ->  target
jenkins.version     2.504.3 (${jenkins.baseline}.3) ->  2.555.3
jenkins.baseline    2.504                          ->  2.555
bom                 bom-2.504.x:5506.va_222b_...    ->  bom-2.555.x:6931.vea_a_b_...
parent pom          6.2221.va_045130417c9          ->  6.2221.va_045130417c9  (already latest)

Java supported by 2.555.3: 21, 25
Jenkinsfile matrix:
  [platform: 'linux', jdk: 21]  ->  jdk 25   <-- convention bump
  [platform: 'windows', jdk: 17]  ->  jdk 21   <-- jdk 17 is NOT supported ..., must change
```

**Exit code 1 means nothing to do** — the plugin is already on the target with the latest BOM and a
valid matrix. Say so and stop; do not open a PR.

Never hardcode a version from this file or from memory. The recommended list changes every few
weeks, and so does the BOM.

## Step 3 — Choose the target

Default to the **newest recommended** version — the last one the script prints on the
`recommended by jenkins.io` line. That is what `--target` defaults to.

Deviate only for a reason, and say which in the PR:

- **The older recommended version** (`--target 2.541`) when the plugin has a large or conservative
  user base and the newest recommended would push it past what its users run, or when the newest
  drops a Java version the plugin's own tooling still needs. The
  [core versions by plugin statistics](https://stats.jenkins.io/pluginversions/) are the evidence
  for this call.
- **The "you could also consider" version** only when the change needs an API that landed in it.
  It is not a recommended baseline; a bump PR that reaches for it needs a stated reason.
- **A pure API library plugin** — one with no dependency on Jenkins APIs — should not chase the
  recommendation at all. The documentation says to pick an LTS about a year old. If the plugin
  looks like this, check with the user before bumping.

Never go below the newest release the update centre still supports (the doc names the current
floor); never skip to a line with no `bom-<line>.x` — the script fails loudly if you try.

## Step 4 — Edit pom.xml

Follow `references/pom-recipes.md`. The common case is two values:

```diff
-  <jenkins.baseline>2.504</jenkins.baseline>
+  <jenkins.baseline>2.555</jenkins.baseline>
...
-      <version>5506.va_222b_131ec34</version>   <!-- bom-${jenkins.baseline}.x -->
+      <version>6931.vea_a_b_c6fd017d</version>
```

Then check the rest of the tree for the old literal — a plugin that does not use the
`jenkins.baseline` property repeats the version in several places:

```sh
git grep -n '2\.504'        # the OLD baseline line; must return nothing meaningful afterwards
```

The recipes cover the four shapes: the property already exists, `jenkins.version` is hardcoded (add
the property), there is no BOM at all (add one), and `bom-weekly`. They also cover multi-module
plugins and when to bump the parent POM.

## Step 5 — Edit the Jenkinsfile

Read `references/jenkinsfile-matrix.md` first. The rules, shortest form:

- **Any JDK below the new baseline's minimum must change.** Mandatory. This is the 2.541 → 2.555
  step for Java 17.
- **Keep the platform list exactly as it is.** One Linux and one Windows is the norm, but
  **if the plugin does not test Windows, do not add Windows.** A Linux-only matrix is a decision
  somebody made; a baseline bump does not get to revisit it.
- **Two Linux rows means the plugin deliberately covers two JDKs** — usually a new Java version.
  Keep both rows, shifted onto the two newest supported versions. Do not collapse them into one.
- The conventional pair is the newest supported JDK on Linux and one step down on Windows
  (currently `linux/25` + `windows/21`).
- Leave `forkCount`, `useContainerAgent`, `timeout` and comments untouched.

```diff
   configurations: [
-    [platform: 'linux', jdk: 21],
-    [platform: 'windows', jdk: 17],
+    [platform: 'linux', jdk: 25],
+    [platform: 'windows', jdk: 21],
 ])
```

If the plugin builds on GitHub Actions instead, apply the same minimum rule to `java-version` in
`.github/workflows/`. If it has no CI configuration at all, say so in the PR rather than adding
one.

## Step 6 — Build locally

The JDK running Maven must itself satisfy the new baseline — `mvn verify` boots a real controller.
On a 2.555 baseline, a build on JDK 17 fails in the tests, and the error looks like a test problem.

```sh
java -version                       # must be >= the new baseline's minimum
mvn -B -ntp clean verify
```

Do not open a PR until `clean verify` is green. If `spotless.check.skip` is `false` in the pom, run
`mvn -B -ntp spotless:apply` first.

Then confirm the plan actually landed — the script must now report the target as current:

```sh
scripts/baseline-status.py; [ $? -eq 1 ] || echo "PLAN NOT FULLY APPLIED"
git diff --stat
```

Every bullet you are about to put in the PR body must correspond to a hunk in that diff.

## Step 7 — Fork, push, PR

You are already on `update-jenkins-baseline`, branched from `origin/$DEFAULT` in step 1. Never
assume a GitHub account — resolve the authenticated one:

```sh
ACCOUNT=$(gh api user --jq .login)                              # never hardcode an account
SLUG=$(gh repo view --json nameWithOwner --jq .nameWithOwner)   # e.g. jenkinsci/ant-plugin
REPO=${SLUG#*/}

# Resolve the fork's real name -- a fork made before an upstream rename keeps the OLD name,
# so $ACCOUNT/$REPO may not exist. gh prints the actual slug when the fork is already there.
FORK=$(gh repo fork "$SLUG" --clone=false --remote=false 2>&1 |
       grep -oE '[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+ already exists' | cut -d' ' -f1)
FORK=${FORK:-$ACCOUNT/$REPO}

git remote get-url fork >/dev/null 2>&1 ||
    git remote add fork "git@github.com:$FORK.git"     # SSH: an HTTPS helper may hold a different identity

git commit -am "<title>"
git push -u fork update-jenkins-baseline
gh pr create --repo "$SLUG" --base "$DEFAULT" --head "$ACCOUNT:update-jenkins-baseline" \
    --title "<title>" --body-file /tmp/pr-body.md --label dependencies
```

Pass `--base "$DEFAULT"` explicitly — a fork created earlier can carry a stale default branch, and
`gh` would target that.

**Label the PR `dependencies`.** It is the jenkinsci convention for dependency and baseline
updates, and it is what groups the PR correctly in the release draft. `gh pr create` fails outright
if the label does not exist in that repo, which would lose the PR you just built — so add it
afterwards instead when you are running unattended across many repos:

```sh
gh pr edit <n> --repo "$SLUG" --add-label dependencies ||
    echo "no 'dependencies' label in $SLUG -- left unlabelled"
```

Note the side effect if the plugin has JEP-229 CD enabled: a PR labelled `dependencies` (or
`chore`) does **not** trigger a release on merge. That is usually what you want for a baseline
bump, but say so if the maintainer is expecting one.

Title — this becomes the changelog entry, so name the version:

| Change | Title |
|---|---|
| Baseline only | `Update Jenkins baseline to 2.555.3` |
| Baseline + JDK matrix | `Update Jenkins baseline to 2.555.3 and require Java 21` |
| Baseline + parent bump | `Update Jenkins baseline to 2.555.3` (mention the parent in the body) |

Use the second form whenever the minimum Java rises: it is a user-visible requirement change and
belongs in the changelog, not buried in a diff.

Body: fill in `assets/pr-body.md`. It carries the Jenkins submitter checklist and the required
disclosure line — **do not remove or soften the disclosure, and do not claim a human reviewed the
change** when this skill ran unattended. Always spell out *why* the Jenkinsfile changed, with a
link to the Java support policy; without it the JDK bump reads as unrelated churn.

Confirm the PR is mergeable rather than assuming:

```sh
gh pr view <n> --repo "$SLUG" --json mergeable,mergeStateStatus
```

`CONFLICTING` means the branch point was wrong — go back to step 1.

## Step 8 — Watch CI and fix

```sh
gh pr checks --watch --repo "$SLUG" <pr-number>
```

On failure:

- A red `continuous-integration/jenkins/pr-head` or any check pointing at `ci.jenkins.io` →
  use the **`jenkins-build-failure-triage`** skill. It maps the check URL to the Jenkins job and
  pulls failing tests, error lines and static-analysis warnings without dumping the whole log.
- A red GitHub Actions check → `gh run view <run-id> --log-failed`.

Fix, `git push`, re-watch. Give up after 3 rounds and report what is still red rather than
thrashing. If the failure is a known flake (the triage skill reports this), re-run rather than
"fixing" it.

## Gotchas

- **A local checkout is guilty until proven current.** These clones can be months behind, and the
  remote may have been renamed `master` → `main`. Step 1 is not optional.
- **The Jenkinsfile is part of this change.** The single most common way a baseline bump goes red
  is a `jdk:` value the new baseline no longer supports — Java 17 against a 2.555 baseline. Jenkins
  does not warn; the controller does not start and the failure surfaces as a test error.
- **Do not add a Windows row.** If the matrix is Linux-only, keep it Linux-only. Adding Windows to
  a plugin whose tests were never run there produces failures that have nothing to do with the
  baseline and that the maintainer never asked for.
- **Do not drop a second Linux row.** Two Linux entries are deliberate JDK coverage, not
  duplication.
- **The BOM version and the BOM line move together.** Changing `bom-2.504.x` to `bom-2.555.x` while
  keeping the old `<version>` fails: that version predates the new line. Always take the version
  the script resolved.
- **The micro version is not always `.3`.** Historical LTS lines get their last release (`.3`); the
  currently active line gets `.1`. Copy the exact version the documentation recommends rather than
  assuming the suffix.
- **`requireUpperBoundDeps` is the normal failure after a bump**, and usually not caused by
  anything in your pom. Either a stale explicit `<version>` of yours (delete it, do not raise it by
  hand), or the new BOM raised a plugin dependency whose newer tree now conflicts with an old
  library elsewhere in it. `references/pom-recipes.md` has the second case worked through — the fix
  is to declare the API plugin at depth 1, versionless, not to add an `<exclusion>`.
- **A dependency the new BOM line dropped** surfaces as `'dependencies.dependency.version' is
  missing`. Pin that one explicitly — the BOM stopped managing it because it stopped releasing.
- **Bumping the baseline never adds implied plugin dependencies.** Anything newer than 2.356 is
  clear, so a bump only ever removes them. If a reviewer worries about detached plugins, that is
  the answer.
- **The newer core removes APIs, and that lands in `src`, not the pom.** A baseline bump can fail
  to *compile*. The two seen in this campaign:
  `javax.annotation.Nonnull` (JSR-305, gone from core) → `edu.umd.cs.findbugs.annotations.NonNull`,
  and `org.jvnet.hudson.test.Bug` (gone from the test harness) → `@Issue("JENKINS-nnnnn")`.
  These source edits are *required by* the bump, so they belong in the same PR — unlike the
  optional modernisation below. Say in the body which API forced each one.
- **Do not fold unrelated modernisation into the PR.** New APIs become available with a newer
  baseline and it is tempting to use them. A baseline bump should be reviewable in one screen;
  anything else is a follow-up.
- **The fork is not always named after the upstream repo.** `jenkinsci/azure-storage-plugin` was
  once `windows-azure-storage-plugin`, and a fork taken before the rename keeps the old name;
  pushing to `$ACCOUNT/$REPO` then fails with `Repository not found`. Resolve the slug from
  `gh repo fork` rather than composing it. Also prefer an SSH remote: an HTTPS credential helper
  can be authenticated as a different account than `gh api user` reports, which fails with a
  confusing 403 on push.
- **`mvn` must run on a supported JDK.** A JDK 17 local build against a 2.555 baseline fails in
  tests, not in the compiler, and the message points at the test rather than the JDK.

## Available scripts

- `scripts/baseline-status.py` — prints the current → target plan for a plugin checkout, resolving
  the recommended baselines, the Java support matrix, the latest BOM for the target line and the
  latest parent POM from the network. `--help` for options; `--target <line>` to force an older
  recommended baseline; `--json` for machine-readable output. Exit 0 = a bump is available,
  1 = already up to date, 2 = not a Jenkins plugin checkout, 4 = network or pom problem.

## References

- `references/pom-recipes.md` — read before editing `pom.xml`. The four pom shapes, multi-module
  handling, the parent POM rule, and what the bump can break in dependency resolution.
- `references/jenkinsfile-matrix.md` — read before editing `Jenkinsfile`. The Java support table,
  the conventional matrix, and the rules about platforms and second Linux rows.
- `assets/pr-body.md` — the PR body template. Fill the `{{...}}` placeholders.

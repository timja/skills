---
name: jenkins-plugin-commons-lang-migration
description: >-
  Migrates a Jenkins plugin off Apache Commons Lang 2 (org.apache.commons.lang.*) to the Java
  Platform, the commons-lang3-api plugin, or commons-text-api; verifies with a local Maven build,
  opens a pull request from a fork with an AI-assistance disclosure, and watches CI to green. Use
  when a Jenkins plugin still imports org.apache.commons.lang, when asked to migrate, upgrade, or
  remove Commons Lang 2, to adopt commons-lang3 or commons-text, or to turn on
  ban-commons-lang-2.skip — even if lang3 is never mentioned by name.
license: MIT
compatibility: >-
  Requires git, Maven, a JDK 17+, and the gh CLI authenticated against github.com with permission
  to fork. Network access to repo.jenkins-ci.org is needed to resolve the latest parent POM.
metadata:
  author: jenkinsci
  version: "1.0"
---

# Migrate a Jenkins plugin from Commons Lang 2 to Lang 3

Jenkins core still puts `commons-lang:commons-lang:2.6` on every plugin's classpath. It is EOL and
carries an unfixed advisory (GHSA-j288-q9x7-2f5v / CVE-2025-48924), so core is removing it
([jenkinsci/jenkins#16404](https://github.com/jenkinsci/jenkins/issues/16404),
[jenkinsci/jenkins#26105](https://github.com/jenkinsci/jenkins/pull/26105)). Plugins have to stop
consuming it first — by moving to plain Java or to the `commons-lang3-api` library plugin.

This skill runs the whole migration for one plugin unattended: sync → survey → decide → edit →
build → fork → PR → watch CI → fix. Work in the plugin checkout the user names, or the current
directory.

To find *which* plugins still consume Lang 2 — a candidate list for the campaign rather than one
migration — use the `jenkins-usage-in-plugins` skill with the pattern `org.apache.commons.lang.*`.

## Step 1 — Sync the checkout, then branch from the remote

**Do this before anything else.** Local clones go stale, and a survey of stale code produces a PR
that is either redundant or unmergeable. `global-build-stats-plugin#118` was opened against a local
`master` that predated the upstream commit which had already removed the import; it landed
conflicting and was closed. The local default branch may also still be `master` after the remote
was renamed to `main`.

Never survey or branch from the local default branch. Branch from the **remote** tip:

```sh
git status --porcelain                       # must be empty -- stop and report if not
git fetch origin --prune
git remote set-head origin --auto            # refresh after a master -> main rename

DEFAULT=$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name) ||
DEFAULT=$(git symbolic-ref --short refs/remotes/origin/HEAD | cut -d/ -f2-)

git switch -c commons-lang3 "origin/$DEFAULT"
```

That single `git switch` makes the state of the local default branch irrelevant. Remember
`$DEFAULT` — step 9 needs it for `gh pr create --base`.

If a `commons-lang3` branch already exists from an earlier attempt, delete it (`git branch -D`) and
recreate it from `origin/$DEFAULT` rather than reusing it.

## Step 2 — Survey

```sh
scripts/survey-commons-lang.sh          # from the plugin checkout
```

It prints every `org.apache.commons.lang.*` symbol with its call-site count and a main/test split,
whether `commons-lang3-api` / `commons-text-api` are already declared, the parent POM version, and
a recommended strategy.

**Exit code 1 means nothing to do.** After step 1 that is a real answer, not a bug: someone else
migrated the plugin already. Say so and stop — do not open a PR.

It separately reports two categories that an import-only rename silently misses, because neither
has an `import` line and neither is visible to the enforcer rule in step 6:

- **fully-qualified references inside `.java` files**, e.g.
  `org.apache.commons.lang.exception.ExceptionUtils.getStackTrace(t)` written inline;
- **references in resources** — `.jelly`, `.groovy`, `.template`, `.properties`
  (`email-ext-plugin#630` had to patch `groovy-html.template`).

Both print with `!!` markers. Treat them as required work, not warnings.

## Step 3 — Choose the strategy

```
Rewrite in plain Java and add NO dependency when the usages are:
  isBlank / isNotBlank / isEmpty / isNotEmpty / equals / startsWith / endsWith
  join / repeat / left / EMPTY / defaultString / defaultIfEmpty / trimToNull
  substringBefore / length, or ObjectUtils.equals
  -> This is the DEFAULT. It covers most plugins and leaves pom.xml untouched.

Add io.jenkins.plugins:commons-lang3-api when you need something with no clean
JDK equivalent:
  SystemUtils, time.FastDateFormat, Validate, ClassUtils.getAllInterfaces,
  RandomStringUtils, exception.ExceptionUtils, StringUtils.abbreviate,
  stripEnd/stripStart, isAnyEmpty
  -- or when the call-site count makes a hand rewrite unreviewable (~20+),
  -- or when the plugin ALREADY declares commons-lang3-api (then a package
     rename is the smaller, more consistent diff -- see github-plugin#428).

Add io.jenkins.plugins:commons-text-api for:
  StringEscapeUtils, WordUtils
  Go straight there. NEVER land on org.apache.commons.lang3.StringEscapeUtils
  -- it is deprecated, and credentials-plugin needed a second PR (#644) to
  undo exactly that mistake.

Hybrid: rewrite src/main natively but keep lang3 in tests with <scope>test</scope>
  when tests are the only nontrivial consumer (workflow-cps#1066).
```

A plugin can mix these — native for the trivial call sites, `commons-lang3-api` for the two that
need it. Prefer one coherent story per plugin over a per-file coin flip.

## Step 4 — Edit the sources

Apply the replacements in `references/api-mapping.md`. It has the full old→new table with the
semantic caveat for each row and the verbatim before/after hunks from the campaign PRs for the
non-obvious ones.

**Rewrite every reference, not every import.** Renaming `import` lines is the easy half. Also fix:

- fully-qualified call sites in `.java` files, which have no import at all;
- fully-qualified references in resources.

Either replace the fully-qualified name in place, or add a `lang3` import and shorten the call —
what `amazon-ecr-plugin` ended up with:

```java
 import org.apache.commons.lang3.StringUtils;
+import org.apache.commons.lang3.exception.ExceptionUtils;
...
-    String fullStackTrace = org.apache.commons.lang.exception.ExceptionUtils.getStackTrace(new Throwable());
+    String fullStackTrace = ExceptionUtils.getStackTrace(new Throwable());
```

After editing: delete imports that are now unused, and remove the blank line each one leaves
behind. Several campaign PRs shipped stray blank lines and broken indentation — don't add to that.

## Step 5 — Edit pom.xml

Follow `references/pom-recipes.md`. In short: the dependency is versionless because the Jenkins
plugin BOM manages it, and it is always the `commons-lang3-api` **plugin**, never
`org.apache.commons:commons-lang3` directly.

```xml
<dependency>
  <groupId>io.jenkins.plugins</groupId>
  <artifactId>commons-lang3-api</artifactId>
</dependency>
```

Multi-module plugins get the dependency in **each module that needs it**, not the aggregator
(`pipeline-model-definition#812`). Match the surrounding indentation and keep the `<dependencies>`
list in whatever order it already uses.

### Never bundle the library — bump the plugin instead

`org.apache.commons:commons-lang3` as a direct dependency is **not an acceptable fallback**, not
even with an explicit version and not even when the enforcer happens to allow it on an old
parent. Bundling shades the classes into that one plugin's HPI, so the JVM ends up with several
copies at different versions instead of the single one `commons-lang3-api` provides — which is
the whole reason the API plugin exists.

An old baseline is the usual excuse for bundling; it is not a reason. If the plugin is too old
for `commons-lang3-api`, **raise the parent POM and `jenkins.version`** until it is, exactly as
in step 6. `gerrit-code-review-plugin#90` bundled `commons-lang3` 3.12.0 (an old release chosen
only to satisfy `EnforceBytecodeVersion` on a Java 8 baseline) and had to be redone as a parent
and baseline bump. If the bump is genuinely impossible — a hard dependency on a removed API, or a
Jakarta migration too large for this change — then rewrite in plain Java per step 3 and say so in
the PR. Do not bundle.

## Step 6 — Turn on the enforcer ban

Add to `<properties>` so the plugin cannot regress:

```xml
<ban-commons-lang-2.skip>false</ban-commons-lang-2.skip>
```

This needs parent `org.jenkins-ci.plugins:plugin` >= `6.2116.v7501b_67dc517`. Check the current
parent; if it is older, bump it to the latest release:

```sh
curl -s "https://repo.jenkins-ci.org/api/search/latestVersion?g=org.jenkins-ci.plugins&a=plugin"
```

Do not hardcode a version — resolve it. If the bump drags in unrelated failures that are not
fixable within this change, revert the bump, drop the property, and note in the PR body that the
enforcer flag was left off.

## Step 7 — Build locally

```sh
mvn -B -ntp -DskipTests compile     # fast loop: enforcer runs at process-sources
mvn -B -ntp clean verify            # the real gate, before opening the PR
```

If `spotless.check.skip` is `false` in the pom, run `mvn -B -ntp spotless:apply` before the final
verify. Do not open a PR until `clean verify` is green.

## Step 8 — Prove the migration is complete

**A green build is not evidence that the migration is done.** The enforcer rule only inspects
`import` statements, so fully-qualified references pass it. `amazon-ecr-plugin#222` merged with the
rule enabled, the build green, and two live
`org.apache.commons.lang.exception.ExceptionUtils.getStackTrace(...)` calls still in the source —
found by a reviewer, fixed in a follow-up commit. Do not repeat that.

Re-run the survey. It must exit 1:

```sh
scripts/survey-commons-lang.sh; [ $? -eq 1 ] || echo "STILL HAS COMMONS LANG 2 USAGE"
```

or directly:

```sh
git grep -n 'org\.apache\.commons\.lang\.' -- src   # must print nothing
```

Then check the diff against what you are about to claim:

```sh
git diff --stat
```

Every bullet in the PR body must correspond to a hunk in that diff. If a change you described did
not land, go back to step 4 — do not soften the wording to match the diff.

## Step 9 — Fork, push, PR

You are already on `commons-lang3`, branched from `origin/$DEFAULT` in step 1. Never assume a
GitHub account — resolve the authenticated one:

```sh
ACCOUNT=$(gh api user --jq .login)                              # never hardcode an account
SLUG=$(gh repo view --json nameWithOwner --jq .nameWithOwner)   # e.g. jenkinsci/ant-plugin
REPO=${SLUG#*/}

gh repo fork "$SLUG" --clone=false --remote=false               # no-op if the fork exists
git remote get-url fork >/dev/null 2>&1 ||
    git remote add fork "https://github.com/$ACCOUNT/$REPO.git"

git commit -am "<title>"
git push -u fork commons-lang3
gh pr create --repo "$SLUG" --base "$DEFAULT" --head "$ACCOUNT:commons-lang3" \
    --title "<title>" --body-file /tmp/pr-body.md
```

Pass `--base "$DEFAULT"` explicitly — a fork created earlier can carry a stale default branch, and
`gh` would target that.

Commit message = the PR title. One commit is enough; do not split the pom change from the source
change.

After creating it, confirm the PR is actually mergeable rather than assuming:

```sh
gh pr view <n> --repo "$SLUG" --json mergeable,mergeStateStatus
```

`CONFLICTING` means the branch point was wrong — go back to step 1, re-fetch, and rebuild the
branch on the current `origin/$DEFAULT`.

Title, by strategy (these are the campaign's own titles — reuse them, they become changelog
entries):

| Strategy | Title |
|---|---|
| Native Java only | `Migrate from Commons Lang to native Java Platform functionality` |
| Native, small | `Remove usages of Commons Lang 2` |
| Lang 3 | `Migrate from Commons Lang 2 to Commons Lang 3` |
| Lang 3 + Commons Text | `Migrate Commons Lang from 2 to 3 and StringEscapeUtils to Commons Text` |

Body: fill in `assets/pr-body.md`. It carries the Jenkins submitter checklist and the required
disclosure line — **do not remove or soften the disclosure, and do not claim a human reviewed the
change** when this skill ran unattended.

## Step 10 — Watch CI and fix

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

- **A local checkout is guilty until proven current.** These clones can be months or years behind,
  and the remote may have been renamed `master` → `main` since. Surveying stale code yields a PR
  that duplicates work already merged and conflicts on arrival —
  `global-build-stats-plugin#118` was closed for exactly that. Step 1 is not optional, and
  `git switch -c commons-lang3 origin/$DEFAULT` is what makes the local branch's state irrelevant.

The rest of these compile fine and break at runtime.

- **`StringUtils.split(s)` splits on any whitespace and collapses runs.** The rewrite is
  `s.split("\\s+")`, not `s.split(" ")`. And `String.split` takes a **regex** — escape a separator
  containing any of `. | \ [ ( ) * + ? $ ^ { }`.
- **`trimToNull` flips the guard.** `s.trim()` returns `""` where `trimToNull` returned `null`, so
  `if (x != null)` has to become `if (!x.isEmpty())`.
- **`StringUtils.join(Object[], sep)` renders null elements as `""`.** `String.join` throws NPE and
  `Collectors.joining` produces the literal `"null"`. Preserve with
  `.map(v -> v == null ? "" : v.toString())`.
- **`left` / `abbreviate` → `substring` breaks surrogate pairs.** This shipped a real regression in
  `workflow-durable-task-step#475` (corrupted `flowNodeStore.xml`). Use
  `codePoints().limit(n)` and rebuild the string, or delete the truncation if it has no business
  reason.
- **`ClassUtils.isAssignable(a, b)` → `b.isAssignableFrom(a)` reverses the arguments** and loses
  autoboxing-aware widening.
- **`ObjectUtils.equals` and `IllegalClassException` do not exist in lang3.** Use `Objects.equals`
  and a hand-written `IllegalArgumentException`.
- **A green compile does not prove the dependency is declared.** lang3 leaks in transitively via
  `commons-text-api`, `configuration-as-code` and other optional plugin dependencies —
  `matrix-auth#178` was misled by exactly this. If you use lang3, declare `commons-lang3-api`
  explicitly.
- **The enforcer only scans `import` statements — in `.java` files.** Two whole categories slip
  through it: fully-qualified references written inline in Java
  (`org.apache.commons.lang.exception.ExceptionUtils.getStackTrace(t)`), and anything in `.groovy`,
  `.jelly`, `.template` or `.properties`. `ban-commons-lang-2.skip=false` plus a green build
  therefore proves nothing on its own — this is exactly how `amazon-ecr-plugin#222` shipped
  incomplete. Step 2 finds both; step 8 re-checks before you commit.
- **`StringUtils.isEmpty(System.getProperty(x))`** usually wants `SystemProperties.getBoolean` or
  `Boolean.getBoolean` instead of a literal translation (jglick, `workflow-cps#1066`).
- **Don't blindly expand null checks.** If `isBlank(field)` is really asking "was this ever
  written?", the better fix is often to make the writer produce a predictable value. Flag it in the
  PR rather than silently churning every reader.

## Available scripts

- `scripts/survey-commons-lang.sh` — surveys a plugin checkout for Commons Lang 2 usage and
  recommends a strategy. `--help` for options; `--json` for machine-readable output. Exit 0 =
  usages found, 1 = clean, 2 = not a Jenkins plugin checkout.

## References

- `references/api-mapping.md` — read before editing any source file. Full old→new mapping for the
  native, lang3 and commons-text routes, with the semantic caveats.
- `references/pom-recipes.md` — read before editing `pom.xml`. The four dependency recipes, the BOM
  requirement, the enforcer rule and its parent-POM floor.
- `assets/pr-body.md` — the PR body template. Fill the `{{...}}` placeholders.

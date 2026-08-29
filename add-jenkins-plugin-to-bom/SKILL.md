---
name: add-jenkins-plugin-to-bom
description: >-
  Adds a plugin to the Jenkins plugin bill of materials (jenkinsci/bom) by resolving its exact
  groupId, artifactId and version from the update centre, checking it against the repository's
  inclusion criteria, and inserting the two sorted dependency entries into bom-weekly/pom.xml and
  sample-plugin/pom.xml. Use when asked to add, include or manage a plugin in the bom, to put a
  plugin in the managed set, to get a plugin covered by plugin compatibility testing, or when
  working in a bom checkout on a branch named after a plugin — the addition is two five-line hunks
  and getting the groupId or the sort position wrong is the usual way it goes wrong.
license: MIT
compatibility: >-
  Requires Python 3.8+ and network access to plugins.jenkins.io and updates.jenkins.io, plus a
  checkout of https://github.com/jenkinsci/bom. Maven and a JDK 17+ are needed only for the
  optional `mvn spotless:apply` step and for the verification commands this skill hands back.
metadata:
  author: jenkinsci
  version: "1.0"
---

# Add a plugin to the Jenkins plugin BOM

[`jenkinsci/bom`](https://github.com/jenkinsci/bom) manages the versions of a set of plugins so
that dependents do not have to. Its second purpose is plugin compatibility testing: the managed set
is what PCT runs against, so plugins are added for coverage even when nothing depends on them.
`CONTRIBUTING.md` sets the bar for what belongs.

Mechanically the change is small and always the same shape — one `<dependency>` in
`bom-weekly/pom.xml` with a version, one in `sample-plugin/pom.xml` without, both in sorted
position, `git diff --stat` showing exactly five added lines per file. What is not mechanical is
the groupId (unguessable), the sort position (a function of that groupId), the transitive plugins
that must be managed alongside, and whether an old LTS line needs a pinned-down version.
`scripts/plugin-info.py` answers all four before anything is edited.

**This skill stops at the pom edits.** It does not build, commit, branch, push or open a pull
request. Step 5 reports the diff and hands back the commands to run.

## Step 1 — Resolve the plugin

Run from the bom checkout, using the plugin's short name as the update centre knows it:

```sh
scripts/plugin-info.py hashicorp-vault-plugin
```

**Never hand-write the GAV.** The output's first line is authoritative:

```
GAV       com.datapipe.jenkins.plugins:hashicorp-vault-plugin:384.vda_86ec66c537
```

Exit 1 means the plugin is already in `bom-weekly/pom.xml`. That is a real answer — say so and
stop. Exit 2 means no such plugin in the update centre; check the short name (it is the last
segment of the `plugins.jenkins.io/<name>` URL, and it is not always the repository name) rather
than guessing a GAV by hand.

Pass `--bom-dir` if the working directory is not the checkout, and `--json` for the same data
machine-readable.

## Step 2 — Check it belongs

`CONTRIBUTING.md:15-42` sets the bar. A plugin qualifies on being critical — in the
suggested-plugins list, in the top 100 or 250, or above 10,000 (or 1,000) users — **and** on
having an active maintainer who can cut releases when PCT finds something. That second half is
skipped most often:
a critical plugin with no maintainer is explicitly called out as the bad case, because BOM failures
then have nobody to fix them.

The script reports the install count, the maintainers, the last release date and the security
warnings. An **active** security warning is a stop: raise it rather than adding the plugin.

If the plugin misses the bar, say which criterion it misses and ask before editing. Do not add it
silently — the maintenance cost lands on the BOM maintainers, not the requester.

## Step 3 — Add the entry to `bom-weekly/pom.xml`

Only `bom-weekly` gets the new plugin, whatever LTS lines exist. Insert into
`<dependencyManagement><dependencies>` at the position the script printed:

```xml
      <dependency>
        <groupId>com.datapipe.jenkins.plugins</groupId>
        <artifactId>hashicorp-vault-plugin</artifactId>
        <version>384.vda_86ec66c537</version>
      </dependency>
```

Two variants need `references/pom-anatomy.md`: a plugin that publishes a test-jar needs a version
property plus a `<classifier>tests</classifier>` entry, and a plugin too new for an old line needs
a pinned override in that line's own pom — the script's last line says which lines, and with which
version.

If the script listed unmanaged dependencies, add each of them here too, same recipe. They are
exactly what `check.groovy` would fail on later.

## Step 4 — Add the entry to `sample-plugin/pom.xml`

The same groupId and artifactId, **no version** (it comes from the BOM), `test` scope, same sorted
position within the test-scoped block:

```xml
    <dependency>
      <groupId>com.datapipe.jenkins.plugins</groupId>
      <artifactId>hashicorp-vault-plugin</artifactId>
      <scope>test</scope>
    </dependency>
```

Add the new plugin and nothing else. The transitive plugins from step 3 do **not** go here — they
arrive on the classpath by themselves, and the sample is meant to look like a real plugin.

## Step 5 — Sort, then hand off

```sh
mvn spotless:apply          # fixes placement and formatting in both poms
git diff --stat             # expect two files, 5 lines each
```

Report the diff. Then hand back the verification commands, which this skill does not run — the
first is the one that matters, since it is what a pull request runs:

```sh
mvn -B -ntp clean install                               # check.groovy + enforcer run here
PLUGINS=<short-name> TEST=InjectedTest bash local-test.sh
PLUGINS=<short-name> LINE=2.541.x bash local-test.sh    # oldest line
```

Mention that a new plugin needs a full PCT run: the `full-test` label on the pull request, or a
committed `full-test` marker file for anyone without triage permission —
which must be `git rm`'d before the PR leaves draft, or the `checks` stage fails
(`Jenkinsfile:175-182`).

## Gotchas

- **Never guess the groupId.** `hashicorp-vault-plugin` is `com.datapipe.jenkins.plugins`, not
  `org.jenkins-ci.plugins`; `groovy-postbuild` is `org.jvnet.hudson.plugins`, which sorted it to
  the very end of the list in `f48bc851`. The groupId determines the insert position in both files,
  so a guess here is wrong twice.
- **Only `bom-weekly/pom.xml` gets the new plugin.** The LTS BOMs import the next-newer line with
  `<scope>import</scope>` and carry overrides only, so a weekly addition is already present in every
  line. Touch a `bom-2.x/pom.xml` solely to pin a version *down*.
- **`sample-plugin/pom.xml` sorts by scope before groupId.** Its short compile-scoped block sits
  above the long test-scoped list; a new entry joins the test block, not the top of the file.
- **Unmanaged transitive plugins fail the build, not the PR review** — `Plugin dependency on X is
  not from dependencyManagement` (`check.groovy:60`). Add X to `bom-weekly` as well. The script
  lists these up front; optional dependencies are not transitive and do not count.
- **The sort check is skipped on `2.n.x` profiles** (`check.groovy:20-21`), so a mis-sorted entry
  surfaces only on the weekly build. Run `mvn spotless:apply` and do not hand-place entries.
- **A plugin too new for an old baseline gets a pin, not a downgrade.** `8f8aade5` added
  `saferestart` `102.v4dc1b_9636a_ee` to weekly and `101.vc7fa_8ca_dd18b_` to the old line. Lowering
  the weekly version instead penalises every current user of the BOM.
- **PCT does not run on a plain pull request** (`Jenkinsfile:112`). A green check on a new-plugin PR
  proves the poms are consistent and nothing about compatibility — that is what `full-test` is
  for.
- **`bom-2.504.x/`, `bom-2.516.x/` and `bom-2.528.x/` are untracked leftovers on disk**, not
  modules; the root `pom.xml` lists only weekly, 2.568.x, 2.555.x and 2.541.x. Editing them does
  nothing.
- **The plugin short name is not always the artifactId**, and PCT's `PLUGINS=` wants the short name
  while the poms want the artifactId. The script prints both halves of the GAV; take the
  `PLUGINS=` value from the update centre name you looked up.

## Available scripts

- `scripts/plugin-info.py` — resolves one plugin for addition: GAV, eligibility numbers, sort
  position in both poms, unmanaged non-optional dependencies, and a per-line pin verdict.
  `--help` for options, `--json` for machine-readable output, `--refresh` to re-download the cached
  update-centre index. Read-only: it never modifies the checkout. Exit 0 = ok, 1 = already managed,
  2 = no such plugin, 3 = bad arguments, 4 = environment problem.

## References

- `references/pom-anatomy.md` — read before editing either pom. The four XML recipes (plain entry,
  test-jar entry, LTS pin, transitive fallout), the sorting rules and what enforces them, and a
  table mapping each build failure message to its cause.

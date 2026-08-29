---
name: enable-jenkins-plugin-cd
description: >-
  Enables JEP-229 continuous delivery on a Jenkins plugin by adding .github/workflows/cd.yaml,
  setting up incrementals in .mvn/, converting pom.xml to a generated ${changelist} version,
  dropping Release Drafter config, and preparing the cd.enabled change for
  jenkins-infra/repository-permissions-updater. Use when asked to enable CD or automatic releases
  on a plugin, to adopt JEP-229, to stop releasing by hand with mvn release:prepare, to set up
  release drafting, or when a maintainer asks why merging a pull request did not publish anything —
  a merged PR labelled chore or dependencies never releases, and that is the usual surprise.
license: MIT
compatibility: >-
  Requires git, Python 3.8+, Maven and a JDK 17+ in the plugin checkout, plus network access to
  raw.githubusercontent.com for the workflow template and to repo.jenkins-ci.org for the Maven
  build. A checkout of https://github.com/jenkins-infra/repository-permissions-updater is optional;
  without one the script reads the permissions file over HTTPS, and `--offline` skips it entirely.
metadata:
  author: jenkinsci
  version: "1.0"
---

# Enable continuous delivery for a Jenkins plugin

[JEP-229](https://github.com/jenkinsci/jep/blob/master/jep/229/README.adoc) replaces
`mvn release:prepare` and a maintainer's personal Artifactory credentials with a GitHub Actions
workflow: merge a labelled pull request, let ci.jenkins.io go green, and the plugin publishes
itself with a version derived from the commit. Release notes are drafted from the pull request
labels. Nobody edits a version number again.

Turning it on is two pull requests. The first, against the plugin repository, adds
`.github/workflows/cd.yaml`, sets up [incrementals](https://github.com/jenkinsci/incrementals-tools)
in `.mvn/`, and rewrites the `<version>` in `pom.xml` to a generated one. The second, against
[`jenkins-infra/repository-permissions-updater`](https://github.com/jenkins-infra/repository-permissions-updater),
adds two lines to the plugin's permissions file; merging it pushes `MAVEN_USERNAME` and
`MAVEN_TOKEN` into the repository, and releases only work after that.

The edits are mechanical. What goes wrong is invisible until a release silently does not happen:
the wrong one of the three versioning options, a leftover `<project.build.outputTimestamp>`, an
`<scm><tag>` that is not `${scmTag}`, no ci.jenkins.io check named exactly `Jenkins`, or a merged
pull request whose label is not in the interesting set.

**This skill stops at the edits on a feature branch.** It does not commit, push, open pull requests,
or touch the permissions-updater checkout. Step 11 reports the diff and hands back the commands and
the pull request text for the maintainer to run.

## Step 1 — Check the starting state

Run from the plugin checkout:

```sh
scripts/cd-status.py
```

Exit 1 means the plugin is already fully CD-enabled. That is a real answer — say so and stop rather
than editing anything. Exit 2 means this is not a Jenkins plugin checkout; check the directory.

The output names the versioning option the pom currently matches, whether a `Jenkinsfile` exists,
and a checklist saying which of steps 3–10 are outstanding. **Do the outstanding ones only.** Many
plugins already have incrementals from the archetype and need nothing but steps 4, 6, 7 and 10.

`--dir` points at another checkout, `--rpu-dir` at a permissions-updater checkout, `--offline`
skips the network, `--json` gives the same data machine-readable.

A missing `Jenkinsfile` is a stop: without a ci.jenkins.io build there is no `Jenkins` check, and
the automatic trigger can never fire. Raise it before doing the rest.

## Step 2 — Branch

```sh
git switch main || git switch master
git pull --ff-only
git switch -c enable-cd
```

Never edit the default branch. The hosting team reviews this change, and the permissions-updater
pull request links to it.

## Step 3 — Bootstrap incrementals, if the checklist asks for it

Three things, all in `references/pom-recipes.md` section 4 verbatim: `.mvn/extensions.xml`
declaring `io.jenkins.tools.incrementals:git-changelist-maven-extension`, `<tag>${scmTag}</tag>`
inside `<scm>`, and the removal of `<project.build.outputTimestamp>`.

Plugins generated from a recent `jenkinsci/archetypes` already have all of it, which is why the
script checks rather than assuming.

## Step 4 — Add the workflow

```sh
mkdir -p .github/workflows
curl --silent --show-error --location --output .github/workflows/cd.yaml \
  https://raw.githubusercontent.com/jenkinsci/.github/master/workflow-templates/cd.yaml
git add .github/workflows/cd.yaml
```

Leave it as fetched. The template ships commented alternatives inside it: use case #1 is the
default — any green Jenkins build on the default branch releases if there is something interesting
to release. Use case #2 makes `check_run` runs validate-only, so releases happen solely on manual
dispatch; switch to it only if the maintainer asks for that, by uncommenting the second
`validate_only:` line and commenting the first.

## Step 5 — Remove Release Drafter config

```sh
git rm .github/release-drafter.y*ml .github/workflows/release-drafter.y*ml
```

The workflow drafts release notes itself using the org-wide config in `jenkinsci/.github`, so a
per-repository copy only makes the categories drift from the ones
`interesting-category-action` greps for. Tell the maintainer to remove the Release Drafter GitHub
App from the repository settings too, or it keeps drafting a competing release.

## Step 6 — Write `.mvn/maven.config`

Exactly these three lines, and nothing else:

```
-Pconsume-incrementals
-Pmight-produce-incrementals
-Dchangelist.format=%d.v%s
```

The third is the one that is usually missing on a plugin that already had incrementals — without
it, the released version has no `.v<sha>` suffix.

## Step 7 — Convert the version in `pom.xml`

| The plugin | Option | `<version>` |
|---|---|---|
| is a normal plugin | A | `${changelist}` |
| has a maintainer who wants a prefix they bump by hand | B | `${revision}.${changelist}` |
| wraps an external component and shows its version | C | `${revision}-${changelist}` |

Default to **A** and say so; only take B or C if the pom or the maintainer already implies it —
`custom-folder-icon-plugin` is a real B, with `<revision>2</revision>`.

The hunks are in `references/pom-recipes.md` sections 1–3. Two removals get forgotten: `<revision>`
must go under option A, and `<project.build.outputTimestamp>` must go under all three.
`<changelist>999999-SNAPSHOT</changelist>` is correct as written — it sorts above any release, so a
locally built snapshot always wins over an installed one.

## Step 8 — Dependabot

**Skip this step entirely if Renovate is configured** — the script reports that. Otherwise add the
GitHub Actions ecosystem to `.github/dependabot.yml` so `cd.yaml` keeps getting updated:

```yaml
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: monthly
```

If the file does not exist at all, create it with the Maven ecosystem too:

```yaml
# https://docs.github.com/code-security/dependabot/dependabot-version-updates/configuring-dependabot-version-updates
---
version: 2
updates:
  - package-ecosystem: maven
    directory: /
    schedule:
      interval: monthly
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: monthly
```

## Step 9 — Verify locally

```sh
mvn validate help:evaluate -Dexpression=project.version
mvn validate help:evaluate -Dexpression=project.version -Dset.changelist -Dignore.dirt
```

The first prints the snapshot version, the second the version the next release would carry. Check
both against the option that was chosen:

| Option | snapshot | release |
|---|---|---|
| A | `999999-SNAPSHOT` | `123.vabcdef456789` |
| B | `2.999999-SNAPSHOT` | `2.321.vabcdef456789` |
| C | `4.0.0-999999-SNAPSHOT` | `4.0.0-123.vabcdef456789` |

A release version with no `.v<sha>` means `changelist.format` is missing; a literal `${changelist}`
means the extension did not load. Both map back to step 3 or 6 — see the table at the end of
`references/pom-recipes.md`.

Then build once for real: `mvn -B -ntp clean verify`.

## Step 10 — Prepare the permissions change, do not file it

The script printed the permissions file — `permissions/plugin-<name>.yml`, named after the
artifactId, not always the repository. The change is two lines appended at the end, exactly as in
commit `028627ae`, "Enable CD on docker-slaves":

```yaml
cd:
  enabled: true
```

Before handing it over, check two things and report them:

- **`developers:` must be non-empty.** With no maintainer listed, CD publishes nothing. That is
  deliberate, not a bug.
- **CD is exclusive by default** — the listed maintainers lose the ability to release by hand.
  `exclusive: false` keeps both routes open, and is worth mentioning to a maintainer who releases
  other artifacts from the same repository.

Enabling CD also grants release ability to **every committer to the repository and every deploy
key**, not just the listed developers. Say this. Ask the maintainer to audit collaborators and
deploy keys before filing.

## Step 11 — Hand off

```sh
git status
git diff --stat
```

Report the diff, then hand back the commands, which this skill does not run:

```sh
git add -A && git commit -m "Enable JEP-229 continuous delivery"
git push -u origin enable-cd
gh pr create --fill
```

And for the second pull request, in a `repository-permissions-updater` checkout: add the `cd:`
block to `permissions/plugin-<name>.yml`, commit as `Enable CD on <plugin>`, and link the plugin
pull request in the description. Finish by naming what happens next: once that merges,
`MAVEN_USERNAME` and `MAVEN_TOKEN` appear at
`https://github.com/jenkinsci/<repo>/settings/secrets/actions`, and the first labelled merge after
that releases.

## Gotchas

- **A merged pull request labelled `chore`, `dependencies`, `documentation`, `tests` or
  `localization` will not release.** `interesting-category-action` defaults to the regexp
  `[💥🚨🎉🐛⚠🚀👷]|:(boom|tada|construction_worker):`, which covers only breaking, removed,
  major-*, deprecated, enhancement/feature/rfe, bug/fix and developer. The wider list on the
  jenkins.io CD page is wrong. Use `developer` when unsure; a manual `workflow_dispatch` is always
  treated as interesting, which is how accumulated dependency updates get shipped.
- **The CI check must be named exactly `Jenkins`.** `verify-ci-status-action/run.sh` compares
  `check_run.name` against that default, which `cd.yaml` never overrides, and also requires
  `check_run.head_sha == GITHUB_SHA`. A plugin with no `Jenkinsfile`, or one ci.jenkins.io does not
  index, can never release automatically — every run reports `wrong-check`.
- **A green workflow run is not a release.** `validate` runs on every completed check; `release` is
  a separate job gated on `should_release`. Look for a green **release** job, and read the "Job
  Filter Summary" in the step summary, which prints which gate said no.
- **Enabling CD hands release rights to every committer and every deploy key**, not just the
  `developers:` list (`repository-permissions-updater/README.md`). The maintainer list stays the
  security and governance contact either way.
- **CD is exclusive unless you say otherwise.** `cd: {enabled: true}` alone takes manual release
  ability away from the listed maintainers; add `exclusive: false` to keep it.
- **`<project.build.outputTimestamp>` must be deleted.** It pins a literal timestamp that fights
  the reproducible one the git-changelist extension derives from the commit.
- **`<tag>${scmTag}</tag>` is not optional.** Without it the released pom's `<scm>` points at
  whatever was hard-coded, usually `HEAD`, and the release is not traceable to a commit.
- **Releases fail at upload until the permissions pull request merges.** 401 Unauthorized means the
  repository secrets expired — file an issue at
  [jenkins-infra/helpdesk](https://github.com/jenkins-infra/helpdesk/issues/new/choose). 403
  Forbidden means either the `paths:` in the permissions file does not cover the groupId, or that
  version already exists; released versions are never overwritten.
- **A breaking change needs `<hpi.compatibleSinceVersion>`** in the same pull request, set to the
  next version — obtain it from
  `mvn validate help:evaluate -Dexpression=project.version -Dset.changelist`, and round up.
- **`999999-SNAPSHOT` is correct, not a typo.** It sorts above every real release, so a local build
  always beats an installed one.
- **The permissions file is named after the artifactId, not the repository.**
  `jenkinsci/active-choices-plugin` is `permissions/plugin-uno-choice.yml`. The script resolves it
  from the `github:` field rather than guessing.

## Available scripts

- `scripts/cd-status.py` — inspects one plugin checkout and reports the GAV, the versioning option
  the pom currently matches, incrementals and workflow readiness, Dependabot versus Renovate,
  whether a `Jenkinsfile` exists, and the permissions file's `cd:` block and `developers:` list;
  then prints a per-step checklist. `--help` for options, `--dir` for another checkout, `--rpu-dir`
  for a permissions-updater checkout, `--offline` to skip the network, `--json` for
  machine-readable output. Read-only: it never modifies the checkout. Exit 0 = work outstanding,
  1 = already fully CD-enabled, 2 = not a plugin checkout, 3 = bad arguments, 4 = environment
  problem.

## References

- `references/pom-recipes.md` — read before editing `pom.xml` or `.mvn/`. The three versioning
  options as verbatim diffs with the versions each produces, the incrementals bootstrap, the
  `hpi.compatibleSinceVersion` recipe, the manual-release fallback, and a table mapping each
  symptom to the file that caused it.
- `references/release-triggers.md` — read when a merge produced no release, or before promising a
  maintainer that some label will ship. The full label → category → releases-or-not table, the four
  conditions on the `Jenkins` check, what the "Job Filter Summary" prints, and a symptom → cause →
  fix table.

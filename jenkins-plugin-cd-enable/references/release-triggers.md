# What actually triggers a release

Read when a pull request merged, CI went green, and no release appeared. Almost every report of
"CD is broken" is one of the four gates below saying no.

## 1. The workflow chain

`.github/workflows/cd.yaml` in the plugin is a thin caller. The work is in
[`jenkins-infra/github-reusable-workflows`](https://github.com/jenkins-infra/github-reusable-workflows)
`.github/workflows/maven-cd.yml@v1`, which has two jobs:

- **`validate`** — runs `jenkins-infra/verify-ci-status-action`, then Release Drafter, then
  `jenkins-infra/interesting-category-action`. It sets
  `should_release = validate_only == 'false' && ci_status == 'success' && interesting == 'true'`.
- **`release`** — `needs: [validate]`, `if: needs.validate.outputs.should_release == 'true'`,
  and runs `jenkins-infra/jenkins-maven-cd-action` with `MAVEN_USERNAME` / `MAVEN_TOKEN`.

`validate` prints a **Job Filter Summary** to the step summary with `VALIDATE_ONLY`, `CI_STATUS`,
`INTERESTING_CATEGORY` and the resulting `SHOULD_RELEASE`. Read that first — it names the gate that
said no, and saves guessing.

A green tick on the workflow run means nothing on its own. A real release shows a green **release**
job; a skipped one shows `validate` alone.

## 2. Gate one — the CI check

`verify-ci-status-action` (`run.sh`) on a `check_run` event requires all four of:

| condition | failure output |
|---|---|
| `check_run.name` equals `Jenkins` | `wrong-check` |
| `check_run.status` is `completed` | `not-completed` |
| `check_run.conclusion` is `success` | `check-failed` |
| `check_run.head_sha` equals `GITHUB_SHA` | `unexpected-commit` |

The check name defaults to `Jenkins` and the plugin's `cd.yaml` does not override it. That is the
check ci.jenkins.io publishes, so a repository with **no `Jenkinsfile`, or one not indexed by
ci.jenkins.io, can never release automatically** — every other check run is `wrong-check`.

On `workflow_dispatch` the action instead queries the completed check runs for `GITHUB_SHA` and
looks for a successful one named `Jenkins`, so the same requirement holds for manual runs.

## 3. Gate two — an interesting category

Release Drafter builds a draft release named `next` from the labels of the merged pull requests.
`interesting-category-action` then greps that draft body for its `INTERESTING_CATEGORIES` regexp,
which `cd.yaml` does not override:

```
[💥🚨🎉🐛⚠🚀👷]|:(boom|tada|construction_worker):
```

Mapping those emoji back to the org-wide config at
[`jenkinsci/.github/.github/release-drafter.yml`](https://github.com/jenkinsci/.github/blob/master/.github/release-drafter.yml):

| Emoji | Section | Labels | Releases? |
|---|---|---|---|
| 💥 | Breaking changes | `breaking` | yes |
| 🚨 | Removed | `removed` | yes |
| 🎉 | Major features and improvements | `major-enhancement`, `major-rfe` | yes |
| 🐛 | Major bug fixes / Bug fixes | `major-bug`, `bug`, `fix`, `bugfix`, `regression`, `regression-fix` | yes |
| ⚠ | Deprecated | `deprecated` | yes |
| 🚀 | New features and improvements | `enhancement`, `feature`, `rfe` | yes |
| 👷 | Changes for plugin developers | `developer` | yes |
| 🌐 | Localization and translation | `localization` | **no** |
| 📝 | Documentation updates | `documentation` | **no** |
| 👻 | Maintenance | `chore`, `internal`, `maintenance` | **no** |
| 🚦 | Tests | `test`, `tests` | **no** |
| 📦 | Dependency updates | `dependencies` | **no** |
| ✍ | Other changes | *(unlabelled)* | **no** |

Excluded from the draft entirely: `reverted`, `no-changelog`, `skip-changelog`, `invalid`.

Two consequences worth stating out loud:

- The list on the jenkins.io CD page — which includes documentation, tests, infra, website and
  translation as release-triggering — does **not** match this regexp. Trust the regexp.
- A `workflow_dispatch` run short-circuits the check: `interesting` is unconditionally `true` for
  any event other than `check_run`. That is the way to force a release of accumulated
  dependency-only changes.

Label before merging. The draft is rebuilt from merged pull requests, so labelling after the fact
works, but then nothing re-triggers the workflow — a manual dispatch is needed.

## 4. Gate three — the secrets

`MAVEN_USERNAME` and `MAVEN_TOKEN` are pushed into the repository by the permissions updater once
`cd: {enabled: true}` merges. Check
`https://github.com/jenkinsci/<repo>/settings/secrets/actions`. Until both appear, `validate` can
pass and `release` fails at upload.

## 5. Gate four — the permissions file

`cd:` requires a non-empty `developers:` list. If the last maintainer stepped down, releases stop —
this is deliberate, per `repository-permissions-updater/README.md`. Enabling CD also means **every
committer to the repository, and every deploy key, can release**, whether or not they are in
`developers:`; audit both before filing that pull request.

By default CD is *exclusive*: the listed maintainers lose the ability to release manually and remain
only as security and governance contacts. `cd: {enabled: true, exclusive: false}` keeps both routes
open.

## Symptom → cause → fix

| Symptom | Cause | Fix |
|---|---|---|
| no workflow run at all after merge | `check_run` trigger commented out in `cd.yaml`, or no ci.jenkins.io build | restore the trigger, or dispatch manually |
| run says `wrong-check` | a check other than `Jenkins` completed | expected — the run for the real `Jenkins` check is the one to look at |
| run says `unexpected-commit` | another commit landed while CI ran | harmless; the newer commit's run is the live one |
| `validate` green, `release` skipped | `INTERESTING_CATEGORY: false` | label the merged PR from the "yes" rows above and dispatch manually |
| `validate` green, `release` skipped, labels look right | `VALIDATE_ONLY: true` | the `validate_only` input was checked, or use case #2 is uncommented in `cd.yaml` |
| release fails, 401 Unauthorized | expired repository secrets | file an issue at [jenkins-infra/helpdesk](https://github.com/jenkins-infra/helpdesk/issues/new/choose) |
| release fails, 403 Forbidden | `paths:` in the permissions file does not cover the groupId, or the version already exists | fix `paths:`; released versions are never overwritten |
| release fails, secrets missing | permissions PR not merged yet | wait for it, then check the repo's secrets page |

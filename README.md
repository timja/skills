# Jenkins agent skills

Agent Skills for working on Jenkins plugins, following the
[agentskills.io](https://agentskills.io/) open standard: each skill is a directory containing a
`SKILL.md` with YAML frontmatter, plus optional `references/`, `scripts/` and `assets/`.

| Skill | What it does |
|---|---|
| [`jenkins-plugin-commons-lang-migration`](jenkins-plugin-commons-lang-migration/) | Migrates a Jenkins plugin off Apache Commons Lang 2 to the Java Platform, `commons-lang3-api` or `commons-text-api`; verifies with a local Maven build, opens a PR from a fork, and watches CI to green. |
| [`jenkins-plugin-baseline-update`](jenkins-plugin-baseline-update/) | Raises a plugin's core baseline to a [currently recommended version](https://www.jenkins.io/doc/developer/plugin-development/choosing-jenkins-baseline/), moves the plugin BOM to the matching line, and fixes the `Jenkinsfile` JDK matrix to the Java versions that baseline supports; builds locally, opens a PR from a fork, and watches CI. |
| [`jenkins-build-failure-triage`](jenkins-build-failure-triage/) | Diagnoses a failing Jenkins build via the [`mcp-server`](https://plugins.jenkins.io/mcp-server/) plugin — build result, failing tests, error lines and static-analysis warnings, without dumping the console log. |
| [`jenkins-usage-in-plugins`](jenkins-usage-in-plugins/) | Scans every plugin in the update centre for usage of a class, package, method or field with [`usage-in-plugins`](https://github.com/jenkinsci/usage-in-plugins) — locally or on a remote host over SSH — and summarises which plugins are affected. |
| [`jenkins-plugin-bom-add`](jenkins-plugin-bom-add/) | Adds a plugin to [`jenkinsci/bom`](https://github.com/jenkinsci/bom) — resolves the exact GAV from the update centre, checks it against the inclusion criteria, and inserts the two sorted dependency entries. Stops at the pom edits. |
| [`jenkins-plugin-cd-enable`](jenkins-plugin-cd-enable/) | Turns on [JEP-229](https://github.com/jenkinsci/jep/blob/master/jep/229/README.adoc) continuous delivery — `cd.yaml`, incrementals in `.mvn/`, a generated `${changelist}` version, and the `cd: enabled` change for [`repository-permissions-updater`](https://github.com/jenkins-infra/repository-permissions-updater). Stops at the edits on a branch. |
| [`jenkins-plugin-issue-triage`](jenkins-plugin-issue-triage/) | Triages a plugin's open GitHub issues into valid bugs, valid features, already fixed (with the fixing PR and release), recommend closing and needs info, reproducing bugs on a build agent over SSH. Read-only: produces a report with ready-to-paste comments. |
| [`jenkins-plugin-issue-fix`](jenkins-plugin-issue-fix/) | Fixes a reported plugin bug: reproduces it on a build agent over SSH, writes a failing test, fixes it, verifies on the agent, and leaves a Jenkins test instance running with the repro jobs. Can watch the resulting PRs for comments and CI failures. Never opens a PR unless asked. |
| [`jenkins-pr-review`](jenkins-pr-review/) | Reviews a Jenkins pull request for security, performance, correctness, simplicity and user experience, splitting complex changes across several models; safety-checks the diff, then reproduces on the base and verifies the fix on a build agent over SSH. Keeps the review local until asked to post comments or fix the findings. |

The two migration skills delegate to `jenkins-build-failure-triage` when a `ci.jenkins.io` check
goes red, and `jenkins-plugin-commons-lang-migration` uses `jenkins-usage-in-plugins` to find the plugins a
campaign still has to cover.

## Installing

Symlink the skills you want into your agent's skills directory.

```sh
# Claude Code, personal scope
mkdir -p ~/.claude/skills
ln -s "$PWD/jenkins-plugin-commons-lang-migration" ~/.claude/skills/
ln -s "$PWD/jenkins-build-failure-triage"          ~/.claude/skills/
ln -s "$PWD/jenkins-usage-in-plugins"              ~/.claude/skills/
ln -s "$PWD/jenkins-plugin-bom-add"                ~/.claude/skills/
ln -s "$PWD/jenkins-plugin-issue-triage"           ~/.claude/skills/
ln -s "$PWD/jenkins-plugin-issue-fix"              ~/.claude/skills/
ln -s "$PWD/jenkins-pr-review"                     ~/.claude/skills/
ln -s "$PWD/jenkins-plugin-cd-enable"              ~/.claude/skills/
ln -s "$PWD/jenkins-plugin-baseline-update"        ~/.claude/skills/

# Claude Code, project scope
ln -s "$PWD/jenkins-build-failure-triage" <project>/.claude/skills/

# Other harnesses that follow the standard (e.g. VS Code / Copilot)
ln -s "$PWD/jenkins-build-failure-triage" <project>/.agents/skills/
```

## Configuration

`jenkins-build-failure-triage` needs a Jenkins API token:

```sh
export JENKINS_URL=https://ci.jenkins.io
export JENKINS_USER=<your-jenkins-user-id>
export JENKINS_API_TOKEN=<token from $JENKINS_URL/me/security/>
```

See [`jenkins-build-failure-triage/references/mcp-setup.md`](jenkins-build-failure-triage/references/mcp-setup.md).
No skill in this repository contains a credential, and none should.

`jenkins-plugin-commons-lang-migration` needs `git`, Maven, a JDK, and `gh` authenticated with permission
to fork. It resolves the GitHub account from `gh api user` rather than assuming one.

`jenkins-plugin-baseline-update` needs the same, plus a local JDK that satisfies the *target*
baseline — `mvn verify` boots a real controller, so a Jenkins 2.555 baseline cannot be verified on
JDK 17. `scripts/baseline-status.py` resolves the recommended versions, the Java support matrix and
the latest BOM from jenkins.io and repo.jenkins-ci.org on every run; nothing is hardcoded.

`jenkins-plugin-bom-add` needs only a [`jenkinsci/bom`](https://github.com/jenkinsci/bom)
checkout and network access to `plugins.jenkins.io` / `updates.jenkins.io`. It caches the 23 MB
update-centre version index under `$TMPDIR` for a day, and only fetches it when a plugin might need
an LTS-line pin.

`jenkins-plugin-cd-enable` needs `git`, Maven and a JDK 17+ in the plugin checkout. A
[`repository-permissions-updater`](https://github.com/jenkins-infra/repository-permissions-updater)
checkout is optional: `scripts/cd-status.py` looks for one beside the plugin, falls back to reading
the permissions file over HTTPS, and skips the lookup entirely with `--offline`. It reads the
permissions file and never writes to that checkout.

`jenkins-usage-in-plugins` needs a [`usage-in-plugins`](https://github.com/jenkinsci/usage-in-plugins)
checkout with the shaded jar built, on whichever machine runs the scan:

```sh
git clone https://github.com/jenkinsci/usage-in-plugins ~/usage-in-plugins
cd ~/usage-in-plugins && mvn -q clean package     # target/*-jar-with-dependencies.jar
```

A full scan pulls roughly 6 GB of plugins into `work/` and takes about an hour, so it is usually
worth pointing at a server: `scripts/uip.sh run --host myserver --classes patterns.txt`. That needs
key-based SSH; the tool itself runs there, and only the JSON reports come back.

## Context

The Commons Lang skill packages the ecosystem-wide campaign to remove
`commons-lang:commons-lang:2.6` from Jenkins core — tracked by
[jenkinsci/jenkins#16404](https://github.com/jenkinsci/jenkins/issues/16404) and implemented by
[jenkinsci/jenkins#26105](https://github.com/jenkinsci/jenkins/pull/26105). Core still puts Lang 2
on every plugin's classpath; it is EOL and carries an unfixed advisory (GHSA-j288-q9x7-2f5v), and
roughly 300 plugins still consume it.

Unlike the [Plugin Modernizer](https://github.com/jenkins-infra/plugin-modernizer-tool)
OpenRewrite recipe, which always adds `commons-lang3-api`, this skill prefers plain Java when the
JDK covers the usage — the approach maintainers asked for in
[plugin-pom#1338](https://github.com/jenkinsci/plugin-pom/pull/1338) — and only reaches for the
library plugin when there is no clean equivalent.

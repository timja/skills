# Jenkins agent skills

Agent Skills for working on Jenkins plugins, following the
[agentskills.io](https://agentskills.io/) open standard: each skill is a directory containing a
`SKILL.md` with YAML frontmatter, plus optional `references/`, `scripts/` and `assets/`.

| Skill | What it does |
|---|---|
| [`commons-lang-2-to-3-migration`](commons-lang-2-to-3-migration/) | Migrates a Jenkins plugin off Apache Commons Lang 2 to the Java Platform, `commons-lang3-api` or `commons-text-api`; verifies with a local Maven build, opens a PR from a fork, and watches CI to green. |
| [`jenkins-build-failure-triage`](jenkins-build-failure-triage/) | Diagnoses a failing Jenkins build via the [`mcp-server`](https://plugins.jenkins.io/mcp-server/) plugin — build result, failing tests, error lines and static-analysis warnings, without dumping the console log. |
| [`jenkins-usage-in-plugins`](jenkins-usage-in-plugins/) | Scans every plugin in the update centre for usage of a class, package, method or field with [`usage-in-plugins`](https://github.com/jenkinsci/usage-in-plugins) — locally or on a remote host over SSH — and summarises which plugins are affected. |

The first delegates to the second when a `ci.jenkins.io` check goes red, and to the third to find
the plugins a campaign still has to cover.

## Installing

Symlink the skills you want into your agent's skills directory.

```sh
# Claude Code, personal scope
mkdir -p ~/.claude/skills
ln -s "$PWD/commons-lang-2-to-3-migration" ~/.claude/skills/
ln -s "$PWD/jenkins-build-failure-triage"  ~/.claude/skills/
ln -s "$PWD/jenkins-usage-in-plugins"      ~/.claude/skills/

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

`commons-lang-2-to-3-migration` needs `git`, Maven, a JDK, and `gh` authenticated with permission
to fork. It resolves the GitHub account from `gh api user` rather than assuming one.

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

# Choosing the Jenkinsfile JDK matrix

Read this before editing `Jenkinsfile`. The numbers below are a snapshot taken in August 2026;
`scripts/baseline-status.py` re-reads the live table from
<https://www.jenkins.io/doc/book/platform-information/support-policy-java/> on every run. Trust the
script, not this page.

## Which Java versions a baseline allows

| Java versions supported | first LTS | first weekly |
|---|---|---|
| 21, 25 | 2.555.1 (April 2026) | 2.545 (January 2026) |
| 17, 21, 25 | 2.541.1 (January 2026) | 2.534 (October 2025) |
| 17, 21 | 2.479.1 (October 2024) | 2.463 (June 2024) |
| 11, 17, 21 | 2.426.1 (November 2023) | 2.419 (August 2023) |

Read it downwards: a baseline of `2.555.3` sits on the first row, so Jenkins will not **start** on
Java 17. A `[platform: 'windows', jdk: 17]` row left in the Jenkinsfile after that bump does not
produce a subtle warning — the test harness boots a controller and it fails.

**This is the whole reason the Jenkinsfile is part of this change.** The 2.541 → 2.555 step is
where Java 17 disappears, and it is the step most plugins are making right now.

## The conventional matrix

Across jenkinsci the settled convention is the newest supported JDK on Linux and one step down on
Windows:

```groovy
buildPlugin(
  useContainerAgent: true,
  configurations: [
    [platform: 'linux', jdk: 25],
    [platform: 'windows', jdk: 21],
])
```

That is what `junit-plugin`, `git-plugin`, `configuration-as-code-plugin`, `jira-plugin`,
`matrix-project-plugin` and `publish-over-ftp-plugin` all ship.

## Rules for editing it

1. **Never change the platform list.** One Linux and one Windows row is the norm, but a plugin that
   does not test Windows has a reason — Windows-hostile tests, or a maintainer who does not want to
   chase Windows flakes. Bumping the baseline is not the moment to add that row.
   `azure-ad-plugin` is Linux-only and stays Linux-only:

   ```groovy
   configurations: [
       [platform: 'linux', jdk: 21],
       [platform: 'linux', jdk: 25]
   ]
   ```

2. **Two Linux rows mean the plugin is deliberately covering two JDKs.** Keep both, and shift them
   onto the two newest supported versions. `credentials-plugin` runs three rows for the same
   reason (`linux/21`, `linux/25`, `windows/17` on a 2.541 baseline) — keep the count.

3. **Any JDK below the new baseline's minimum must move.** This is the only mandatory edit.

4. **Raising a still-supported JDK to the newest is conventional, not required.** Doing it in the
   same PR is normal and matches what the ecosystem ships; if it turns the build red for reasons
   unrelated to the baseline, drop it back and keep the mandatory change.

5. **Leave everything else alone** — `forkCount`, `useContainerAgent`, `timeout`, comments. They
   encode decisions this change knows nothing about.

## `buildPlugin()` with no configurations

```groovy
buildPlugin()
```

**This does need fixing, and it is the easiest case to get wrong.** The library's fallback for a
plugin with no `configurations` is not "a recent supported JDK" — `modernstatus-plugin` was still
being built as `linux-8`, and a 2.555 baseline cannot build on Java 8. The failure surfaces on
ci.jenkins.io as `error in 'junit' step`, which says nothing about the JDK.

Give it an explicit matrix. Use the platforms the default was actually running (check a recent
build's check-run names — `linux-8` means Linux only, so do not add Windows):

```groovy
buildPlugin(
  useContainerAgent: true,
  configurations: [
    [platform: 'linux', jdk: 25],
])
```

## Quoting

`jdk` is written both bare and quoted in the wild, and both are valid:

```groovy
[ platform: 'linux', jdk: 21 ]
[ platform: 'linux', jdk: '21' ]
```

Match whatever the file already uses. `database-plugin` uses the quoted form; a matrix scan that
only looks for bare digits reads it as "no matrix" and silently skips a mandatory JDK bump.
`baseline-status.py` handles both — a hand grep may not.

## GitHub Actions — check it even when a Jenkinsfile exists

A plugin can have both. `github-checks-plugin` has a Jenkinsfile *and* a `.github/workflows/maven.yml`
pinning `java: [17]`; fixing only the Jenkinsfile left CI red with

```
Failed to execute goal ...maven-hpi-plugin...:validate: Java 21 or later is necessary to build this plugin
```

Always grep the workflows too, and apply the same minimum rule to `java-version` /
the matrix that feeds it:

```sh
grep -rn 'java-version\|java: \[' .github/workflows/
```

Ignore the commented-out `# java-version: 21` line in the standard `jenkins-security-scan.yml`
template — it is inert, and it is in nearly every plugin.

If a plugin has no CI configuration at all, say so in the PR body rather than adding one.

## Local build JDK

`mvn verify` boots a real controller too, so the JDK running Maven must also satisfy the new
baseline. On a 2.555 baseline, a build on JDK 17 fails in the tests, not in the compiler — the
error looks like a test problem, not a JDK problem. Check `java -version` before blaming the code.

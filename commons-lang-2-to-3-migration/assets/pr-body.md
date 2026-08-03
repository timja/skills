{{rationale}}

Part of the effort to remove Commons Lang 2 from Jenkins core — jenkinsci/jenkins#16404,
jenkinsci/jenkins#26105. Commons Lang 2 is EOL and carries an unfixed advisory
(GHSA-j288-q9x7-2f5v).

{{what_changed}}

### Testing done

`mvn -B -ntp clean verify` passes locally on {{jdk}} / {{os}}.
{{ban_note}}

### Submitter checklist
- [x] Make sure you are opening from a **topic/feature/bugfix branch** (right side) and not your main branch!
- [x] Ensure that the pull request title represents the desired changelog entry
- [x] Please describe what you did
- [x] Link to relevant issues in GitHub or Jira
- [ ] Link to relevant pull requests, esp. upstream and downstream changes
- [ ] Ensure you have provided tests that demonstrate the feature works or the issue is fixed

---

🤖 This pull request was generated with AI assistance (Claude Code) as part of a bulk migration
across Jenkins plugins. If anything here looks wrong, please comment on this PR or contact
@parameter.

<!--
=============================================================================
Filling this in
=============================================================================

{{rationale}} — one line, matching the strategy. Reuse the campaign's own wording:

  Native Java only:
    No need to use a third-party library when this functionality is available in
    the Java Platform.

  Native Java, phrased for a small change:
    No need to depend on a third-party library here when the Java Platform
    provides this functionality natively.

  Commons Lang 3:
    Migrate from deprecated/EOL Commons Lang 2 to Commons Lang 3.

  Hybrid (src/main native, tests on lang3):
    Migrate from deprecated/EOL Commons Lang 2 to Commons Lang 3. This library
    wasn't used much in this plugin (mostly in tests), so in `src/main` I
    rewrote usages to use standard Java Platform functionality.

  Import fix only, dependency already declared:
    This repository was previously using an inconsistent mix of versions.

{{what_changed}} — omit entirely for a one-or-two-file change. For anything larger,
a short bullet list, e.g.

  ## What's changed
  - Replaced `StringUtils` usages in `src/main` with Java Platform equivalents.
  - Moved `StringEscapeUtils` to Commons Text (`commons-text-api`); `escapeHtml`
    becomes `escapeHtml4`.
  - Enabled the `ban-commons-lang-2` enforcer rule to prevent regressions.

{{jdk}} / {{os}} — from `java -version` and `uname -s`, e.g. "Java 21 / macOS".

{{ban_note}} — one of:
  - "The `ban-commons-lang-2` enforcer rule is enabled in this PR, so the build
    fails if an `org.apache.commons.lang.*` import comes back."
  - "The `ban-commons-lang-2` enforcer rule was left disabled because it needs
    parent POM 6.2116.v7501b_67dc517 or newer." (say why the parent wasn't bumped)
  - "" (blank) if neither applies.

DO NOT:
  - remove or soften the AI-assistance disclosure;
  - claim a human reviewed the change when this ran unattended;
  - tick the tests checkbox unless tests were actually added;
  - describe a change that is not in `git diff`. Check every bullet against the
    diff before creating the PR. amazon-ecr-plugin#222 claimed it had moved two
    fully-qualified ExceptionUtils calls; the diff only touched an import line,
    and a reviewer caught it after merge.
Delete this comment block before submitting.
-->

Update the Jenkins baseline from {{old_version}} to {{new_version}}, one of the
[currently recommended versions](https://www.jenkins.io/doc/developer/plugin-development/choosing-jenkins-baseline/#currently-recommended-versions).

{{what_changed}}

### Testing done

`mvn -B -ntp clean verify` passes locally on {{jdk}} / {{os}}.

### Submitter checklist
- [x] Make sure you are opening from a **topic/feature/bugfix branch** (right side) and not your main branch!
- [x] Ensure that the pull request title represents the desired changelog entry
- [x] Please describe what you did
- [ ] Link to relevant issues in GitHub or Jira
- [ ] Link to relevant pull requests, esp. upstream and downstream changes
- [ ] Ensure you have provided tests that demonstrate the feature works or the issue is fixed

---

🤖 This pull request was generated with AI assistance (Claude Code). If anything here looks wrong,
please comment on this PR.

<!--
=============================================================================
Filling this in
=============================================================================

{{old_version}} / {{new_version}} — full jenkins.version values, e.g. 2.504.3 and 2.555.3.

{{what_changed}} — a bullet list. Include only the bullets that match `git diff`:

  ## What's changed
  - `jenkins.baseline` 2.504 -> 2.555, and the plugin BOM to `bom-2.555.x`.
  - Jenkins 2.555.1 and newer require Java 21, so the Windows build moves from
    JDK 17 to JDK 21 and the Linux build from JDK 21 to JDK 25, per the
    [Java support policy](https://www.jenkins.io/doc/book/platform-information/support-policy-java/).
  - Bumped the parent POM to <version> to pick up ...

  The Java line is the one reviewers care about — always spell out WHY the
  Jenkinsfile changed, with the link. Without it, the JDK bump looks unrelated.

  Mention explicitly if the JDK change was mandatory (the old JDK is no longer
  supported by the new baseline) versus conventional (already supported, raised
  to match the ecosystem default).

{{jdk}} / {{os}} — from `java -version` and `uname -s`, e.g. "Java 21 / macOS".

DO NOT:
  - remove or soften the AI-assistance disclosure;
  - claim a human reviewed the change when this ran unattended;
  - tick the tests checkbox — a baseline bump adds no tests;
  - describe a change that is not in `git diff`; check every bullet against it.
Delete this comment block before submitting.
-->

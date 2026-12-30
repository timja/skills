---
name: jenkins-pr-review
description: >-
  Reviews a Jenkins core or plugin pull request for security, performance, correctness,
  simplicity and user experience, splitting a complex change across several models (Fable
  included), then tests it interactively on the remote build agent: reproduces the issue or
  current behaviour on the base branch first, then verifies the pull request fixes it and checks
  each finding live. Keeps the review local. Only when asked afterwards does it post the findings
  as pull request comments, or fix them itself. Use when asked to review, check, look over or test
  a Jenkins pull request, a jenkinsci PR URL or a PR number, or to say whether a PR is ready to
  merge.
license: MIT
compatibility: >-
  Requires git and gh with read access to the repository, and key-based SSH to a build agent
  (TRIAGE_SSH_HOST) with a JDK and Maven in ~/tools. Reading failed ci.jenkins.io builds also needs
  JENKINS_USER and JENKINS_API_TOKEN in the environment.
metadata:
  author: jenkinsci
  version: "1.0"
---

# Jenkins pull request review

Run from a checkout of the repository the pull request is against. Resolve it with
`gh repo view --json nameWithOwner` and find which remote points at it; don't assume `origin`.

**The review stays local.** Don't comment, review, approve, label, push or edit the pull request
until the user asks. They will ask for one of two follow-ups, both described at the end:
[post comments](#follow-up-post-comments) or [fix the findings](#follow-up-fix-the-findings).

Every issue or PR number in your replies must be a markdown link
(`[#123](https://github.com/<owner>/<repo>/pull/123)`, `/issues/` for issues). Never leave a bare
`#123`.

## 1. Gather

```sh
gh pr view <n> --json number,title,body,author,baseRefName,headRefName,headRepositoryOwner,\
maintainerCanModify,isDraft,files,additions,deletions,closingIssuesReferences,labels,url
gh pr view <n> --comments
gh api repos/<owner>/<repo>/pulls/<n>/comments --paginate   # inline review comments
gh pr checks <n>
```

- Read every linked issue and its comments (`gh issue view <i> --comments`). For Jenkins core, the
  issue is often in the Jira-turned-GitHub tracker or named in the title (`JENKINS-12345`).
- Note what reviewers have already said, so you don't repeat it, and check whether their points
  were addressed.
- If a ci.jenkins.io check is red (`Jenkins`, `continuous-integration/jenkins/pr-head`), find out why
  with the `jenkins-build-failure-triage` skill before running anything on the agent. It
  authenticates with `JENKINS_USER` and `JENKINS_API_TOKEN`, which are normally exported in the
  user's shell. Check that they are set without printing their values. Don't fetch the build's
  `consoleText` with plain `curl`: anonymous requests only get a login page. For a red GitHub
  Actions check, use `gh run view <run> --log-failed`.
- Check out the pull request in a worktree, so the user's own branch is left alone:

  ```sh
  git fetch <remote> pull/<n>/head:pr-<n> <base>
  git worktree add <scratchpad>/pr-<n> pr-<n>
  git -C <scratchpad>/pr-<n> merge-base HEAD <remote>/<base>   # the base commit to diff against
  ```

  Review `git diff <merge-base>...pr-<n>`, not against the tip of the base branch.

## Safety check before running anything

The pull request's code runs on the build agent as soon as Maven or npm starts: build plugins,
tests, install scripts. Before running any of it, here or on the agent, read the diff for anything
that reaches beyond the change. This is a quick read, not the security review. Look at:

- **Build files.** `pom.xml` (new `<repositories>`, `<pluginRepositories>`, `exec-maven-plugin`,
  `maven-antrun-plugin`, `gmavenplus`, unusual plugins or phases), `.mvn/` (extensions,
  `jvm.config`, `maven.config`), `mvnw` and its wrapper properties, `package.json` scripts
  (`preinstall`, `postinstall`, `prepare`), `.npmrc`/`.yarnrc`, lockfiles that point at registries
  other than npmjs or `repo.jenkins-ci.org`, and new or changed shell scripts.
- **Code that has no reason to be in the change.** Reading the environment (`System.getenv`,
  `process.env`, `ProcessBuilder.environment`), `~/.ssh`, `~/.m2/settings.xml`, `~/.npmrc`, git
  credentials, cloud metadata (`169.254.169.254`); opening network connections or running
  processes; writing outside the build directory. Check test code and test resources too: tests
  run on the agent.
- **Hidden content.** Base64 or hex blobs, minified or obfuscated JS committed as source, binary
  files (jars, class files, archives), and very long lines.
- **New dependencies.** Names that imitate well-known packages, very new packages, or versions
  that don't exist upstream.

If anything looks wrong, **stop before running code** and tell the user what you found, with
`file:line`. Don't explain it away. Otherwise say in one line that the check found nothing.

Repeat the check for new commits whenever the head of the pull request moves before you run it
again. Run on the agent with `ssh -a` (no agent forwarding), and don't copy tokens or credentials
to it.

## 2. Decide how big the review is

The change is **complex** if any of these hold:

- more than about 300 changed lines, not counting tests, lockfiles and generated files;
- it touches a security surface (see `references/checklist.md`): web methods, permission checks,
  Jelly or JavaScript that renders user data, XML or other parsing, file paths, agent/controller
  callables, credentials, serialized or persisted data;
- it changes concurrency, caching, or data loaded for many builds;
- it changes public API that other plugins may use.

**Simple change:** review all five areas yourself, using `references/checklist.md`.

**Complex change:** use several models, so the review isn't anchored on one reading. Start these in
one message, so they run in parallel, and do your own pass while they run:

| Agent | Model | Areas |
| --- | --- | --- |
| A | `fable` | Security, Correctness |
| B | default (no `model`) | Performance, Simplicity |
| You | — | User experience, plus your own pass over all five |

For a very large or security-heavy change, add a third agent on `fable` for Security alone, and
give agent A Correctness only.

Brief each agent as a peer that knows nothing of this conversation:

- the pull request URL, the worktree path and the exact diff command with the merge-base;
- the linked issue and what the change is meant to do;
- its areas, and the path to `references/checklist.md` in this skill's directory;
- that it is read-only: no edits, no builds, no GitHub writes, no SSH to the build agent;
- that it returns each finding with `file:line`, the concrete scenario that goes wrong (inputs or
  state → wrong result), severity (blocker, should fix, nit), confidence, and what would confirm it
  live;
- that it says plainly when an area has nothing to report, rather than padding.

Don't give the agents your own conclusions or suspicions: give them the code.

## 3. Test it interactively

Follow the [build agent](../jenkins-plugin-issue-fix/SKILL.md#the-build-agent),
[long runs](../jenkins-plugin-issue-fix/SKILL.md#long-runs-on-the-agent),
[screenshots](../jenkins-plugin-issue-fix/SKILL.md#screenshots) and
[cleanup](../jenkins-plugin-issue-fix/SKILL.md#cleanup) sections of the
`jenkins-plugin-issue-fix` skill: the agent is shared, pick a free port, bind to `127.0.0.1`,
rsync rather than clone, watch every run to its end. rsync from the worktree, not the user's
checkout.

1. **Reproduce first, on the base.** Start Jenkins from the merge-base, in a scratch directory.
   Reproduce the linked issue with the reporter's steps or the smallest job that shows it. For a
   feature or refactor with no bug, record the current behaviour the pull request changes. Take a
   **before** screenshot of any view the pull request changes. If the issue doesn't reproduce on
   the base, say so: the pull request may be fixing the wrong thing.
2. **Check the tests prove something.** Run the pull request's new or changed tests against the
   base sources (in the worktree, `git checkout <merge-base> -- src/main`, rsync, run, then
   `git checkout pr-<n> -- src/main`) and confirm they fail for the reported reason. A test that passes on the base doesn't cover the
   fix: that is a finding.
3. **Verify on the pull request.** Start Jenkins from the pull request head, rerun the same jobs
   and compare. Take the matching **after** screenshot (default and dark theme for styling
   changes).
4. **Try to break it.** Test the edge cases the review raised, live: old builds recorded before
   the change (start on the base, run a build, then restart on the pull request with the same
   JENKINS_HOME), empty and very large inputs, missing permissions (a user with only Overall/Read),
   Pipeline and freestyle, agents as well as the built-in node where it matters.
5. **Run the full build** on the agent (`mvn -B -ntp verify`) and report the totals. If CI is
   already green on the head commit, a targeted run of the affected tests is enough.

A finding is **confirmed** when you reproduced it live or with a test, **plausible** when the code
clearly allows it but you couldn't trigger it. Say which for each.

## 4. Reconcile

- Check every agent finding against the code yourself before keeping it. Agents are confidently
  wrong as often as they are right.
- Where two models disagree, settle it with a test or a live check, not by picking one.
- Drop findings that are already raised by another reviewer, unless the author's reply was wrong.
- Drop style preferences the repository doesn't enforce.

## 5. Report

Write the review to `<scratchpad>/pr-<n>-review.md` and give its full path, then summarise it in
your reply:

- **Verdict:** ready to merge, merge after fixes, or needs rework, in one line with the reason.
- **What it does:** two or three sentences, and whether it does what the linked issue asks.
- **Live testing:** what you reproduced on the base, what changed on the pull request, the
  before/after screenshot paths, and the full-build totals.
- **Findings,** most severe first, grouped by area. Each with `file:line`, the scenario, confirmed
  or plausible, which model raised it, and a suggested fix (a short code snippet when it helps).
- **Nothing found** in an area: say so in one line.
- **Already raised** by other reviewers and still open.

Stop every instance you started (see cleanup), keep the worktree for the follow-ups, and ask
whether to post comments or fix the findings.

## Follow-up: post comments

Only when the user asks.

- Post the findings they choose (all confirmed and plausible ones if they don't say) as **one**
  review with inline comments, event `COMMENT`. Never `APPROVE` or `REQUEST_CHANGES` unless asked.

  ```sh
  gh api repos/<owner>/<repo>/pulls/<n>/reviews --method POST --input <scratchpad>/review.json
  ```

  with `commit_id` set to the head SHA you reviewed, and each comment as
  `{"path", "line", "side": "RIGHT", "body"}` (`start_line` for a range). A finding that isn't on a
  changed line goes in the review `body`.
- Write each comment as a reviewer would: the problem, the scenario, a suggestion
  (```` ```suggestion ```` blocks for small fixes). Keep them short; no severity labels, no
  model names, no "confirmed" jargon.
- If the head commit has moved since the review, re-check that each finding still applies before
  posting.
- Confirm with `gh pr view <n> --comments` and give the user the review link.

## Follow-up: fix the findings

Only when the user asks.

- Check `maintainerCanModify` and who owns the head branch. Work on the pull request branch in the
  worktree; fetch it first, the author may have pushed. Run the
  [safety check](#safety-check-before-running-anything) on any commits you haven't checked yet.
- Fix each finding with a test that fails before the fix, following the repository's CLAUDE.md.
  Format with the repository's formatter (`mvn spotless:apply`, and the frontend formatter where
  there is one).
- Verify on the build agent as in [step 3](#3-test-it-interactively), and rerun the repro.
- Commit with one commit per finding or a clear grouped message. **Push only when the user asks,**
  and never force-push someone else's branch. If you can't push to it, say so and offer a patch.
- Report what you fixed, what you left and why.

Remove the worktree (`git worktree remove`) and the `pr-<n>` branch once the user is done with the
pull request.

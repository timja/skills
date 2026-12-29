---
name: jenkins-plugin-issue-triage
description: >-
  Triages every open GitHub issue on a Jenkins plugin repository into valid bugs, valid features,
  already fixed (with the fixing commit or PR and the first release that shipped it), recommend
  closing (duplicate, can't reproduce, out of scope, working as designed, stale) and needs info,
  reproducing ambiguous bugs on a remote build agent over SSH. Produces a read-only report with
  ready-to-paste comments; never comments on, labels or closes issues itself. Use when asked to
  triage, review, groom, sort or clean up a plugin's open issues or backlog, to find issues that
  are already fixed or can be closed, or to work out which reported bugs are still real.
license: MIT
compatibility: >-
  Requires git and gh authenticated with read access to the repository. Reproducing bugs needs
  key-based SSH to a build agent (TRIAGE_SSH_HOST) with a JDK, Maven and a browser toolchain.
metadata:
  author: jenkinsci
  version: "1.1"
---

# Jenkins plugin issue triage

Run from a checkout of the plugin, on `main` and up to date (`git fetch --tags origin`). Resolve
the repository with `gh repo view --json nameWithOwner`; don't assume it.

This skill is **read-only on GitHub**. Do not comment, label, close, assign or edit anything. The
user acts on the report.

## 1. Gather

```sh
gh issue list --state open --limit 500 \
  --json number,title,labels,createdAt,updatedAt,author,comments
gh issue view <n> --comments
```

Read every comment. The latest state is often there, not in the issue body. For each issue, note
the plugin version, Jenkins core version and browser the reporter was using, and any linked PRs or
cross-references.

If there are more than ~15 issues, split them into batches and triage the batches in parallel
with subagents, giving each one these instructions. Then merge the results and remove
duplicates. Several issues often share a root cause. Batches can disagree (for example one calls
an issue a duplicate of another that a second batch found already fixed), so reconcile those
before writing the report.

Subagents should not SSH to the build agent. Have them mark issues that need a live run as
"NEEDS REPRO" with the exact pipeline or steps, then run all reproductions yourself on one
Jenkins instance.

## 2. Classify

Put each issue into exactly one group:

1. **Valid bug**: reproducible, or clearly confirmed by reading the code on `main`. Point to the
   likely code location as `file:line`.
2. **Valid feature**: fits the plugin's scope and is reasonable to build. Give a rough size
   (S/M/L).
3. **Already fixed**: find the fixing commit or PR and the first release that contains it:
   ```sh
   git log --oneline --grep '<keyword or #n>'
   git log --oneline -S '<code symbol>'
   gh pr list --state merged --search '<keywords>'
   git tag --contains <sha> | sort -V | head -1   # or: gh release list
   ```
4. **Recommend closing**: give exactly one reason:
   - duplicate (link the original issue),
   - can't reproduce on the current release (list the steps you tried),
   - out of scope, or belongs to another plugin or to Jenkins core (name which one),
   - working as designed (explain why),
   - stale: waiting on the reporter for more than 6 months.
5. **Needs info**: can't be classified without more detail from the reporter. Say exactly what's
   missing.

Don't guess. If an issue doesn't clearly fit a group, put it under Needs info or mark your
confidence as low. Every Already fixed and Duplicate entry needs a link. If you can't find one,
the issue doesn't belong in that group.

## 3. Reproduce on the build agent

When the code alone doesn't settle a bug report, reproduce it on the build agent:

```sh
ssh "$TRIAGE_SSH_HOST"     # the required tools are in ~/tools on that host
```

If `TRIAGE_SSH_HOST` is unset, ask the user for the host. Don't scan the network for one.

- Test against both the **latest release** and **`main`**, so you can tell "already fixed but
  unreleased" from "still broken".
- If `main` is the same commit as the latest release, one instance covers both; say so in the
  report.
- Work in a scratch directory (`mktemp -d`). Kill any Jenkins instance you start, and leave the
  agent as you found it.
- Bind Jenkins to localhost only (`mvn hpi:run -Dhost=127.0.0.1 -Dport=<free port>`) and drive it
  over SSH: the script console via `curl` with a crumb, and the plugin's REST endpoints for the
  results. Don't listen on `0.0.0.0`. Check which ports are taken first (`ss -ltn`).
- To stop your instance, kill it by PID or by a pattern that can't match the SSH command running
  the kill. `pkill -f <scratch-dir>` inside `ssh '…'` also matches, and kills, that SSH session.
  Leave other people's instances running, but mention them in the report.
- Install any extra plugins a repro needs (for example docker-workflow) into the scratch instance
  only.
- Record what you ran and what you saw. "Reproduced" or "not reproduced" must come with the steps.

## 4. Report

Every issue or PR number, in the report and in every reply to the user, must be a markdown link
(`[#123](https://github.com/<owner>/<repo>/issues/123)`, `/pull/` for PRs, and the other
repository's URL for cross-repo references). Never leave a bare `#123`.

Start the report with a **prioritised action list across all groups**, ranked by user impact
against effort:

1. **Now:** closing comments to post (already fixed and recommend closing), confirmed bugs that
   hide information or lose data, community PRs ready for review, and regressions.
2. **Next:** small bugs and cheap features. Group items that one change fixes together, and call
   out good first issues.
3. **Later:** large features, or ones that need a design decision. Group related ones.
4. **Parked:** needs info, and issues blocked on another plugin or core.

Then write one section per group, sorted by priority within each group:

| # | Title | Confidence (high/med/low) | Reasoning (1–2 lines) | Evidence (links, `file:line`, repro result) |
|---|---|---|---|---|

Under that, add a ready-to-paste comment for every issue in Already fixed, Recommend closing and
Needs info. Keep the comments short and polite, and include the link or the question.

End with a summary of counts per group and any patterns you noticed (shared root causes, areas
that attract lots of reports, labels that need tidying).

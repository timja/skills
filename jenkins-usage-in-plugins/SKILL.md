---
name: jenkins-usage-in-plugins
description: >-
  Scans every plugin in the Jenkins update centre for usage of a class, package, method or field
  with the jenkinsci/usage-in-plugins tool, on this machine or on a remote host over SSH, and
  summarises which plugins are affected. Use when asked which plugins use some API or library, to
  size the impact of deprecating or removing one, to find consumers of a class before changing it,
  or to produce a plugin list for a migration campaign.
license: MIT
compatibility: >-
  Requires a usage-in-plugins checkout with a built jar-with-dependencies and a JDK on whichever
  machine runs the scan, plus Python 3.8+ locally for the summary. Remote runs need key-based SSH
  (BatchMode) and scp. A full scan downloads ~6 GB of plugins and takes roughly an hour.
metadata:
  author: jenkinsci
  version: "1.0"
---

# Find API usage across all Jenkins plugins

[`jenkinsci/usage-in-plugins`](https://github.com/jenkinsci/usage-in-plugins) downloads every
plugin in the update centre and scans its bytecode with ASM. It answers "which plugins reference
this?" for a class, package, method or field.

The scan is heavy — around 6 GB of plugins on disk and the better part of an hour — so it usually
belongs on a machine other than the user's laptop. `scripts/uip.sh` runs it either place.

## Step 1 — Decide where it runs

| The user says | Use |
|---|---|
| "run it on `host`", "over SSH", "don't fill my disk" | `--host host` (optionally `--dir`) |
| gives a path to a jar | `--jar /path/to/...-jar-with-dependencies.jar` |
| nothing about where | run locally, default checkout `~/usage-in-plugins` |

`--dir` is the checkout on the executing machine (default `~/usage-in-plugins`); it holds the
`work/` plugin cache — reused between runs, so a second scan is much faster — and a `runs/`
directory of past runs. `--jar` overrides jar discovery under `<dir>/target`.

Check headroom before a scan that downloads: the cache is ~6 GB and grows as plugins release.

```sh
ssh HOST 'df -h ~; du -sh ~/usage-in-plugins/work'
```

The runner keeps a watchdog on free space and aborts the scan below `--min-free-gb` (default 5),
but that is a backstop — if the disk is already tight, say so rather than starting.

## Step 2 — Write the pattern file

One pattern per line. Package trees keep the trailing dot before the star: `org.acme.*` matches the
package, `org.acme*` also matches `org.acmetools`.

```sh
printf 'org.apache.commons.lang.*\n' > /tmp/lang2-classes.txt
```

**Do not mix wildcard styles in one file** — a bug in the matcher silently keeps only the first
style used. Read `references/query-syntax.md` before writing anything more complicated than a
single package line; it covers `-M`/`-F` syntax, the flags that change what is reported, and what
bytecode scanning cannot see (Jelly, Groovy, reflection, inlined constants).

Validate a non-trivial pattern against a few known plugins first — minutes, not an hour:

```sh
scripts/uip.sh run --host HOST --classes /tmp/lang2-classes.txt \
    --only-plugins ant,git,credentials --skip-downloads
```

## Step 3 — Run it

```sh
scripts/uip.sh run --host HOST --classes /tmp/lang2-classes.txt --out /tmp/lang2-report
```

`run` launches the scan detached with `setsid nohup`, waits, then fetches the reports — a dropped
SSH connection does not kill it. For a long scan, prefer `--no-wait` and poll, so the session is
not blocked:

```sh
scripts/uip.sh run --host HOST --classes /tmp/lang2-classes.txt --no-wait   # prints a run-id
scripts/uip.sh status --host HOST                    # last run; exit 4 while running
scripts/uip.sh fetch  --host HOST --out /tmp/report  # after it reports COMPLETED
```

Add `--include-plugin-libs` to also scan jars bundled in `WEB-INF/lib` — see the reference for when
that changes the answer. `--` passes anything else to the jar verbatim.

## Step 4 — Summarise

```sh
scripts/summarize.py /tmp/lang2-report                       # counts, top APIs, heaviest plugins
scripts/summarize.py /tmp/lang2-report --plugins-only        # plugin IDs, one per line
scripts/summarize.py /tmp/lang2-report --plugin git          # one plugin's APIs
scripts/summarize.py /tmp/lang2-report --csv /tmp/lang2.csv  # plugin,version,api
```

Report the number of affected plugins, the most-used APIs, and the plugins with the widest usage.
Do not paste the raw JSON — `usage-by-plugin.json` lists all ~2000 scanned plugins, nearly all with
empty results, and is several hundred kilobytes.

## Gotchas

- **Empty results for every plugin usually means a bad pattern, not a clean ecosystem.** Sanity-check
  with `--only-plugins` against a plugin known to use the API.
- **`usage-by-plugin.json` includes plugins with no hits.** Filter on non-empty `classes`/`methods`/
  `fields`; `summarize.py` already does.
- **`work/` is a cache, not scratch.** Deleting it costs a full ~6 GB re-download. Old runs under
  `runs/` are just reports and are cheap to delete.
- **One update-centre snapshot per run.** The scan sees the latest release of each plugin, not
  every version — a plugin that fixed its usage last week shows clean.
- **`ABORTED_LOW_DISK`** in the status means the watchdog stopped the scan; free space, then re-run.
  The reports from a partial run are not written.
- **`-i` is on by default** in `uip.sh`. Without it the report also carries all deprecated-Jenkins-API
  usage, which drowns the answer; pass `--all-usage` only if that is genuinely wanted.

## Available scripts

- `scripts/uip.sh` — `run` / `status` / `fetch`; `--help` for all options. Exit codes: 0 ok, 1 run
  failed or aborted, 2 environment problem, 3 bad arguments, 4 still running.
- `scripts/summarize.py` — turns a fetched report directory into counts and lists.

## References

- `references/query-syntax.md` — pattern syntax, wildcard rules and the mixed-style bug, the flags
  that change what is reported, scanner blind spots, and the shape of each report file.

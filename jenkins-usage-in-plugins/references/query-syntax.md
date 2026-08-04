# Query syntax for usage-in-plugins

The `-C` / `-M` / `-F` files are plain text: one pattern per line, blank lines and `#` comments
ignored, lines trimmed. Write class names fully qualified; `.` and `/` are interchangeable
(`org.apache.commons.lang.StringUtils` == `org/apache/commons/lang/StringUtils`). Inner classes use
the binary name — `Outer$Inner`, not `Outer.Inner`.

| File | Flag | Line form | Matches |
|---|---|---|---|
| classes | `-C` | `hudson.model.Hudson` | any reference to the class: constant-pool entry, `new`, static call, field access, type in a descriptor |
| methods | `-M` | `hudson.util.Secret#toString` | calls to any overload of that method |
| fields | `-F` | `jenkins.model.Jenkins#ADMINISTER` | reads and writes of that field |

Method signatures cannot be distinguished — all overloads of a name are reported together.

## Wildcards

A `*` may go at the start, the end, or both, and applies to the **class part** of the line:

| Pattern | Behaviour |
|---|---|
| `org.acme.Foo` | exact class |
| `org.acme.*` | class name starts with `org.acme.` — the whole package tree |
| `*.Foo` | class name ends with `.Foo` |
| `*acme*` | class name contains `acme` |

Keep the trailing dot inside a package pattern. `org.apache.commons.lang*` also matches
`org.apache.commons.lang3` and `org.apache.commons.langfoo`; `org.apache.commons.lang.*` does not.

## Use one wildcard style per file

`OptionsBasedSearchCriteria.convertToChecker` builds a separate predicate for each style — exact,
startsWith, endsWith, contains — then loses all but the first when it combines them (it returns
`first` where it means the folded `curr`). So a file mixing e.g. an exact class name with a
`org.acme.*` package pattern silently searches for only one of them. Put each style in its own run,
or expand everything to exact class names.

This does not affect `-M` / `-F` **method and field names**, which are matched by exact string
against the class the pattern named; it is the class part that goes through the broken fold.

## Flags that change what is reported

- `-i` / `--onlyIncludeSpecified` — report only what the files ask for. Without it the report also
  carries every `@Deprecated` Jenkins API usage, which is what the tool did originally. Almost
  always what you want; `uip.sh` passes it unless `--all-usage` is given.
- `-p` / `--includePluginLibs` — also scan the jars a plugin bundles under `WEB-INF/lib`. Off by
  default, so a plugin that shades or bundles the library it uses does **not** show up. Turn it on
  to size a whole-ecosystem dependency footprint; leave it off to find plugins whose own code must
  change.
- `--includeCore` (and `--includeCoreLibs`) — also scan the Jenkins war.
- `-l file` / `-P ids` — restrict the plugin set. A `-P` run over a handful of plugins finishes in
  minutes and is the cheap way to validate a pattern file before scanning everything.
- `-r` / `--recursive` — follow call chains from a matched method up to `--recursiveMaxDepth`
  (default 5). Only affects the `recursive-*` reports, and only works for methods.
- `-s` / `--skipDownloads` — reuse the cached `work/` plugins and skip the update-center fetch.

## What it does not see

Only compiled bytecode is scanned: `.jelly`, `.groovy` and Java source are invisible, and so is
anything reached purely by reflection or by a string class name. Constant inlining also hides
usage — a `static final String` copied into the caller at compile time leaves no reference to the
class that declared it. Treat a zero result as "no bytecode reference", not "no usage".

## Report files

Each run writes six files into `output/`, three JSON and the matching HTML:

- `usage-by-plugin.json` — `{ pluginId: { plugin: "id:version", classes: [], methods: [], fields: [] } }`
  for **every** plugin scanned, most with empty arrays. Filter before counting.
- `usage-by-api.json` — `{ classes: { api: [pluginId, ...] }, methods: {...}, fields: {...} }`.
- `deprecated-and-unused.json` — the APIs that were searched for and matched nothing.

`recursive-*` reports appear only with `-r`.

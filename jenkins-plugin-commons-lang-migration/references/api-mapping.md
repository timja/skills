# Commons Lang 2 → replacement mapping

Every row is either exercised by a real PR in the Jenkins migration campaign (cited) or comes from
the official Plugin Modernizer OpenRewrite recipe
(`io.jenkins.tools.pluginmodernizer.MigrateCommonsLang2ToLang3AndCommonText`).

Read the **Caveat** column. Several of these are not behaviour-preserving if translated naively.

---

## 1. Native Java replacements (preferred — adds no dependency)

| Commons Lang 2 | Replacement | Caveat |
|---|---|---|
| `StringUtils.isEmpty(s)` | `s == null \|\| s.isEmpty()` | — |
| `StringUtils.isNotEmpty(s)` | `s != null && !s.isEmpty()` | — |
| `StringUtils.isBlank(s)` | `s == null \|\| s.isBlank()` | `isBlank()` is Java 11+ |
| `StringUtils.isNotBlank(s)` | `s != null && !s.isBlank()` | — |
| `StringUtils.equals(a, b)` | `Objects.equals(a, b)` | — |
| `ObjectUtils.equals(a, b)` | `Objects.equals(a, b)` | **Removed in lang3** — native is the only option |
| `StringUtils.EMPTY` | `""` | — |
| `StringUtils.length(s)` | `s.length()` | lang2 returns 0 for null; keep a null guard if `s` can be null |
| `StringUtils.startsWith(a, b)` | `a != null && a.startsWith(b)` | Drop the guard only if you can prove non-null |
| `StringUtils.endsWith(a, b)` | `a != null && a.endsWith(b)` | Same |
| `StringUtils.repeat(s, n)` | `s.repeat(n)` | Java 11+ |
| `StringUtils.join(coll, sep)` | `String.join(sep, coll)` | **Null elements**: lang2 renders them `""`, `String.join` throws NPE |
| `StringUtils.join(T[] a, sep)` | `Stream.of(a).map(v -> v == null ? "" : v.toString()).collect(joining(sep))` | Use this form when elements can be null |
| `StringUtils.join(coll, ' ')` | `String.join(" ", coll)` | char separator becomes a String |
| `StringUtils.defaultString(s, d)` | `s == null ? d : s` | — |
| `StringUtils.defaultIfEmpty(s, d)` | `s == null \|\| s.isEmpty() ? d : s` | — |
| `StringUtils.trimToNull(s)` | `s.trim()` **and flip the guard** | `!= null` becomes `!isEmpty()`; see hunk below |
| `StringUtils.substringBefore(s, sep)` | see hunk below | lang2 returns the whole string when `sep` is absent |
| `StringUtils.left(s, n)` | `s.length() > n ? s.substring(0, n) : s` | **Breaks surrogate pairs** — see the code-point form below |
| `StringUtils.split(s)` | `s.split("\\s+")` | lang2 splits on any whitespace and collapses runs |
| `StringUtils.split(s, sep)` | `s.split(Pattern.quote(sep))` | `String.split` takes a **regex**; lang2 takes a separator char set and drops empty tokens |
| `ClassUtils.primitiveToWrapper(c)` | Guava `com.google.common.primitives.Primitives.wrap(c)` | Guava is already in core |
| `ClassUtils.isAssignable(a, b)` | `b.isAssignableFrom(a)` | **Argument order flips**; loses autoboxing-aware widening. Pair with `Primitives.wrap` |
| `IllegalClassException(exp, act)` | `new IllegalArgumentException("Expected: " + Exp.class.getName() + ", actual: " + v.getClass().getName())` | No lang3 equivalent |
| `NullArgumentException` | `java.lang.NullPointerException` | Per the Modernizer recipe |
| `reflect.FieldUtils.readField(o, "f", true)` in tests | a `@VisibleForTesting @Restricted(DoNotUse.class)` package-private accessor | `matrix-project#291` — reflection in tests is the smell, not the library |
| `StringUtils.isEmpty(System.getProperty(p))` | `SystemProperties.getBoolean(p)` / `Boolean.getBoolean(p)` | jglick on `workflow-cps#1066` |

### Test-assertion rewrites

| Before | After |
|---|---|
| `assertTrue(StringUtils.isBlank(msg))` | `assertNull(msg)` — when the real intent is "no message" |
| `assertTrue(StringUtils.isNotBlank(msg))` | `assertFalse(msg.isBlank())` |

### Verbatim hunks worth copying

`substringBefore` (`durable-task#278`):

```java
-        String pluginVersion = StringUtils.substringBefore(durablePlugin.getVersion(), "-");
+        String pluginVersion = durablePlugin.getVersion();
+        if (pluginVersion != null && pluginVersion.contains("-")) {
+            pluginVersion = pluginVersion.substring(0, pluginVersion.indexOf("-"));
+        }
```

`trimToNull` — note the guard flip (`workflow-cps#1066`):

```java
-                groovyFile = StringUtils.trimToNull(groovyFile);
-                if (groovyFile != null) {
+                groovyFile = groovyFile.trim();
+                if (!groovyFile.isEmpty()) {
```

`split` on whitespace (`workflow-durable-task-step#475`):

```java
-                StringUtils.split(matcher.group(1)),
+                matcher.group(1).split("\\s+"),
```

`left` — the naive form that shipped a bug, and the safe form:

```java
// workflow-durable-task-step#475 as merged: corrupts surrogate pairs
-  new LabelAction(StringUtils.left(label, MAX));
+  new LabelAction(label.length() > MAX ? label.substring(0, MAX) : label);

// code-point safe
+  new LabelAction(label.codePoints().limit(MAX)
+          .collect(StringBuilder::new, StringBuilder::appendCodePoint, StringBuilder::append)
+          .toString());
```

`startsWith`, with jglick's note that the null guard was not actually needed
(`cloudbees-folder#520`):

```java
-                if (StringUtils.startsWith(item.getName(), value)) {
-                    candidates.add(item.getName());
+                String name = item.getName();
+                if (name != null && name.startsWith(value)) {
+                    candidates.add(name);
```

---

## 2. Commons Lang 3 (package rename only)

Requires `io.jenkins.plugins:commons-lang3-api` — see `pom-recipes.md`.

**Rename references, not just imports.** A fully-qualified call site has no import line, so it
survives an import-only rename *and* the `ban-commons-lang-2` enforcer rule. Either qualify it with
`lang3`, or add the import and shorten the call — the latter is what `amazon-ecr-plugin` landed on
after a reviewer caught the miss post-merge:

```java
 import org.apache.commons.lang3.StringUtils;
+import org.apache.commons.lang3.exception.ExceptionUtils;
...
-            String fullStackTrace = org.apache.commons.lang.exception.ExceptionUtils.getStackTrace(new Throwable());
+            String fullStackTrace = ExceptionUtils.getStackTrace(new Throwable());
```

| Lang 2 | Lang 3 |
|---|---|
| `org.apache.commons.lang.StringUtils` | `org.apache.commons.lang3.StringUtils` |
| `org.apache.commons.lang.ClassUtils` | `org.apache.commons.lang3.ClassUtils` |
| `org.apache.commons.lang.Validate` | `org.apache.commons.lang3.Validate` |
| `org.apache.commons.lang.SystemUtils` | `org.apache.commons.lang3.SystemUtils` |
| `org.apache.commons.lang.RandomStringUtils` | `org.apache.commons.lang3.RandomStringUtils` |
| `org.apache.commons.lang.time.FastDateFormat` | `org.apache.commons.lang3.time.FastDateFormat` |
| `org.apache.commons.lang.time.DateUtils` | `org.apache.commons.lang3.time.DateUtils` |
| `org.apache.commons.lang.math.NumberUtils` | `org.apache.commons.lang3.math.NumberUtils` |
| `org.apache.commons.lang.ArrayUtils` | `org.apache.commons.lang3.ArrayUtils` |
| `org.apache.commons.lang.SerializationUtils` | `org.apache.commons.lang3.SerializationUtils` |
| `org.apache.commons.lang.builder.*Builder` | `org.apache.commons.lang3.builder.*Builder` |
| `org.apache.commons.lang.exception.ExceptionUtils` | `org.apache.commons.lang3.exception.ExceptionUtils` |
| static imports (`isBlank`, `removeStart`, `defaultIfBlank`, …) | same names under `lang3` |

API changes that come with the rename:

| Change | Detail |
|---|---|
| `ExceptionUtils.getFullStackTrace(..)` | renamed to `getStackTrace(..)` |
| `ExceptionUtils.getStackTrace(..)` | **unchanged** — same name and behaviour in lang3. It is only `getFullStackTrace` that was renamed, so do not "fix" this one into something else |
| `ClassUtils.getAllInterfaces(t)` | returns `List<Class<?>>` in lang3 — **drop the `(List<Class>)` cast** (`scm-api#340`) |
| `ObjectUtils.equals` | gone — use `Objects.equals` |
| `NullArgumentException` | gone — use `NullPointerException` |
| `IllegalClassException` | gone — hand-write an `IllegalArgumentException` |
| `NotImplementedException` | exists, but the constructors differ; check the call site |
| `RandomStringUtils.randomAlphanumeric(n)` | still works, but deprecated in lang3 3.x in favour of `RandomStringUtils.secure()` / `.insecure()`. The campaign did **not** change these; leave them unless you are also fixing the deprecation |

Cast removal, verbatim (`scm-api#340`):

```java
-        for (Class clazz : (List<Class>) ClassUtils.getAllInterfaces(type)) {
+        for (Class clazz : ClassUtils.getAllInterfaces(type)) {
```

---

## 3. Commons Text (for escaping and word wrapping)

`org.apache.commons.lang3.StringEscapeUtils` is itself deprecated. Migrate **straight** to
Commons Text — `credentials-plugin` landed on lang3 in #641 and needed #644 to undo it.

Requires `io.jenkins.plugins:commons-text-api`.

| Lang 2 | Commons Text |
|---|---|
| `org.apache.commons.lang.StringEscapeUtils` | `org.apache.commons.text.StringEscapeUtils` |
| `org.apache.commons.lang.WordUtils` | `org.apache.commons.text.WordUtils` |
| `StringEscapeUtils.escapeHtml(s)` | `StringEscapeUtils.escapeHtml4(s)` |
| `StringEscapeUtils.unescapeHtml(s)` | `StringEscapeUtils.unescapeHtml4(s)` |
| `StringEscapeUtils.escapeJavaScript(s)` | `StringEscapeUtils.escapeEcmaScript(s)` |

Remember non-Java resources (`email-ext#630`, `groovy-html.template`):

```diff
-      <td class="console">${org.apache.commons.lang.StringEscapeUtils.escapeHtml(line)}</td>
+      <td class="console">${org.apache.commons.text.StringEscapeUtils.escapeHtml4(line)}</td>
```

---

## 4. Symbols with no clean JDK equivalent

Seeing any of these is a strong signal to add `commons-lang3-api` rather than hand-rewrite:

`SystemUtils`, `time.FastDateFormat`, `time.DateUtils`, `Validate`, `ClassUtils.getAllInterfaces`,
`RandomStringUtils`, `exception.ExceptionUtils`, `SerializationUtils`, `builder.EqualsBuilder` /
`HashCodeBuilder` / `ToStringBuilder` / `CompareToBuilder`, `StringUtils.abbreviate`,
`StringUtils.stripEnd` / `stripStart`, `StringUtils.isAnyEmpty`, most of `ArrayUtils`.

## 5. Reference PRs

Native route: `script-security#624`, `structs#244`, `workflow-step-api#233`, `mailer#379`,
`display-url-api#282`, `ssh-credentials#263`, `workflow-support#336`, `cloudbees-folder#520`,
`durable-task#278`, `workflow-durable-task-step#475`, `ws-cleanup#257`, `ldap#618`.

Lang 3 route: `scm-api#340`, `credentials#641`, `git-client#1318`, `token-macro#285`,
`branch-api#542`, `pipeline-model-definition#812`, `github-branch-source#874`, `email-ext#630`,
`matrix-auth#178`, `ant#170`, `ionicons-api#83`, `ssh-agents#985`, `pipeline-graph-analysis#184`.

Hybrid (main native, tests lang3): `workflow-job#557`, `workflow-cps#1066`.

Import-only, dependency already present: `github-plugin#428`.

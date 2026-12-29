# pom.xml recipes for a baseline bump

Read this before editing `pom.xml`. Every version below is an example — resolve the real ones with
`scripts/baseline-status.py`, never by copying a number out of this file.

## The canonical shape

The baseline line appears in three places that must agree: the `jenkins.version` property, the BOM
artifactId, and (implicitly) the Java versions the Jenkinsfile tests. The `jenkins.baseline`
property is what keeps them in sync, and it is the shape the
[BOM README](https://github.com/jenkinsci/bom#usage) and most modern plugins use:

```xml
<properties>
  <!-- https://www.jenkins.io/doc/developer/plugin-development/choosing-jenkins-baseline/ -->
  <jenkins.baseline>2.555</jenkins.baseline>
  <jenkins.version>${jenkins.baseline}.3</jenkins.version>
</properties>
...
<dependencyManagement>
  <dependencies>
    <dependency>
      <groupId>io.jenkins.tools.bom</groupId>
      <artifactId>bom-${jenkins.baseline}.x</artifactId>
      <version>6931.vea_a_b_c6fd017d</version>
      <scope>import</scope>
      <type>pom</type>
    </dependency>
  </dependencies>
</dependencyManagement>
```

With that shape the bump is a two-line diff: the `jenkins.baseline` value and the BOM `<version>`.

**The micro version is not always `.3`.** Use exactly the version the documentation page
recommends. The rule it encodes: a historical LTS line (a newer line has shipped) gets its last
release, typically `.3`; the currently active line gets `.1`. So `<jenkins.version>` is
`${jenkins.baseline}.3` for a historical line and `${jenkins.baseline}.1` for the active one —
change the micro too when it differs, don't leave `.3` on a line that only has a `.1`.

## Recipe A — the plugin already has `jenkins.baseline`

Change two values. Nothing else in the pom moves.

```diff
-  <jenkins.baseline>2.504</jenkins.baseline>
+  <jenkins.baseline>2.555</jenkins.baseline>
   <jenkins.version>${jenkins.baseline}.3</jenkins.version>
...
-      <version>5506.va_222b_131ec34</version>
+      <version>6931.vea_a_b_c6fd017d</version>
```

## Recipe B — the plugin hardcodes `jenkins.version`

Introduce the property while you are there; it makes this bump and the next one a one-line change.

```diff
 <properties>
-  <jenkins.version>2.504.3</jenkins.version>
+  <!-- https://www.jenkins.io/doc/developer/plugin-development/choosing-jenkins-baseline/ -->
+  <jenkins.baseline>2.555</jenkins.baseline>
+  <jenkins.version>${jenkins.baseline}.3</jenkins.version>
 </properties>
...
-      <artifactId>bom-2.504.x</artifactId>
-      <version>5506.va_222b_131ec34</version>
+      <artifactId>bom-${jenkins.baseline}.x</artifactId>
+      <version>6931.vea_a_b_c6fd017d</version>
```

Grep for other users of the old literal before you finish: `git grep -n '2\.504'`. Some plugins
repeat the baseline in a profile, in `<jenkins.version>` of a test module, or in a comment.

## Recipe C — the plugin has no BOM at all

**First check whether it needs one.** Count the plugin dependencies:

```sh
grep -c 'io\.jenkins\.plugins\|org\.jenkins-ci\.plugins' pom.xml
```

A small plugin that declares no Jenkins plugin dependencies at all — icon sets, theme plugins,
trivial build steps — has nothing for a BOM to manage, and adding one is churn in a PR that is
supposed to be two lines. `avatar-plugin`, `postbuild-task-plugin`, `platformlabeler-plugin` and
`modernstatus-plugin` are all in this category. Leave them without a BOM.

Add one when the plugin *does* depend on other plugins. Without it those versions are unmanaged and
the bump will produce `requireUpperBoundDeps` failures the moment anything transitively pulls a
newer plugin.

```xml
<dependencyManagement>
  <dependencies>
    <dependency>
      <groupId>io.jenkins.tools.bom</groupId>
      <artifactId>bom-${jenkins.baseline}.x</artifactId>
      <version><!-- resolve with baseline-status.py --></version>
      <scope>import</scope>
      <type>pom</type>
    </dependency>
  </dependencies>
</dependencyManagement>
```

Then delete the `<version>` from every `io.jenkins.plugins` / `org.jenkins-ci.plugins` dependency
the BOM now manages. Leave versions on anything the BOM does not manage.

## Recipe D — the plugin tracks `bom-weekly`

`bom-weekly` follows weekly core, not an LTS line. If `jenkins.version` is an LTS release, the
plugin should be on `bom-<line>.x`, not `bom-weekly` — switch it as part of the bump. If the
plugin genuinely builds against weekly core, leave `bom-weekly` alone and only bump its version.

## Multi-module plugins

`jenkins.version` belongs in the aggregator's `<properties>` and the BOM import in the
aggregator's `<dependencyManagement>`; modules inherit both. If a module pom sets its own
`jenkins.version`, it is a bug — bump it to match rather than leaving two baselines in one build.
`baseline-status.py` prints the module list when it finds one.

## Parent POM

The baseline bump does not require a parent bump, but a stale parent is the usual cause of a
puzzling failure afterwards (a Java level, an enforcer rule, or a `jenkins-test-harness` range that
predates the new core). If `baseline-status.py` shows the parent is behind, bump it in the same PR
and say so in the body:

```sh
curl -s "https://repo.jenkins-ci.org/api/search/latestVersion?g=org.jenkins-ci.plugins&a=plugin"
```

Never hardcode a parent version — resolve it. If the parent bump drags in unrelated failures that
this change cannot fix, revert the parent bump and keep the baseline bump; note it in the PR.

**A parent that is too old for the new baseline fails loudly and confusingly.** The giveaway is
`EnforceBytecodeVersion` banning Jenkins itself:

```
Rule 5: EnforceBytecodeVersion failed with message:
Found Banned Dependency: org.jenkins-ci.main:jenkins-core:jar:2.555.3
Found Banned Dependency: org.jenkins-ci:task-reactor:jar:1.10
```

The parent is enforcing an older maximum bytecode level than the new core is compiled to. It is not
a dependency problem and no exclusion fixes it — bump the parent. `configuration-as-code-plugin` on
parent `6.2138` hit exactly this moving to a 2.555 baseline.

## What the bump can break in the pom

- **Explicit `<version>` pins now older than the BOM's** → `requireUpperBoundDeps` fails. Delete
  the pin and let the BOM manage it.
- **`requireUpperBoundDeps` with no pin of yours involved.** The newer BOM raises a *plugin*
  dependency, whose newer transitive tree wants a newer library than something else in the tree
  still drags in — and Maven's nearest-wins picks the older one because it sits at a shallower
  depth. Read the enforcer's two paths: the losing (older) one is usually shorter.

  `azure-artifact-manager` hit exactly this. `bom-2.555.x` raised `windows-azure-storage`
  469 → 535; that version's `azure-sdk` reaches `jakarta.xml.bind-api:4.0.5` at depth 5, while the
  same plugin's `tika-core:1.28.5` offers `2.3.3` at depth 3 and wins:

  ```
  Require upper bound dependencies error for jakarta.xml.bind:jakarta.xml.bind-api:2.3.3
    +-windows-azure-storage:535 +-tika-core:1.28.5 +-jakarta.xml.bind-api:2.3.3
    +-windows-azure-storage:535 +-azure-sdk:290 +-jackson2-api +-jakarta-xml-bind-api +-4.0.5
  ```

  The fix is to declare the API **plugin** at depth 1, so its library lands at depth 2 and wins.
  Versionless — the BOM manages it:

  ```xml
  <dependency>
    <groupId>io.jenkins.plugins</groupId>
    <artifactId>jakarta-xml-bind-api</artifactId>
  </dependency>
  ```

  Prefer this to `<exclusions>` on the offending dependency: an exclusion removes the library from
  one path only and silently breaks if the tree reshuffles. Add a one-line comment saying which
  transitive conflict the declaration resolves, or the next person will delete it as unused.
- **A dependency the new BOM line does not manage.** BOM lines drop plugins that stopped releasing.
  If a dependency loses its managed version, the build fails with "'dependencies.dependency.version'
  is missing" — pin it explicitly, at the newest release compatible with the new baseline.
- **Detached plugins.** Moving the baseline *forward* never adds implied dependencies (anything
  newer than 2.356 is clear), but a plugin that was working around an old core with an explicit
  dependency on a detached plugin may now be able to drop it. Optional cleanup — do not bundle it
  into a bump PR unless it is one line.
- **`<maven.compiler.release>` or `<java.level>` overrides** left over from an older baseline.
  The parent derives the right level from `jenkins.version`; a hardcoded override that is now
  *below* the new baseline's minimum Java is wrong. Remove it rather than raising it.

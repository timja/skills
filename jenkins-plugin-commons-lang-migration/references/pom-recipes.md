# pom.xml recipes

## Rule zero

Jenkins plugins **never** depend on `org.apache.commons:commons-lang3` directly. Always the
`commons-lang3-api` HPI, so the classes load once in the plugin classloader instead of being
shaded into every plugin. Jenkins core explicitly excludes `org.apache.commons:commons-lang3` and
`org.apache.commons:commons-text` from what it exposes (`jenkins/core/pom.xml`, banned-dependencies
rule), so there is no "just use core's copy" option either.

Coordinates:

| | groupId | artifactId |
|---|---|---|
| Commons Lang 3 | `io.jenkins.plugins` | `commons-lang3-api` |
| Commons Text | `io.jenkins.plugins` | `commons-text-api` |

`commons-text-api` already depends on `commons-lang3-api` and excludes the raw `commons-lang3` jar,
so declaring both is fine and is what `credentials-plugin` does.

---

## Recipe A — the normal case (plugin already imports the Jenkins plugin BOM)

No `<version>`, no `<scope>`, no `<exclusions>`, no `<dependencyManagement>` entry. The BOM
manages it.

```xml
    <dependency>
      <groupId>io.jenkins.plugins</groupId>
      <artifactId>commons-lang3-api</artifactId>
    </dependency>
    <dependency>
      <groupId>io.jenkins.plugins</groupId>
      <artifactId>commons-text-api</artifactId>
    </dependency>
```

Place it in the main `<dependencies>` block, in whatever order the file already uses (usually
alphabetical among the other `io.jenkins.plugins` entries). Match the file's indentation — bot PRs
have inserted 4-space blocks into 8-space lists; don't.

The BOM that supplies the version looks like this and should already be present:

```xml
  <dependencyManagement>
    <dependencies>
      <dependency>
        <groupId>io.jenkins.tools.bom</groupId>
        <artifactId>bom-${jenkins.baseline}.x</artifactId>
        <version>5473.vb_9533d9e5d88</version>
        <type>pom</type>
        <scope>import</scope>
      </dependency>
    </dependencies>
  </dependencyManagement>
```

## Recipe B — test scope only

Use when `src/main` was rewritten natively and only tests still need lang3. Test code is not
shipped, so a runtime plugin dependency would be wrong (`workflow-job#557`, `workflow-cps#1066`).

```xml
    <dependency>
      <groupId>io.jenkins.plugins</groupId>
      <artifactId>commons-lang3-api</artifactId>
      <scope>test</scope>
    </dependency>
```

## Recipe C — plugin with no BOM

Add the BOM first, then Recipe A. If the baseline is too old for a BOM line to exist, bump it
(`ionicons-api#83`):

```xml
-        <jenkins.baseline>2.479</jenkins.baseline>
+        <jenkins.baseline>2.504</jenkins.baseline>
         <jenkins.version>${jenkins.baseline}.1</jenkins.version>
```

```xml
    <dependencyManagement>
        <dependencies>
            <dependency>
                <groupId>io.jenkins.tools.bom</groupId>
                <artifactId>bom-${jenkins.baseline}.x</artifactId>
                <version>5085.v05cc65a_936d3</version>
                <scope>import</scope>
                <type>pom</type>
            </dependency>
        </dependencies>
    </dependencyManagement>
```

Resolve a current BOM version rather than copying the one above:

```sh
curl -s "https://repo.jenkins-ci.org/api/search/latestVersion?g=io.jenkins.tools.bom&a=bom-2.504.x"
```

## Recipe D — the enforcer ban (the "done" marker)

```xml
  <properties>
    <ban-commons-lang-2.skip>false</ban-commons-lang-2.skip>
  </properties>
```

It sits alongside its siblings, e.g. in `ssh-agents#985`:

```xml
    <ban-junit4-imports.skip>false</ban-junit4-imports.skip>
    <spotless.check.skip>false</spotless.check.skip>
    <no-test-jar>false</no-test-jar>
    <ban-commons-lang-2.skip>false</ban-commons-lang-2.skip>
```

**Parent floor:** `org.jenkins-ci.plugins:plugin` >= `6.2116.v7501b_67dc517` (released 2026-01-14,
[plugin-pom#1338](https://github.com/jenkinsci/plugin-pom/pull/1338)). Below that the property is
inert. Bump the parent when needed:

```xml
   <parent>
     <groupId>org.jenkins-ci.plugins</groupId>
     <artifactId>plugin</artifactId>
-    <version>6.2111.v8b_6a_1d599df3</version>
+    <version>6.2116.v7501b_67dc517</version>
   </parent>
```

Resolve the latest rather than hardcoding:

```sh
curl -s "https://repo.jenkins-ci.org/api/search/latestVersion?g=org.jenkins-ci.plugins&a=plugin"
```

The rule itself, from `plugin-pom/pom.xml` — this is what the failure looks like:

```xml
          <execution>
            <id>check-commons-lang-imports</id>
            <goals>
              <goal>enforce</goal>
            </goals>
            <phase>process-sources</phase>
            <configuration>
              <rules>
                <RestrictImports>
                  <reason>Use Commons Lang 2 (org.apache.commons.lang.*)</reason>
                  <bannedImports>
                    <bannedImport>org.apache.commons.lang.**</bannedImport>
                  </bannedImports>
                </RestrictImports>
              </rules>
              <skip>${ban-commons-lang-2.skip}</skip>
            </configuration>
          </execution>
```

Because it runs at `process-sources`, `mvn -B -ntp -DskipTests compile` is enough to prove there
are no `org.apache.commons.lang.*` imports left. It scans **import statements only** — fully
qualified references in `.groovy`, `.jelly` and `.template` resources are invisible to it.

---

## Multi-module plugins

Add the dependency to each module that actually needs it, not to the aggregator. In
`pipeline-model-definition#812` that meant `pipeline-model-api/pom.xml`,
`pipeline-model-definition/pom.xml` and `pipeline-model-extensions/pom.xml` separately. The
`ban-commons-lang-2.skip` property, by contrast, belongs in the parent `<properties>` so it covers
every module.

## When no pom change is needed at all

- **Native route** — Commons Lang 2 arrives transitively from core in `provided` scope, so there is
  usually no `<dependency>` block to delete. Removing the last import is the whole change.
- **Already declared** — `github-plugin#428` and `git-plugin#1806` already had `commons-lang3-api`;
  the stale `org.apache.commons.lang` imports were just resolving against core. Pure import fix.

## Version floors, if you are ever forced to pin explicitly

`commons-lang3` 3.18.0 is the fix for CVE-2025-48924, so never pin below that. Current releases:

```sh
curl -s "https://repo.jenkins-ci.org/api/search/latestVersion?g=io.jenkins.plugins&a=commons-lang3-api"
curl -s "https://repo.jenkins-ci.org/api/search/latestVersion?g=io.jenkins.plugins&a=commons-text-api"
```

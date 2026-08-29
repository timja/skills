# Versioning recipes for JEP-229 CD

Read before editing `pom.xml`. The version expression, the properties and `.mvn/` all have to agree;
picking an option means changing all of them together. Every hunk below is the shape found in
plugins that release today.

The version is computed by the `git-changelist-maven-extension`, which sets `changelist` to
`.v<abbreviated sha>` prefixed by the commit count, following `changelist.format` from
`.mvn/maven.config`. Outside a release it stays at the literal property value.

## 1. Option A — fully automated

The default. The whole version is generated; nobody edits a number again.

```diff
-  <version>1.42-SNAPSHOT</version>
+  <version>${changelist}</version>

   <properties>
-    <revision>1.42</revision>
+    <changelist>999999-SNAPSHOT</changelist>
```

| | value |
|---|---|
| release | `123.vabcdef456789` |
| snapshot | `999999-SNAPSHOT` |

`<revision>` must be **deleted**, not left behind — it is unused under option A and misleads the
next reader. `theme-manager-plugin` and `jobcacher-plugin` are both on this option.

## 2. Option B — manually controlled prefix

For a maintainer who wants a leading number they bump by hand, usually to signal a generation of
the plugin.

```diff
-  <version>2.3-SNAPSHOT</version>
+  <version>${revision}.${changelist}</version>

   <properties>
+    <revision>2</revision>
     <changelist>999999-SNAPSHOT</changelist>
```

| | value |
|---|---|
| release | `2.321.vabcdef456789` |
| snapshot | `2.999999-SNAPSHOT` |

`custom-folder-icon-plugin` uses exactly this, with `<revision>2</revision>`.

## 3. Option C — wrapped component

For plugins that bundle an external library and want its version visible in the plugin version.
Note the `-` separator rather than `.`.

```diff
-  <version>4.0.0-SNAPSHOT</version>
+  <version>${revision}-${changelist}</version>

   <properties>
+    <revision>4.0.0</revision>
     <changelist>999999-SNAPSHOT</changelist>
```

| | value |
|---|---|
| release | `4.0.0-123.vabcdef456789` |
| snapshot | `4.0.0-999999-SNAPSHOT` |

Declare the wrapped dependency with `<version>${revision}</version>` so the two can never drift.

## 4. Incrementals bootstrap

Needed only when `scripts/cd-status.py` reports step 3 as outstanding. Plugins generated from a
recent `jenkinsci/archetypes` already have all of it.

`.mvn/extensions.xml`:

```xml
<extensions xmlns="http://maven.apache.org/EXTENSIONS/1.0.0" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="http://maven.apache.org/EXTENSIONS/1.0.0 http://maven.apache.org/xsd/core-extensions-1.0.0.xsd">
  <extension>
    <groupId>io.jenkins.tools.incrementals</groupId>
    <artifactId>git-changelist-maven-extension</artifactId>
    <version>1.13</version>
  </extension>
</extensions>
```

`.mvn/maven.config` — exactly these three lines, nothing else:

```
-Pconsume-incrementals
-Pmight-produce-incrementals
-Dchangelist.format=%d.v%s
```

`<scm>` must carry `${scmTag}`, or the released pom points at whatever ref was hard-coded:

```diff
   <scm>
     <connection>scm:git:https://github.com/${gitHubRepo}</connection>
     <developerConnection>scm:git:https://github.com/${gitHubRepo}</developerConnection>
-    <tag>HEAD</tag>
+    <tag>${scmTag}</tag>
     <url>https://github.com/${gitHubRepo}</url>
   </scm>
```

And `<project.build.outputTimestamp>` must be removed under every option — the extension derives a
reproducible timestamp from the commit, and a pinned literal fights it.

## 5. Incompatible changes

Get the version the *next* release will carry, then declare the break in the same pull request:

```sh
mvn validate help:evaluate -Dexpression=project.version -Dset.changelist
```

If that prints `123.vXXXXXXXX`, the next release is at least `124`:

```xml
<properties>
  <hpi.compatibleSinceVersion>124</hpi.compatibleSinceVersion>
</properties>
```

Label the pull request `breaking` or `removed` so it lands in the right release-note section — both
are also "interesting" categories, so the release happens.

## 6. Fallback manual release

Only when CD is not enabled exclusively (`cd: {enabled: true, exclusive: false}` in the permissions
file). From an up-to-date default branch with a clean tree:

```sh
git checkout main || git checkout master
git pull --ff-only
mvn -Dset.changelist \
  -Pquick-build \
  -P-consume-incrementals \
  -DaltDeploymentRepository=maven.jenkins-ci.org::default::https://repo.jenkins-ci.org/releases/ \
  clean deploy
```

## What fails where

| Symptom | Cause | Fix |
|---|---|---|
| `project.version` is literally `${changelist}` | the extension did not load | `.mvn/extensions.xml` missing or wrong artifact — section 4 |
| release version has no `.v<sha>` suffix | `changelist.format` absent | add `-Dchangelist.format=%d.v%s` to `.mvn/maven.config` |
| `-Dset.changelist` fails with a dirty-tree error | uncommitted changes | commit, or add `-Dignore.dirt` for a preview only |
| release pom's `<scm><tag>` is `HEAD` | `${scmTag}` not used | section 4 |
| build warns about a non-reproducible timestamp | leftover `project.build.outputTimestamp` | delete the property |
| version resolves to `1.999999-SNAPSHOT` when option A was intended | `<version>${revision}.${changelist}</version>` still in place | section 1 |

# POM anatomy for a BOM addition

Every recipe below is a real hunk from `jenkinsci/bom`. Copy the shape exactly; the build checks
more of it than you would expect.

## 1. The plain entry — two files, five lines each

This is the whole of a normal addition. Real diff, `117a55a2` (build-token-root, PR #7076):

`bom-weekly/pom.xml`, inside `<dependencyManagement><dependencies>`, **with** an explicit version:

```xml
      <dependency>
        <groupId>org.jenkins-ci.plugins</groupId>
        <artifactId>build-token-root</artifactId>
        <version>365.v717f8685a_09e</version>
      </dependency>
```

`sample-plugin/pom.xml`, inside the top-level `<dependencies>`, **without** a version and with
`test` scope:

```xml
    <dependency>
      <groupId>org.jenkins-ci.plugins</groupId>
      <artifactId>build-token-root</artifactId>
      <scope>test</scope>
    </dependency>
```

`git diff --stat` for a clean addition is exactly:

```
 bom-weekly/pom.xml    | 5 +++++
 sample-plugin/pom.xml | 5 +++++
```

Anything more means one of the recipes below applies — or that something is wrong.

## 2. The test-jar entry — property plus a second dependency

For a plugin that publishes a test-jar (its own pom sets `<no-test-jar>false</no-test-jar>`),
`CONTRIBUTING.md:59-61` requires a `tests` classifier entry, and a property so the version is not
repeated. Live example, `bom-weekly/pom.xml:16` and `:177-182`:

```xml
  <properties>
    <checks-api.version>415.vf022234a_931d</checks-api.version>
  </properties>
```

```xml
      <dependency>
        <groupId>io.jenkins.plugins</groupId>
        <artifactId>checks-api</artifactId>
        <version>${checks-api.version}</version>
      </dependency>
      <dependency>
        <groupId>io.jenkins.plugins</groupId>
        <artifactId>checks-api</artifactId>
        <version>${checks-api.version}</version>
        <classifier>tests</classifier>
      </dependency>
```

The properties block is sorted by hand, roughly alphabetically, and is not covered by the sort
check. Property naming is inconsistent in the existing file — both `<git-plugin.version>` and
`<checks-api.version>` styles are present. Match the neighbouring entries rather than inventing a
third convention.

`sample-plugin/pom.xml` gets only the plain test-scoped entry; the `tests` classifier belongs in
the BOM, not the sample.

## 3. The LTS pin — when the latest release is too new for a line

`bom-2.x/pom.xml` files exist only to override the next-newer line. If the plugin's `requiredCore`
exceeds a line's baseline, the latest version cannot go in that line, so pin the newest version
that does fit. `plugin-info.py` computes both the verdict and the version.

Real pair, `8f8aade5` (Safe Restart) — the new version in weekly:

```xml
      <dependency>
        <groupId>org.jenkins-ci.plugins</groupId>
        <artifactId>saferestart</artifactId>
        <version>102.v4dc1b_9636a_ee</version>
      </dependency>
```

and the older one in the LTS line's own `<dependencyManagement><dependencies>`:

```xml
      <dependency>
        <groupId>org.jenkins-ci.plugins</groupId>
        <artifactId>saferestart</artifactId>
        <version>101.vc7fa_8ca_dd18b_</version>
      </dependency>
```

Never solve this by lowering the version in `bom-weekly`. The line baselines live in
`sample-plugin/pom.xml`'s profiles (`2.568.1`, `2.555.3`, `2.541.3` at the time of writing), and
`mvn test -P2.nnn.x` is what surfaces the problem otherwise.

## 4. Transitive fallout — managed in the BOM, not declared in the sample

`check.groovy` requires every plugin on the sample's test classpath to come from
`dependencyManagement`. A new plugin drags in its own non-optional plugin dependencies, and any of
those not already managed will fail the build with:

```
Plugin dependency on <groupId>:<artifactId> is not from dependencyManagement
```

Fix by adding each one to `bom-weekly/pom.xml` using recipe 1 — and **not** to
`sample-plugin/pom.xml`. `CONTRIBUTING.md:55-57`:

> Avoid adding transitive dependencies to `sample-plugin/pom.xml`. It is supposed to look as much
> as possible like a real plugin, and a real plugin should only declare its direct dependencies and
> not its transitive dependencies.

Optional dependencies are not transitive in Maven, so they do not need managing on the new
plugin's account.

## Sorting

Two mechanisms, one order:

- **Spotless `sortPom`**, configured in the Jenkins parent POM with
  `<sortDependencies>scope,groupId,artifactId</sortDependencies>`. Scope comes first, which is why
  `sample-plugin/pom.xml` has a small compile-scoped block above the long test-scoped list — a new
  plugin joins the test block, never the top. `mvn spotless:apply` fixes placement and formatting.
- **`sample-plugin/check.groovy:23-36`**, which independently compares managed plugin entries
  case-insensitively on groupId, then artifactId, and fails with `Managed plugin dependencies
  should be sorted:`. This check is skipped when an `2.n.x` profile is active
  (`check.groovy:20-21`), so a mis-sorted entry only surfaces on the weekly build.

Sorting is by groupId first, so the groupId decides everything about placement — and it is not
derivable from the plugin's name. `hashicorp-vault-plugin` is `com.datapipe.jenkins.plugins`;
`groovy-postbuild` is `org.jvnet.hudson.plugins`.

## What fails where

| Failure message | Source | Means |
|---|---|---|
| `Managed plugin dependency <ga> not listed in test classpath of sample plugin` | `check.groovy:12` | In `bom-weekly` but missing from `sample-plugin/pom.xml` |
| `Managed plugin dependencies should be sorted: …` | `check.groovy:33` | Wrong insert position — run `mvn spotless:apply` |
| `Plugin dependency on <ga> is not from dependencyManagement` | `check.groovy:60` | Unmanaged transitive plugin — recipe 4 |
| Enforcer `RequireUpperBoundDeps` | plugin parent POM | Two managed plugins disagree on a shared dependency's version; usually means bumping the other one too |
| A plugin requires a newer core than the line | `mvn test -P2.nnn.x` | Recipe 3 |

All of these run during `mvn clean install` at the repository root — which is also all that a
plain pull request runs, since PCT is gated behind the `full-test` / `weekly-test` labels
(`Jenkinsfile:112`).

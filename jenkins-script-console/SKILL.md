---
name: jenkins-script-console
description: >-
  Runs Groovy on a local or development Jenkins controller through the script console
  (/scriptText), handling the CSRF crumb and session cookie that make plain curl fail with
  "No valid crumb was included in the request". Use when asked to use the script console, to
  trigger or wait for builds, create or load a job from a config.xml under JENKINS_HOME/jobs,
  delete builds, inspect a TestResultAction or other build data, check which plugin version is
  running, or find the stack trace behind an "Oops! A problem occurred" page's Logging ID — for
  example against an `mvn hpi:run` instance at http://localhost:8080/jenkins.
license: MIT
compatibility: >-
  Requires Python 3.8+. Needs Overall/Administer on the target controller: anonymous on a
  development instance, or JENKINS_USER / JENKINS_API_TOKEN.
metadata:
  author: jenkinsci
  version: "1.0"
---

# Jenkins script console

The script console runs arbitrary Groovy with full administrator rights inside the controller
JVM. Only point it at an instance the user named, normally a local `mvn hpi:run` controller. Never
run it against ci.jenkins.io or a production controller unless the user explicitly asks for that
instance, and confirm before anything destructive (deleting jobs or builds, changing security,
restarting) on an instance you did not create the data on.

## Running a script

Write the Groovy to a file and pass it to the helper; this avoids shell quoting problems.

```sh
export JENKINS_SCRIPT_CONSOLE_URL=http://localhost:8080/jenkins   # the root URL, including any context path
scripts/script_console.py check.groovy
scripts/script_console.py -e 'println Jenkins.VERSION'
scripts/script_console.py - < check.groovy
```

The URL deliberately uses its own variable rather than `JENKINS_URL`, which other tools point at
ci.jenkins.io. Output is whatever the script prints, followed by `Result: <value>` when the last
expression is non-null; end with `return null` or a `println` to keep it clean. A script exception
comes back as a stack trace in the output with HTTP 200, so read the output, not just the exit
code. A non-200 means the request itself failed: 403 without a crumb error usually means the user
lacks Administer.

## Recipes

**Which plugin build is running** — confirm before validating a change, since `hpi:run` picks up
Jelly and static resources live but Java changes only after a restart:

```groovy
println Jenkins.get().pluginManager.getPlugin('junit').version   // e.g. 999999-SNAPSHOT (private-<sha>-<user>)
```

If `getPlugin` returns null, or a job's `config.xml` fails with `CannotResolveClassException:
flow-definition`, plugins failed to load. `hpi:run` starts the core from the pom's
`jenkins.version`, and plugins previously installed into `JENKINS_HOME/plugins` may need a newer
one; the startup log says `Jenkins (x.y) or higher required`. Restart with
`mvn hpi:run -Djenkins.version=<a version at least that new>`.

**Load a job written straight into `JENKINS_HOME/jobs/<name>/config.xml`** without reloading all
of Jenkins, then re-apply the file after editing it:

```groovy
def j = Jenkins.get()
def item = j.getItem('my-job')
if (item == null) {
    item = hudson.model.Items.load(j, new File(j.rootDir, 'jobs/my-job'))
    j.putItem(item)
} else {
    item.updateByXml(new javax.xml.transform.stream.StreamSource(new File(item.rootDir, 'config.xml')))
}
```

**Trigger builds one after another and wait for each:**

```groovy
def item = Jenkins.get().getItem('my-job')
(1..5).each {
    def b = item.scheduleBuild2(0).get()
    println "#${b.number} ${b.result}"
}
```

`scheduleBuild2(0).get()` blocks the script console request until the build finishes; keep the
loop short or raise `--timeout`. If every build fails, read the first lines of the log rather than
assuming the job is fine: `println item.lastBuild.log.readLines().take(20).join('\n')`.

**Start over on a job you created** (confirm first on anything else):

```groovy
def item = Jenkins.get().getItem('my-job')
item.builds.each { it.delete() }
item.updateNextBuildNumber(1)
```

**Inspect test results:**

```groovy
def r = Jenkins.get().getItem('my-job').lastBuild.getAction(hudson.tasks.junit.TestResultAction).result
r.failedTests.each { println "${it.fullName} age=${it.age}" }
```

**Find the error behind "Oops! A problem occurred while processing the request / Logging ID=…":**

```groovy
def id = '<logging id from the page>'
Jenkins.logRecords.findAll { it.message?.contains(id) || it.parameters?.any { p -> "$p".contains(id) } }
        .each { println it.message; it.thrown?.printStackTrace(new PrintWriter(out)) }
return null
```

## Pipeline jobs created for testing

A Pipeline job created this way runs its script in the Groovy sandbox like any other. The sandbox
rejects some ordinary Groovy, for example `StringBuilder << x`
(`RejectedAccessException: ... DefaultGroovyMethods leftShift`); build strings with `+=` instead,
and use steps like `writeFile` inside `node {}` to produce input files such as JUnit XML.

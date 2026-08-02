# Connecting to a Jenkins MCP Server

The [`mcp-server`](https://plugins.jenkins.io/mcp-server/) Jenkins plugin turns a Jenkins instance
into an MCP server. It is installed on **ci.jenkins.io**, which is where jenkinsci plugin pull
requests build.

Anonymous access is refused there (`anonymous is missing the Overall/Read permission`), so an API
token is required even for public jobs.

## 1. Mint an API token

1. Sign in to the Jenkins instance (for the Jenkins project: <https://ci.jenkins.io/>).
2. Go to **`<JENKINS_URL>/me/security/`**.
3. Under **API Token**, *Add new Token*, name it, *Generate*, and copy the value — it is shown once.

The token is a password. Do not commit it, do not paste it into a file inside a repository, and do
not put it in a shell command that will be recorded. If one leaks, revoke it on the same page.

## 2. Export the environment variables

```sh
export JENKINS_URL=https://ci.jenkins.io      # optional, this is the default
export JENKINS_USER=<your-jenkins-user-id>    # the id, not the display name
export JENKINS_API_TOKEN=<the-token>
```

Put these in whatever your shell reads at startup, or in a secrets manager. Verify:

```sh
scripts/jenkins-mcp.py whoAmI
```

which should print your full name. `HTTP 401` means the user id or token is wrong.

That is all `scripts/jenkins-mcp.py` needs — the rest of this file is optional.

## 3. Optional: register the server with the harness

Registering it lets the agent call `getBuild`, `searchBuildLog` and friends as native tools instead
of shelling out. The script remains the fallback and needs no registration.

The MCP endpoint is `<JENKINS_URL>/mcp-server/mcp` (streamable HTTP). Authentication is HTTP Basic:

```sh
export JENKINS_BASIC_AUTH=$(printf '%s:%s' "$JENKINS_USER" "$JENKINS_API_TOKEN" | base64)
```

### Project-scoped, no secret on disk

`.mcp.json` in the repository root. Claude Code expands `${VAR}` from the environment, so the file
itself is safe to commit:

```json
{
  "mcpServers": {
    "jenkins": {
      "type": "http",
      "url": "https://ci.jenkins.io/mcp-server/mcp",
      "headers": {
        "Authorization": "Basic ${JENKINS_BASIC_AUTH}"
      }
    }
  }
}
```

### Or user-scoped

```sh
claude mcp add jenkins https://ci.jenkins.io/mcp-server/mcp \
    --transport http \
    --header "Authorization: Basic $JENKINS_BASIC_AUTH"
```

Note this writes the encoded credentials into the user config in plain text. Prefer the `.mcp.json`
form above.

Other clients use the same shape, for example:

```json
{
  "mcpServers": {
    "jenkins": {
      "type": "streamableHttp",
      "url": "https://ci.jenkins.io/mcp-server/mcp",
      "headers": { "Authorization": "Basic <base64 user:token>" }
    }
  }
}
```

If streamable HTTP misbehaves, the plugin also exposes SSE at `<JENKINS_URL>/mcp-server/sse` with
the message endpoint at `<JENKINS_URL>/mcp-server/message`.

## 4. Tools the server exposes

Confirmed against ci.jenkins.io (`Jenkins MCP Server Plugin 0.178.vffe5a_e770f3b_`). Run
`scripts/jenkins-mcp.py --list-tools` for the live list with argument names.

| Tool | Required args | Notes |
|---|---|---|
| `getBuild` | `jobFullName` | omit `buildNumber` for the last build; `tree` trims the response |
| `getBuildLog` | `jobFullName` | `skip`, `limit`, `cursor`; negative `skip` reads from the end |
| `searchBuildLog` | `jobFullName`, `pattern` | `useRegex`, `ignoreCase`, `maxMatches`, `contextLines` |
| `getTestResults` | `jobFullName` | `onlyFailingTests` |
| `getFlakyFailures` | `jobFullName` | tells you not to chase a flake |
| `getWarnings` | `jobFullName` | **pass `checkId`** or you get every analyser |
| `getJob` / `getJobs` | `jobFullName` / `parentFullName` | `getJobs` paginates with `skip`/`limit` |
| `getBuildScm` / `getJobScm` / `getBuildChangeSets` | `jobFullName` | |
| `findJobsWithScmUrl` | `scmUrl` | locate a job from a git URL |
| `whoAmI` / `getStatus` | — | connectivity and permission check |
| `triggerBuild` / `rebuildBuild` / `replayBuild` / `updateBuild` | `jobFullName` | **write operations** — confirm with the user first |
| `getQueueItem` | `id` | |
| `getReplayScripts` | `jobFullName` | Pipeline jobs only |

`triggerBuild`, `rebuildBuild`, `replayBuild` and `updateBuild` change state on a shared CI server.
Do not call them without the user explicitly asking.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `HTTP 401` / `403` | wrong user id or token; `JENKINS_USER` must be the id, not the display name |
| `HTTP 404` at `/mcp-server/mcp` | the `mcp-server` plugin is not installed on that Jenkins |
| `HTTP 400` on a hand-rolled `curl` | missing `Accept: application/json, text/event-stream` header |
| `anonymous is missing the Overall/Read permission` | no credentials reached the server |
| `no results were found` | wrong `jobFullName`, or the PR branch job was pruned after merge |

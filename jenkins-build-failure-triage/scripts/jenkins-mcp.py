#!/usr/bin/env python3
"""Call tools on a Jenkins MCP Server (the `mcp-server` Jenkins plugin) over HTTP.

Standalone client so this works whether or not the MCP server is registered with the
agent harness. Python 3.8+, standard library only.

Credentials come from the environment:

    JENKINS_URL         base URL, default https://ci.jenkins.io
    JENKINS_USER        Jenkins user id
    JENKINS_API_TOKEN   API token from <JENKINS_URL>/me/security/

See references/mcp-setup.md.

Examples:
    jenkins-mcp.py --list-tools
    jenkins-mcp.py getBuild --jobFullName Plugins/ant-plugin/PR-170
    jenkins-mcp.py getTestResults --jobFullName Plugins/ant-plugin/PR-170 --onlyFailingTests true
    jenkins-mcp.py searchBuildLog --jobFullName Plugins/ant-plugin/PR-170 \\
        --pattern '\\[ERROR\\]' --useRegex true --maxMatches 20 --contextLines 3
    jenkins-mcp.py getBuildLog --jobFullName Plugins/ant-plugin/PR-170 --skip -200 --limit 200

Exit codes:
    0  tool call succeeded
    1  tool call returned an error, or the build/job was not found
    2  missing or rejected credentials, or the server is unreachable
    3  bad arguments
"""

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_URL = "https://ci.jenkins.io"
PROTOCOL_VERSION = "2024-11-05"
# Harnesses truncate very large tool results; cap ourselves and say so.
DEFAULT_MAX_CHARS = 30000


class McpError(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


class JenkinsMcp:
    def __init__(self, base_url, user, token, timeout=90):
        self.endpoint = base_url.rstrip("/") + "/mcp-server/mcp"
        self.auth = base64.b64encode(f"{user}:{token}".encode()).decode()
        self.timeout = timeout
        self.session_id = None
        self._next_id = 0

    def _post(self, payload, notify=False):
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": "Basic " + self.auth,
        }
        if self.session_id:
            headers["mcp-session-id"] = self.session_id
        req = urllib.request.Request(
            self.endpoint, data=json.dumps(payload).encode(), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                if self.session_id is None:
                    self.session_id = resp.headers.get("mcp-session-id")
                body = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:400]
            if e.code in (401, 403):
                raise McpError(
                    f"Jenkins rejected the credentials (HTTP {e.code}). Check JENKINS_USER and "
                    f"JENKINS_API_TOKEN; see references/mcp-setup.md.\n{detail}",
                    2,
                )
            if e.code == 404:
                raise McpError(
                    f"No MCP endpoint at {self.endpoint} (HTTP 404) — is the `mcp-server` "
                    f"Jenkins plugin installed?",
                    2,
                )
            raise McpError(f"HTTP {e.code} from {self.endpoint}: {detail}", 2)
        except urllib.error.URLError as e:
            raise McpError(f"Cannot reach {self.endpoint}: {e.reason}", 2)

        if notify:
            return None
        return self._decode(body)

    @staticmethod
    def _decode(body):
        """The server answers as plain JSON or as an SSE stream of `data:` frames."""
        frames = [ln[6:] for ln in body.splitlines() if ln.startswith("data: ")]
        text = frames[-1] if frames else body
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise McpError(f"Unparseable response from Jenkins: {body[:400]}", 2)

    def _rpc(self, method, params=None):
        self._next_id += 1
        payload = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if params is not None:
            payload["params"] = params
        resp = self._post(payload)
        if "error" in resp:
            err = resp["error"]
            raise McpError(f"{method} failed: {err.get('message', err)}", 1)
        return resp.get("result", {})

    def connect(self):
        self._rpc(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "jenkins-build-failure-triage", "version": "1.0"},
            },
        )
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, notify=True)
        return self

    def list_tools(self):
        return self._rpc("tools/list").get("tools", [])

    def call(self, name, arguments):
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        parts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
        text = "\n".join(parts)
        payload = text
        try:
            payload = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            pass
        return payload, bool(result.get("isError"))


def coerce(value):
    """Turn a CLI string into the JSON type the tool schema expects."""
    low = value.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low == "null":
        return None
    try:
        return int(value)
    except ValueError:
        pass
    if value and value[0] in "[{":
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass
    return value


def parse_tool_args(pairs):
    """Parse `--name value` / `--name=value` / bare `--flag` into a dict."""
    args = {}
    i = 0
    while i < len(pairs):
        item = pairs[i]
        if not item.startswith("--"):
            raise McpError(f"expected --name before {item!r}", 3)
        if "=" in item:
            key, _, val = item[2:].partition("=")
            args[key] = coerce(val)
            i += 1
            continue
        key = item[2:]
        if i + 1 < len(pairs) and not pairs[i + 1].startswith("--"):
            args[key] = coerce(pairs[i + 1])
            i += 2
        else:
            args[key] = True
            i += 1
    return args


def emit(payload, max_chars):
    text = payload if isinstance(payload, str) else json.dumps(payload, indent=2)
    if max_chars and len(text) > max_chars:
        print(text[:max_chars])
        print(
            f"\n[jenkins-mcp: output truncated at {max_chars} of {len(text)} characters. "
            f"Narrow the query — use searchBuildLog instead of getBuildLog, lower --maxMatches, "
            f"or raise --max-chars.]",
            file=sys.stderr,
        )
    else:
        print(text)


def main(argv):
    parser = argparse.ArgumentParser(
        prog="jenkins-mcp.py",
        description="Call a tool on a Jenkins MCP Server.",
        epilog="Tool arguments are passed through as --name value; see --list-tools.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("tool", nargs="?", help="tool name, e.g. getBuild or searchBuildLog")
    parser.add_argument("--list-tools", action="store_true", help="list available tools and exit")
    parser.add_argument("--url", default=os.environ.get("JENKINS_URL", DEFAULT_URL))
    parser.add_argument("--user", default=os.environ.get("JENKINS_USER"))
    parser.add_argument("--token", default=os.environ.get("JENKINS_API_TOKEN"))
    parser.add_argument("--timeout", type=int, default=90, help="HTTP timeout in seconds")
    parser.add_argument(
        "--max-chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
        help=f"truncate output at N characters (default {DEFAULT_MAX_CHARS}, 0 disables)",
    )
    known, rest = parser.parse_known_args(argv)

    if not known.list_tools and not known.tool:
        parser.print_help()
        return 3
    if not known.user or not known.token:
        print(
            "jenkins-mcp: JENKINS_USER and JENKINS_API_TOKEN must be set.\n"
            f"Mint a token at {known.url.rstrip('/')}/me/security/ and export both, or pass\n"
            "--user/--token. See references/mcp-setup.md.",
            file=sys.stderr,
        )
        return 2

    client = JenkinsMcp(known.url, known.user, known.token, known.timeout).connect()

    if known.list_tools:
        for tool in client.list_tools():
            schema = tool.get("inputSchema") or {}
            props = list((schema.get("properties") or {}).keys())
            required = schema.get("required") or []
            desc = " ".join((tool.get("description") or "").split())[:140]
            print(f"{tool['name']}")
            print(f"    {desc}")
            print(f"    args: {', '.join(props) or '(none)'}")
            if required:
                print(f"    required: {', '.join(required)}")
        return 0

    payload, is_error = client.call(known.tool, parse_tool_args(rest))
    emit(payload, known.max_chars)
    if is_error:
        return 1
    if isinstance(payload, dict):
        if payload.get("status") == "FAILED":
            return 1
        # The server answers "no results were found" with status COMPLETED and no result.
        if "result" not in payload and "no results were found" in payload.get("message", ""):
            print(
                "jenkins-mcp: job or build not found. Check the jobFullName — plugin PR builds are "
                "`Plugins/<repo>/PR-<n>`, and the job disappears once the PR branch is deleted.",
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except McpError as exc:
        print(f"jenkins-mcp: {exc}", file=sys.stderr)
        sys.exit(exc.code)
    except KeyboardInterrupt:
        sys.exit(130)

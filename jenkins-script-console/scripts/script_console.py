#!/usr/bin/env python3
"""Run a Groovy script on a Jenkins controller through the script console (/scriptText).

Handles the CSRF crumb (and the session cookie it is bound to), optional API token auth,
and reads the script from a file, stdin, or -e. Prints the console output and exits non-zero
on HTTP errors.
"""
import argparse
import base64
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

URL_ENV = "JENKINS_SCRIPT_CONSOLE_URL"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("script", nargs="?", help="Groovy file to run, or - for stdin")
    parser.add_argument("-e", "--expression", help="Groovy to run, instead of a file")
    parser.add_argument("-u", "--url", default=os.environ.get(URL_ENV),
                        help=f"Jenkins root URL, e.g. http://localhost:8080/jenkins (default: ${URL_ENV})")
    parser.add_argument("--timeout", type=int, default=600, help="seconds to wait for the script (default 600)")
    args = parser.parse_args()

    if not args.url:
        parser.error(f"no Jenkins URL: pass --url or set {URL_ENV}")
    if args.expression is not None:
        script = args.expression
    elif args.script == "-" or args.script is None and not sys.stdin.isatty():
        script = sys.stdin.read()
    elif args.script:
        with open(args.script, encoding="utf-8") as f:
            script = f.read()
    else:
        parser.error("pass a Groovy file, - for stdin, or -e")

    root = args.url.rstrip("/")
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    headers = {}
    user, token = os.environ.get("JENKINS_USER"), os.environ.get("JENKINS_API_TOKEN")
    if user and token:
        headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()

    # The crumb is bound to the session, so it must be fetched with the same cookie jar.
    # It is not needed with an API token, and the issuer may be disabled, so failures are tolerated.
    try:
        req = urllib.request.Request(f"{root}/crumbIssuer/api/json", headers=headers)
        with opener.open(req, timeout=30) as resp:
            crumb = json.load(resp)
            headers[crumb["crumbRequestField"]] = crumb["crumb"]
    except urllib.error.HTTPError as e:
        if e.code not in (401, 403, 404):
            raise
    except urllib.error.URLError as e:
        sys.exit(f"cannot reach {root}: {e.reason}")

    data = urllib.parse.urlencode({"script": script}).encode()
    req = urllib.request.Request(f"{root}/scriptText", data=data, headers=headers)
    try:
        with opener.open(req, timeout=args.timeout) as resp:
            sys.stdout.write(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        sys.stderr.write(f"HTTP {e.code} from {root}/scriptText\n{body[:2000]}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()

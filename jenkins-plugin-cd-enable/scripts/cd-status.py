#!/usr/bin/env python3
"""Report what a Jenkins plugin checkout still needs before JEP-229 CD works.

Read-only: this script never modifies the checkout, and never writes outside $TMPDIR.

Usage:
    cd-status.py [--dir PLUGIN_CHECKOUT] [--rpu-dir RPU_CHECKOUT] [--offline] [--json]

    --dir       plugin checkout to inspect (default: current directory)
    --rpu-dir   jenkins-infra/repository-permissions-updater checkout
                (default: ../repository-permissions-updater relative to --dir,
                 then $HOME/code/jenkins/repository-permissions-updater)
    --offline   never reach the network; skip the permissions lookup if no checkout
    --json      machine-readable output

Exit codes:
    0  the plugin is not fully CD-enabled yet; the checklist says what is missing
    1  already fully CD-enabled (workflow, incrementals, versioning and cd.enabled all present)
    2  not a Jenkins plugin checkout (no pom.xml, or packaging is not hpi)
    3  bad arguments
    4  environment problem (unreadable pom.xml, malformed XML)
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

POM_NS = "http://maven.apache.org/POM/4.0.0"
RPU_RAW = "https://raw.githubusercontent.com/jenkins-infra/repository-permissions-updater/master/permissions/"
EXTENSION_ARTIFACT = "git-changelist-maven-extension"
MAVEN_CONFIG_FLAGS = ["-Pconsume-incrementals", "-Pmight-produce-incrementals", "-Dchangelist.format=%d.v%s"]

EXIT_INCOMPLETE = 0
EXIT_ENABLED = 1
EXIT_NOT_A_PLUGIN = 2
EXIT_BAD_ARGS = 3
EXIT_ENVIRONMENT = 4


def q(tag):
    return "{%s}%s" % (POM_NS, tag)


def text(node, tag):
    child = node.find(q(tag)) if node is not None else None
    return child.text.strip() if child is not None and child.text else None


def read_pom(path):
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise EnvironmentError("cannot parse %s: %s" % (path, exc))
    except OSError as exc:
        raise EnvironmentError("cannot read %s: %s" % (path, exc))

    parent = root.find(q("parent"))
    props_node = root.find(q("properties"))
    props = {}
    if props_node is not None:
        for child in props_node:
            if not isinstance(child.tag, str):
                continue
            name = child.tag.replace("{%s}" % POM_NS, "")
            props[name] = (child.text or "").strip()

    scm = root.find(q("scm"))
    return {
        "artifactId": text(root, "artifactId"),
        "groupId": text(root, "groupId") or (text(parent, "groupId") if parent is not None else None),
        "packaging": text(root, "packaging"),
        "parent_artifactId": text(parent, "artifactId") if parent is not None else None,
        "version_expression": text(root, "version"),
        "properties": props,
        "scm_tag": text(scm, "tag") if scm is not None else None,
    }


def classify_versioning(version_expression, props):
    """Which of the three documented versioning options the pom currently matches."""
    v = (version_expression or "").strip()
    has_revision = "revision" in props
    if v == "${changelist}":
        return "A" if not has_revision else "A-with-stray-revision"
    if v == "${revision}.${changelist}":
        return "B"
    if v == "${revision}-${changelist}":
        return "C"
    if v == "${revision}${changelist}":
        return "incrementals-only"
    return "none"


def git_remote_repo(plugin_dir):
    try:
        out = subprocess.run(
            ["git", "-C", plugin_dir, "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    url = out.stdout.strip()
    match = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?$", url)
    return match.group(1) if match else None


def find_rpu_file(rpu_dir, github_repo, artifact_id):
    """Locate permissions/plugin-*.yml in a local checkout, matching on the GitHub repo first."""
    perms = os.path.join(rpu_dir, "permissions")
    if not os.path.isdir(perms):
        return None
    if github_repo:
        needle = github_repo.lower()
        for name in sorted(os.listdir(perms)):
            if not name.endswith((".yml", ".yaml")):
                continue
            path = os.path.join(perms, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    body = handle.read()
            except OSError:
                continue
            if re.search(r"^github:\s*&?\w*\s*\"?%s\"?\s*$" % re.escape(needle), body, re.I | re.M):
                return path
    if artifact_id:
        guess = os.path.join(perms, "plugin-%s.yml" % artifact_id)
        if os.path.exists(guess):
            return guess
    return None


def fetch_rpu_file(artifact_id):
    if not artifact_id:
        return None
    url = RPU_RAW + "plugin-%s.yml" % artifact_id
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            return url, response.read().decode("utf-8")
    except (urllib.error.URLError, OSError, ValueError):
        return None


def parse_permissions(body):
    """Scan the permissions YAML by line; stdlib only, so no PyYAML."""
    cd_enabled = None
    cd_exclusive = None
    in_cd = False
    developers = []
    in_developers = False
    for line in body.splitlines():
        if re.match(r"^cd:\s*$", line):
            in_cd, in_developers = True, False
            continue
        if re.match(r"^developers:\s*$", line):
            in_developers, in_cd = True, False
            continue
        if re.match(r"^\S", line):
            in_cd = in_developers = False
        if in_cd:
            enabled = re.match(r"^\s+enabled:\s*(\S+)", line)
            if enabled:
                cd_enabled = enabled.group(1).lower() == "true"
            exclusive = re.match(r"^\s+exclusive:\s*(\S+)", line)
            if exclusive:
                cd_exclusive = exclusive.group(1).lower() == "true"
        if in_developers:
            developer = re.match(r"^\s+-\s*\"?([^\"\s]+)\"?", line)
            if developer:
                developers.append(developer.group(1))
    return {"cd_enabled": cd_enabled, "cd_exclusive": cd_exclusive, "developers": developers}


def inspect(plugin_dir, rpu_dir, offline):
    pom_path = os.path.join(plugin_dir, "pom.xml")
    if not os.path.exists(pom_path):
        return None, "no pom.xml in %s" % plugin_dir

    pom = read_pom(pom_path)
    parent = pom["parent_artifactId"] or ""
    if pom["packaging"] != "hpi" and "plugin" not in parent:
        return None, "packaging is %r and parent is %r; this does not look like a Jenkins plugin" % (
            pom["packaging"], parent or "none")

    props = pom["properties"]
    mvn_dir = os.path.join(plugin_dir, ".mvn")
    extensions_path = os.path.join(mvn_dir, "extensions.xml")
    maven_config_path = os.path.join(mvn_dir, "maven.config")

    extensions_body = ""
    if os.path.exists(extensions_path):
        with open(extensions_path, encoding="utf-8") as handle:
            extensions_body = handle.read()
    maven_config_body = ""
    if os.path.exists(maven_config_path):
        with open(maven_config_path, encoding="utf-8") as handle:
            maven_config_body = handle.read()
    config_lines = [line.strip() for line in maven_config_body.splitlines() if line.strip()]

    github_dir = os.path.join(plugin_dir, ".github")
    workflows_dir = os.path.join(github_dir, "workflows")
    workflow_names = sorted(os.listdir(workflows_dir)) if os.path.isdir(workflows_dir) else []
    release_drafter_leftovers = [
        os.path.relpath(os.path.join(base, name), plugin_dir)
        for base in (github_dir, workflows_dir)
        for name in (sorted(os.listdir(base)) if os.path.isdir(base) else [])
        if name.startswith("release-drafter.") and name.endswith((".yml", ".yaml"))
    ]

    renovate = [
        rel for rel in ("renovate.json", "renovate.json5", ".github/renovate.json", ".renovaterc.json")
        if os.path.exists(os.path.join(plugin_dir, rel))
    ]
    dependabot = os.path.join(github_dir, "dependabot.yml")
    dependabot_body = ""
    if os.path.exists(dependabot):
        with open(dependabot, encoding="utf-8") as handle:
            dependabot_body = handle.read()

    github_repo = git_remote_repo(plugin_dir)
    option = classify_versioning(pom["version_expression"], props)

    result = {
        "plugin_dir": os.path.abspath(plugin_dir),
        "artifactId": pom["artifactId"],
        "groupId": pom["groupId"],
        "githubRepo": github_repo,
        "version_expression": pom["version_expression"],
        "revision": props.get("revision"),
        "changelist": props.get("changelist"),
        "versioning_option": option,
        "outputTimestamp": props.get("project.build.outputTimestamp"),
        "scm_tag": pom["scm_tag"],
        "has_extensions_xml": EXTENSION_ARTIFACT in extensions_body,
        "maven_config_lines": config_lines,
        "maven_config_missing": [flag for flag in MAVEN_CONFIG_FLAGS if flag not in config_lines],
        "has_cd_workflow": "cd.yaml" in workflow_names or "cd.yml" in workflow_names,
        "workflows": workflow_names,
        "release_drafter_leftovers": release_drafter_leftovers,
        "renovate": renovate,
        "has_dependabot": bool(dependabot_body),
        "dependabot_has_github_actions": "github-actions" in dependabot_body,
        "jenkinsfile": os.path.exists(os.path.join(plugin_dir, "Jenkinsfile")),
        "permissions_file": None,
        "permissions_source": None,
        "cd_enabled": None,
        "cd_exclusive": None,
        "developers": [],
    }

    body = None
    if rpu_dir:
        local = find_rpu_file(rpu_dir, github_repo, pom["artifactId"])
        if local:
            with open(local, encoding="utf-8") as handle:
                body = handle.read()
            result["permissions_file"] = local
            result["permissions_source"] = "checkout"
    if body is None and not offline:
        fetched = fetch_rpu_file(pom["artifactId"])
        if fetched:
            result["permissions_file"], body = fetched
            result["permissions_source"] = "network"
    if body is not None:
        result.update(parse_permissions(body))

    return result, None


def build_checklist(r):
    """Which SKILL.md steps still apply. Each entry is (step, done, message)."""
    steps = []

    incrementals_ok = r["has_extensions_xml"] and r["scm_tag"] == "${scmTag}"
    steps.append((3, incrementals_ok, "incrementals: .mvn/extensions.xml %s, <scm><tag> is %s" % (
        "present" if r["has_extensions_xml"] else "MISSING",
        r["scm_tag"] or "MISSING")))

    steps.append((4, r["has_cd_workflow"], ".github/workflows/cd.yaml %s" % (
        "present" if r["has_cd_workflow"] else "MISSING")))

    steps.append((5, not r["release_drafter_leftovers"], "release-drafter config: %s" % (
        ", ".join(r["release_drafter_leftovers"]) if r["release_drafter_leftovers"] else "none left")))

    steps.append((6, not r["maven_config_missing"], ".mvn/maven.config missing flags: %s" % (
        ", ".join(r["maven_config_missing"]) if r["maven_config_missing"] else "none")))

    versioning_ok = r["versioning_option"] in ("A", "B", "C") and not r["outputTimestamp"]
    detail = "version %s matches option %s" % (r["version_expression"], r["versioning_option"])
    if r["versioning_option"] == "none":
        detail = "version %s matches no CD option; pick A, B or C" % r["version_expression"]
    elif r["versioning_option"] == "incrementals-only":
        detail = "version ${revision}${changelist} is the pre-CD incrementals shape; move to A, B or C"
    elif r["versioning_option"] == "A-with-stray-revision":
        detail = "version ${changelist} is option A but a <revision> property is still set; remove it"
    if r["outputTimestamp"]:
        detail += "; remove <project.build.outputTimestamp>"
    steps.append((7, versioning_ok, detail))

    if r["renovate"]:
        steps.append((8, True, "Renovate configured (%s) — skip the Dependabot step" % ", ".join(r["renovate"])))
    elif r["has_dependabot"]:
        steps.append((8, r["dependabot_has_github_actions"],
                      ".github/dependabot.yml %s a github-actions ecosystem" % (
                          "has" if r["dependabot_has_github_actions"] else "is MISSING")))
    else:
        steps.append((8, False, "no .github/dependabot.yml and no Renovate config — add the template"))

    if r["cd_enabled"] is True:
        rpu = "cd.enabled: true in %s" % r["permissions_file"]
        if r["cd_exclusive"] is False:
            rpu += " (exclusive: false)"
    elif r["permissions_file"]:
        rpu = "cd: block MISSING in %s" % r["permissions_file"]
    else:
        rpu = "permissions file not found — look it up in jenkins-infra/repository-permissions-updater"
    if r["permissions_file"] and not r["developers"]:
        rpu += "; developers: is EMPTY, which blocks CD"
    steps.append((10, r["cd_enabled"] is True and bool(r["developers"]), rpu))

    return steps


def main():
    parser = argparse.ArgumentParser(
        description="Report what a Jenkins plugin checkout still needs before JEP-229 CD works.")
    parser.add_argument("--dir", default=".", help="plugin checkout to inspect (default: .)")
    parser.add_argument("--rpu-dir", default=None,
                        help="repository-permissions-updater checkout (default: sibling of --dir)")
    parser.add_argument("--offline", action="store_true", help="never reach the network")
    parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    args = parser.parse_args()

    plugin_dir = os.path.abspath(args.dir)
    if not os.path.isdir(plugin_dir):
        print("no such directory: %s" % args.dir, file=sys.stderr)
        return EXIT_BAD_ARGS

    rpu_dir = args.rpu_dir
    if rpu_dir is None:
        for candidate in (
            os.path.join(os.path.dirname(plugin_dir), "repository-permissions-updater"),
            os.path.expanduser("~/code/jenkins/repository-permissions-updater"),
        ):
            if os.path.isdir(os.path.join(candidate, "permissions")):
                rpu_dir = candidate
                break
    elif not os.path.isdir(rpu_dir):
        print("no such directory: %s" % args.rpu_dir, file=sys.stderr)
        return EXIT_BAD_ARGS

    try:
        result, problem = inspect(plugin_dir, rpu_dir, args.offline)
    except EnvironmentError as exc:
        print(exc, file=sys.stderr)
        return EXIT_ENVIRONMENT

    if result is None:
        print(problem, file=sys.stderr)
        return EXIT_NOT_A_PLUGIN

    checklist = build_checklist(result)
    outstanding = [step for step, done, _ in checklist if not done]
    result["outstanding_steps"] = outstanding

    if args.as_json:
        result["checklist"] = [{"step": s, "done": d, "detail": m} for s, d, m in checklist]
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print("plugin     %s:%s" % (result["groupId"], result["artifactId"]))
        print("repo       %s" % (result["githubRepo"] or "unknown"))
        print("version    %s   (revision=%s changelist=%s)" % (
            result["version_expression"], result["revision"], result["changelist"]))
        print("option     %s" % result["versioning_option"])
        print("Jenkinsfile %s" % ("present" if result["jenkinsfile"] else "MISSING — no ci.jenkins.io build, no automatic release"))
        print()
        for step, done, message in checklist:
            print("[%s] step %-2d %s" % ("x" if done else " ", step, message))
        print()
        if outstanding:
            print("outstanding steps: %s" % ", ".join(str(s) for s in outstanding))
        else:
            print("already fully CD-enabled")

    return EXIT_ENABLED if not outstanding else EXIT_INCOMPLETE


if __name__ == "__main__":
    sys.exit(main())

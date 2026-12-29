#!/usr/bin/env python3
"""Plan a Jenkins plugin baseline bump: current state, target versions, JDK matrix.

Read-only: this script never modifies the checkout, and never writes outside $TMPDIR.

It resolves, rather than hardcodes, every moving number:
  * the recommended baselines, scraped from the "Currently recommended versions" section of
    https://www.jenkins.io/doc/developer/plugin-development/choosing-jenkins-baseline/
  * the Java versions each LTS line supports, scraped from
    https://www.jenkins.io/doc/book/platform-information/support-policy-java/
  * the latest io.jenkins.tools.bom:bom-<line>.x release and the latest
    org.jenkins-ci.plugins:plugin parent, from repo.jenkins-ci.org

and reports them against what the checkout has in pom.xml and Jenkinsfile.

Usage:
    baseline-status.py [--dir PLUGIN_CHECKOUT] [--target 2.555] [--json]

    --dir      plugin checkout to inspect (default: current directory)
    --target   force a target baseline line (e.g. 2.541); default is the newest
               recommended baseline on the Jenkins documentation page
    --json     machine-readable output

Exit codes:
    0  a bump is available; the plan says what to change
    1  already on the target baseline with the latest BOM and a valid JDK matrix
    2  not a Jenkins plugin checkout (no pom.xml, or packaging is not hpi)
    3  bad arguments
    4  environment problem (unreadable pom.xml, or jenkins.io / repo.jenkins-ci.org unreachable)
"""

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

BASELINE_DOC = "https://www.jenkins.io/doc/developer/plugin-development/choosing-jenkins-baseline/"
JAVA_DOC = "https://www.jenkins.io/doc/book/platform-information/support-policy-java/"
LATEST_VERSION = "https://repo.jenkins-ci.org/api/search/latestVersion?g={g}&a={a}&repos=releases"
BOM_LINES = "https://repo.jenkins-ci.org/api/storage/releases/io/jenkins/tools/bom"
POM_NS = {"m": "http://maven.apache.org/POM/4.0.0"}
CACHE_MAX_AGE = 6 * 60 * 60

EXIT_BUMP, EXIT_CURRENT, EXIT_NOT_A_PLUGIN, EXIT_ARGS, EXIT_ENV = 0, 1, 2, 3, 4


class Failure(Exception):
    pass


# --------------------------------------------------------------------------- fetching


def fetch(url, cache_key=None):
    """GET url as text, optionally cached under $TMPDIR for CACHE_MAX_AGE."""
    path = None
    if cache_key:
        path = os.path.join(
            os.environ.get("TMPDIR", "/tmp"), "jenkins-baseline-%s.cache" % cache_key
        )
        if os.path.exists(path) and time.time() - os.path.getmtime(path) < CACHE_MAX_AGE:
            with open(path, encoding="utf-8") as handle:
                return handle.read()
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            body = response.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        raise Failure("cannot fetch %s: %s" % (url, exc))
    if path:
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(body)
        except OSError:
            pass
    return body


def strip_tags(markup):
    markup = re.sub(r"(?s)<(script|style).*?</\1>", " ", markup)
    return html.unescape(re.sub(r"<[^>]+>", " ", markup))


# --------------------------------------------------------------------------- jenkins.io


def recommended_baselines():
    """The versions from the doc's 'Currently recommended versions' section.

    Returns (recommended, optional): recommended is the list from "... make good core
    dependencies", oldest first; optional is the "you could also consider" version, or None.
    """
    text = strip_tags(fetch(BASELINE_DOC, "baseline-doc"))
    text = re.sub(r"\s+", " ", text)
    match = re.search(r"Currently recommended versions(.{0,600}?)Changing the", text)
    section = match.group(1) if match else text
    good = re.search(r"((?:\d+\.\d+(?:\.\d+)?[^.]{0,40}?)+)make good core dependencies", section)
    versions = sorted(set(re.findall(r"\b2\.\d+\.\d+\b", good.group(1)))) if good else []
    versions.sort(key=version_key)
    if not versions:
        raise Failure(
            "could not parse recommended versions from %s -- read the page by hand" % BASELINE_DOC
        )
    also = re.search(r"could also consider\s+(2\.\d+\.\d+)", section)
    return versions, (also.group(1) if also else None)


def java_support_matrix():
    """[(lts_version, [java ints]), ...] from the Java support policy table, newest LTS first."""
    markup = fetch(JAVA_DOC, "java-doc")
    rows = re.findall(r"(?s)<tr[^>]*>(.*?)</tr>", markup)
    matrix = []
    for row in rows:
        cells = [re.sub(r"\s+", " ", strip_tags(c)).strip() for c in re.findall(r"(?s)<t[dh][^>]*>(.*?)</t[dh]>", row)]
        if len(cells) < 2:
            continue
        javas = [int(v) for v in re.findall(r"Java (\d+)", cells[0])]
        lts = re.search(r"\b(\d+\.\d+(?:\.\d+)?)\b", cells[1])
        if javas and lts:
            matrix.append((lts.group(1), sorted(javas)))
    if not matrix:
        raise Failure(
            "could not parse the Java support table from %s -- read the page by hand" % JAVA_DOC
        )
    matrix.sort(key=lambda entry: version_key(entry[0]), reverse=True)
    return matrix


def supported_javas(baseline_version, matrix):
    """Java versions supported by the LTS line a jenkins.version belongs to."""
    for lts, javas in matrix:
        if version_key(baseline_version) >= version_key(lts):
            return javas
    return matrix[-1][1]


# --------------------------------------------------------------------------- artifactory


def latest_version(group, artifact):
    body = fetch(LATEST_VERSION.format(g=group, a=artifact))
    body = body.strip()
    if not body or body.startswith("{"):
        return None
    return body


def bom_lines():
    try:
        payload = json.loads(fetch(BOM_LINES, "bom-lines"))
    except ValueError as exc:
        raise Failure("cannot parse the BOM listing: %s" % exc)
    lines = []
    for child in payload.get("children", []):
        match = re.match(r"^/bom-(2\.\d+)\.x$", child.get("uri", ""))
        if match:
            lines.append(match.group(1))
    lines.sort(key=version_key)
    return lines


# --------------------------------------------------------------------------- the checkout


def version_key(value):
    return tuple(int(part) for part in re.findall(r"\d+", value))


def read_pom(path):
    try:
        return ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise Failure("cannot parse %s: %s" % (path, exc))
    except OSError as exc:
        raise Failure("cannot read %s: %s" % (path, exc))


def pom_text(root, xpath):
    node = root.find(xpath, POM_NS)
    return node.text.strip() if node is not None and node.text else None


def resolve(value, properties):
    """Expand ${...} property references, one level deep is enough for these poms."""
    if not value:
        return value
    for _ in range(5):
        expanded = re.sub(r"\$\{([^}]+)\}", lambda m: properties.get(m.group(1), m.group(0)), value)
        if expanded == value:
            return expanded
        value = expanded
    return value


def collect_properties(root):
    properties = {}
    props = root.find("m:properties", POM_NS)
    if props is not None:
        for child in props:
            properties[child.tag.split("}")[-1]] = (child.text or "").strip()
    return properties


def find_bom(root):
    for dep in root.findall(".//m:dependency", POM_NS):
        if pom_text(dep, "m:groupId") == "io.jenkins.tools.bom":
            return pom_text(dep, "m:artifactId"), pom_text(dep, "m:version")
    return None, None


def inspect_pom(directory):
    path = os.path.join(directory, "pom.xml")
    if not os.path.exists(path):
        raise Failure("%s has no pom.xml -- not a Jenkins plugin checkout" % directory)
    root = read_pom(path)
    packaging = pom_text(root, "m:packaging")
    properties = collect_properties(root)
    bom_artifact, bom_version = find_bom(root)
    modules = [m.text.strip() for m in root.findall("m:modules/m:module", POM_NS) if m.text]
    hpi_module = None

    # A multi-module plugin repo has an aggregator with packaging 'pom' and the hpi in a module.
    # jenkins.version usually lives in the aggregator, the BOM import usually in the module.
    if packaging == "pom" and modules:
        for module in modules:
            module_pom = os.path.join(directory, module, "pom.xml")
            if not os.path.exists(module_pom):
                continue
            module_root = read_pom(module_pom)
            if pom_text(module_root, "m:packaging") != "hpi":
                continue
            hpi_module = module
            packaging = "hpi"
            for key, value in collect_properties(module_root).items():
                properties.setdefault(key, value)
            if not bom_artifact:
                bom_artifact, bom_version = find_bom(module_root)
            break

    parent = root.find("m:parent", POM_NS)
    return {
        "path": path,
        "packaging": packaging,
        "artifactId": pom_text(root, "m:artifactId"),
        "parent_artifact": pom_text(parent, "m:artifactId") if parent is not None else None,
        "parent_version": pom_text(parent, "m:version") if parent is not None else None,
        "properties": properties,
        "baseline_property": properties.get("jenkins.baseline"),
        "jenkins_version_raw": properties.get("jenkins.version"),
        "jenkins_version": resolve(properties.get("jenkins.version"), properties),
        "bom_artifact_raw": bom_artifact,
        "bom_artifact": resolve(bom_artifact, properties),
        "bom_version": bom_version,
        "modules": modules,
        "hpi_module": hpi_module,
    }


# jdk is written both bare (jdk: 21) and quoted (jdk: '21') in the wild -- match either, or a
# quoted value silently reads as "no matrix" and a mandatory JDK bump gets skipped.
JDK_LINE = re.compile(r"platform\s*:\s*['\"](\w+)['\"]\s*,\s*jdk\s*:\s*['\"]?(\d+)['\"]?")
JDK_LINE_REVERSED = re.compile(r"jdk\s*:\s*['\"]?(\d+)['\"]?\s*,\s*platform\s*:\s*['\"](\w+)['\"]")


def inspect_jenkinsfile(directory):
    path = os.path.join(directory, "Jenkinsfile")
    if not os.path.exists(path):
        return {"path": None, "configurations": []}
    with open(path, encoding="utf-8") as handle:
        body = handle.read()
    configs = [(p, int(j)) for p, j in JDK_LINE.findall(body)]
    configs += [(p, int(j)) for j, p in JDK_LINE_REVERSED.findall(body)]
    return {"path": path, "configurations": configs, "body": body}


def plan_matrix(configurations, javas):
    """Keep the platform list; raise any JDK the new baseline no longer supports.

    Convention across jenkinsci: newest supported JDK on linux, one step down on windows.
    Never add a windows row that was not there, never drop a row.
    """
    if not configurations:
        return []
    newest = javas[-1]
    second = javas[-2] if len(javas) > 1 else newest
    linux = sorted({jdk for platform, jdk in configurations if platform == "linux"})
    planned = []
    for platform, jdk in configurations:
        if platform == "linux" and len(linux) > 1:
            # two linux rows exist to cover two JDKs: keep both, shifted onto supported ones
            target = newest if jdk == max(linux) else max(second, min(javas))
        elif platform == "linux":
            target = newest
        else:
            target = second
        planned.append((platform, max(target, min(javas)) if jdk < min(javas) else target))
    return planned


# --------------------------------------------------------------------------- report


def build_plan(directory, forced_target):
    pom = inspect_pom(directory)
    if pom["packaging"] != "hpi":
        raise Failure(
            "%s has packaging '%s' and no hpi module -- not a Jenkins plugin"
            % (pom["path"], pom["packaging"])
        )
    recommended, optional = recommended_baselines()
    matrix = java_support_matrix()
    lines = bom_lines()

    if forced_target:
        target_line = forced_target.rsplit(".x", 1)[0]
        candidates = [v for v in recommended + ([optional] if optional else []) if v.startswith(target_line + ".")]
        target_version = candidates[0] if candidates else None
    else:
        target_version = recommended[-1]
        target_line = target_version.rsplit(".", 1)[0]

    if not target_version:
        raise Failure(
            "%s is not one of the recommended baselines (%s) -- pass the full version or pick another"
            % (forced_target, ", ".join(recommended))
        )
    if target_line not in lines:
        raise Failure(
            "no io.jenkins.tools.bom:bom-%s.x exists yet; available lines: %s"
            % (target_line, ", ".join(lines[-6:]))
        )

    target_bom = latest_version("io.jenkins.tools.bom", "bom-%s.x" % target_line)
    latest_parent = latest_version("org.jenkins-ci.plugins", "plugin")
    javas = supported_javas(target_version, matrix)
    jenkinsfile = inspect_jenkinsfile(directory)
    planned = plan_matrix(jenkinsfile["configurations"], javas)

    current_version = pom["jenkins_version"]
    current_line = ".".join(current_version.split(".")[:2]) if current_version else None
    up_to_date = (
        current_version == target_version
        and (pom["bom_version"] == target_bom or not pom["bom_version"])
        and planned == jenkinsfile["configurations"]
    )
    return {
        "directory": os.path.abspath(directory),
        "plugin": pom["artifactId"],
        "recommended": recommended,
        "optional_newer": optional,
        "java_support": [{"lts": lts, "java": javas_} for lts, javas_ in matrix[:5]],
        "current": {
            "jenkins_version": current_version,
            "jenkins_version_raw": pom["jenkins_version_raw"],
            "baseline_property": pom["baseline_property"],
            "line": current_line,
            "bom_artifact": pom["bom_artifact"],
            "bom_artifact_raw": pom["bom_artifact_raw"],
            "bom_version": pom["bom_version"],
            "parent": pom["parent_version"],
            "configurations": jenkinsfile["configurations"],
            "modules": pom["modules"],
            "hpi_module": pom["hpi_module"],
        },
        "target": {
            "baseline": target_line,
            "jenkins_version": target_version,
            "bom_artifact": "bom-%s.x" % target_line,
            "bom_version": target_bom,
            "latest_parent": latest_parent,
            "supported_java": javas,
            "configurations": planned,
        },
        "up_to_date": up_to_date,
    }


def render(plan):
    current, target = plan["current"], plan["target"]
    out = []
    out.append("plugin              %s  (%s)" % (plan["plugin"], plan["directory"]))
    out.append("")
    out.append("recommended by jenkins.io: %s%s" % (
        ", ".join(plan["recommended"]),
        "   (newer, only with a reason: %s)" % plan["optional_newer"] if plan["optional_newer"] else "",
    ))
    out.append("")
    out.append("                    current                        ->  target")
    out.append("jenkins.version     %-30s ->  %s" % (
        "%s%s" % (current["jenkins_version"] or "?",
                  " (%s)" % current["jenkins_version_raw"] if current["jenkins_version_raw"] != current["jenkins_version"] else ""),
        target["jenkins_version"]))
    out.append("jenkins.baseline    %-30s ->  %s" % (
        current["baseline_property"] or "(property not set)", target["baseline"]))
    if current["bom_artifact"] or target["bom_version"]:
        out.append("bom                 %-30s ->  %s:%s" % (
            "%s:%s" % (current["bom_artifact"] or "-", current["bom_version"] or "-"),
            target["bom_artifact"], target["bom_version"]))
    out.append("parent pom          %-30s ->  %s%s" % (
        current["parent"] or "-", target["latest_parent"] or "?",
        "  (already latest)" if current["parent"] == target["latest_parent"] else ""))
    out.append("")
    out.append("Java supported by %s: %s" % (
        target["jenkins_version"], ", ".join(str(j) for j in target["supported_java"])))
    if current["configurations"]:
        out.append("Jenkinsfile matrix:")
        for (platform, jdk), (_, planned_jdk) in zip(current["configurations"], target["configurations"]):
            flag = ""
            if jdk < min(target["supported_java"]):
                flag = "   <-- jdk %d is NOT supported by the new baseline, must change" % jdk
            elif jdk != planned_jdk:
                flag = "   <-- convention bump"
            out.append("  [platform: '%s', jdk: %d]  ->  jdk %d%s" % (platform, jdk, planned_jdk, flag))
    else:
        out.append("Jenkinsfile matrix: none found -- check the Jenkinsfile by hand")
    if current["modules"]:
        out.append("")
        out.append("multi-module: %s%s -- the property and the BOM import can live in different poms"
                   % (", ".join(current["modules"]),
                      "  (hpi is '%s')" % current["hpi_module"] if current["hpi_module"] else ""))
    out.append("")
    out.append("ALREADY UP TO DATE" if plan["up_to_date"] else "BUMP AVAILABLE")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", default=".", help="plugin checkout (default: current directory)")
    parser.add_argument("--target", help="force a baseline line, e.g. 2.541")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()

    if not os.path.isdir(args.dir):
        print("no such directory: %s" % args.dir, file=sys.stderr)
        return EXIT_ARGS
    try:
        plan = build_plan(args.dir, args.target)
    except Failure as exc:
        message = str(exc)
        print(message, file=sys.stderr)
        return EXIT_NOT_A_PLUGIN if "not a Jenkins plugin" in message else EXIT_ENV

    print(json.dumps(plan, indent=2) if args.json else render(plan))
    return EXIT_CURRENT if plan["up_to_date"] else EXIT_BUMP


if __name__ == "__main__":
    sys.exit(main())

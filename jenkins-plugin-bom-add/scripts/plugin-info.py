#!/usr/bin/env python3
"""Resolve everything needed to add a Jenkins plugin to the BOM.

Read-only: this script never modifies the checkout. It only reads bom-weekly/pom.xml and
sample-plugin/pom.xml, and fetches from plugins.jenkins.io / updates.jenkins.io.

Answers, for one plugin short name:
  * the exact groupId:artifactId:version -- never guess the groupId
  * the eligibility numbers from CONTRIBUTING.md (installs, maintainers, security warnings)
  * where the new <dependency> sorts in each pom
  * which of the plugin's own dependencies are not managed in bom-weekly yet
  * whether any BOM line needs a pinned-down version

Exit codes:
  0  ok
  1  the plugin is already managed in bom-weekly/pom.xml
  2  no such plugin in the update centre
  3  bad arguments
  4  environment problem (not a bom checkout, or the update centre is unreachable)
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

PLUGIN_API = "https://plugins.jenkins.io/api/plugin/{}"
PLUGIN_VERSIONS = "https://updates.jenkins.io/plugin-versions.json"
CACHE_MAX_AGE = 24 * 60 * 60
POM_NS = {"m": "http://maven.apache.org/POM/4.0.0"}

EXIT_OK, EXIT_MANAGED, EXIT_NO_PLUGIN, EXIT_ARGS, EXIT_ENV = 0, 1, 2, 3, 4


class Failure(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------- fetching


def fetch_json(url, timeout=60):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise Failure(EXIT_ENV, f"{url} returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise Failure(EXIT_ENV, f"cannot read {url}: {exc}") from exc


def plugin_versions(refresh=False):
    """The 23 MB update-centre index, cached for a day. Only fetched when a pin might be needed."""
    cache = os.path.join(
        os.environ.get("TMPDIR", "/tmp"), "bom-add-plugin-versions.json"
    )
    fresh = os.path.exists(cache) and time.time() - os.path.getmtime(cache) < CACHE_MAX_AGE
    if fresh and not refresh:
        with open(cache, encoding="utf-8") as handle:
            return json.load(handle)
    data = fetch_json(PLUGIN_VERSIONS, timeout=180)
    if data is None:
        raise Failure(EXIT_ENV, f"{PLUGIN_VERSIONS} is unavailable")
    tmp = cache + ".part"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    os.replace(tmp, cache)
    return data


# --------------------------------------------------------------------------- pom reading


def parse_pom(path):
    try:
        return ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise Failure(EXIT_ENV, f"cannot read {path}: {exc}") from exc


def managed_entries(bom_dir):
    """Every groupId:artifactId managed in bom-weekly, in document order."""
    root = parse_pom(os.path.join(bom_dir, "bom-weekly", "pom.xml"))
    deps = root.find("m:dependencyManagement/m:dependencies", POM_NS)
    if deps is None:
        raise Failure(EXIT_ENV, "bom-weekly/pom.xml has no <dependencyManagement>")
    seen, order = set(), []
    for dep in deps.findall("m:dependency", POM_NS):
        ga = "{}:{}".format(
            dep.findtext("m:groupId", "", POM_NS), dep.findtext("m:artifactId", "", POM_NS)
        )
        if ga not in seen:
            seen.add(ga)
            order.append(ga)
    return order


def sample_entries(bom_dir):
    """The test-scoped block of sample-plugin/pom.xml.

    That pom sorts by scope first (sortDependencies = scope,groupId,artifactId), so its handful of
    compile-scoped entries sit above the list a new plugin joins. Ignore them or the neighbours
    come out wrong.
    """
    root = parse_pom(os.path.join(bom_dir, "sample-plugin", "pom.xml"))
    deps = root.find("m:dependencies", POM_NS)
    if deps is None:
        raise Failure(EXIT_ENV, "sample-plugin/pom.xml has no <dependencies>")
    order = []
    for dep in deps.findall("m:dependency", POM_NS):
        if dep.findtext("m:scope", "", POM_NS) != "test":
            continue
        ga = "{}:{}".format(
            dep.findtext("m:groupId", "", POM_NS), dep.findtext("m:artifactId", "", POM_NS)
        )
        if ga not in order:
            order.append(ga)
    return order


def lines(bom_dir):
    """The BOM lines and their baselines: weekly plus each sample-plugin profile."""
    root = parse_pom(os.path.join(bom_dir, "sample-plugin", "pom.xml"))
    result = [("weekly", root.findtext("m:properties/m:jenkins.version", "", POM_NS))]
    for profile in root.findall("m:profiles/m:profile", POM_NS):
        name = profile.findtext("m:id", "", POM_NS)
        version = profile.findtext("m:properties/m:jenkins.version", "", POM_NS)
        if re.fullmatch(r"2\.\d+\.x", name) and version:
            result.append((name, version))
    return result


def neighbours(order, ga):
    """The entries a new ga sorts between, using the BOM's own case-insensitive groupId/artifactId
    order (Spotless sortPom and check.groovy agree on this)."""
    key = sort_key(ga)
    before = after = None
    for existing in order:
        if sort_key(existing) < key:
            before = existing
        elif after is None:
            after = existing
    return before, after


def sort_key(ga):
    group, _, artifact = ga.partition(":")
    return group.lower(), artifact.lower()


# --------------------------------------------------------------------------- versions


def version_tuple(core):
    """2.541.3 -> (2, 541, 3). Non-numeric segments sort as 0."""
    parts = []
    for chunk in str(core).split("."):
        digits = re.match(r"\d+", chunk)
        parts.append(int(digits.group()) if digits else 0)
    return tuple(parts)


def newest_compatible(versions, baseline):
    """The last version in document order whose requiredCore fits the baseline.

    plugin-versions.json lists a plugin's versions in release order, oldest first, so document
    order is the version order -- there is no reliable comparator for Jenkins version strings
    like 384.vda_86ec66c537.
    """
    limit = version_tuple(baseline)
    best = None
    for version, meta in versions.items():
        required = meta.get("requiredCore")
        if required and version_tuple(required) <= limit:
            best = version
    return best


# --------------------------------------------------------------------------- the report


def collect(name, bom_dir, refresh):
    data = fetch_json(PLUGIN_API.format(name))
    if data is None:
        raise Failure(EXIT_NO_PLUGIN, f"no plugin named {name!r} in the update centre")

    gav = data.get("gav") or ""
    if gav.count(":") != 2:
        raise Failure(EXIT_ENV, f"{name} has no usable gav in the update centre: {gav!r}")
    group, artifact, version = gav.split(":")
    ga = f"{group}:{artifact}"

    managed = managed_entries(bom_dir)
    sample = sample_entries(bom_dir)

    warnings = data.get("securityWarnings") or []
    report = {
        "name": name,
        "groupId": group,
        "artifactId": artifact,
        "version": version,
        "requiredCore": data.get("requiredCore"),
        "installs": (data.get("stats") or {}).get("currentInstalls"),
        "maintainers": [m.get("name") or m.get("id") for m in data.get("maintainers") or []],
        "buildDate": data.get("buildDate"),
        "scm": (data.get("scm") or {}).get("link"),
        "securityWarnings": {
            "total": len(warnings),
            "active": [w["id"] for w in warnings if w.get("active")],
        },
        "alreadyManaged": ga in managed,
        "bomWeeklyNeighbours": neighbours(managed, ga),
        "samplePluginNeighbours": neighbours(sample, ga),
    }

    # Only non-optional dependencies become transitive, so only those can trip check.groovy.
    managed_set = set(managed)
    unmanaged = []
    for dep in data.get("dependencies") or []:
        if dep.get("optional"):
            continue
        dep_data = fetch_json(PLUGIN_API.format(dep["name"]))
        dep_gav = (dep_data or {}).get("gav") or ""
        dep_ga = ":".join(dep_gav.split(":")[:2]) if dep_gav.count(":") == 2 else None
        if dep_ga and dep_ga not in managed_set:
            unmanaged.append({"name": dep["name"], "ga": dep_ga})
        elif not dep_ga:
            unmanaged.append({"name": dep["name"], "ga": None})
    report["unmanagedDependencies"] = unmanaged

    report["lines"] = pin_report(name, data.get("requiredCore"), bom_dir, refresh)
    return report


def pin_report(name, required_core, bom_dir, refresh):
    """Per line: does the latest release fit, and if not, what should be pinned there?"""
    result = []
    needs_index = False
    for line, baseline in lines(bom_dir):
        fits = not (required_core and baseline) or version_tuple(required_core) <= version_tuple(
            baseline
        )
        result.append({"line": line, "baseline": baseline, "fits": fits, "pin": None})
        needs_index = needs_index or not fits
    if not needs_index:
        return result

    versions = (plugin_versions(refresh).get("plugins") or {}).get(name) or {}
    for entry in result:
        if not entry["fits"]:
            entry["pin"] = newest_compatible(versions, entry["baseline"])
    return result


def render(report):
    out = []
    ga = f"{report['groupId']}:{report['artifactId']}"
    out.append(f"GAV       {ga}:{report['version']}")
    out.append(
        f"Installs  {report['installs']}   requiredCore {report['requiredCore']}"
        f"   released {report['buildDate']}"
    )
    out.append("Maint     " + (", ".join(report["maintainers"]) or "(none listed)"))
    warn = report["securityWarnings"]
    out.append(
        f"Security  {warn['total']} warnings, {len(warn['active'])} active"
        + (" -- " + ", ".join(warn["active"]) if warn["active"] else "")
    )
    out.append("")

    if report["alreadyManaged"]:
        out.append(f"{ga} is ALREADY managed in bom-weekly/pom.xml -- nothing to add.")
        return "\n".join(out)

    for label, key in (
        ("bom-weekly/pom.xml", "bomWeeklyNeighbours"),
        ("sample-plugin/pom.xml", "samplePluginNeighbours"),
    ):
        before, after = report[key]
        out.append(f"Sort position ({label}):")
        out.append(f"  after  {before or '(start of list)'}")
        out.append(f"  before {after or '(end of list)'}")
    out.append("")

    out.append("Dependencies not yet managed in bom-weekly:")
    if report["unmanagedDependencies"]:
        for dep in report["unmanagedDependencies"]:
            out.append(f"  {dep['name']}" + (f"  ({dep['ga']})" if dep["ga"] else "  (no gav)"))
    else:
        out.append("  (none)")
    out.append("")

    verdicts = []
    for entry in report["lines"]:
        if entry["fits"]:
            verdicts.append(f"{entry['line']} no")
        else:
            verdicts.append(f"{entry['line']} PIN {entry['pin'] or '???'}")
    out.append("Per-line pin needed?  " + " / ".join(verdicts))
    return "\n".join(out)


class ArgParser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(EXIT_ARGS, f"{self.prog}: error: {message}\n")


def main(argv):
    parser = ArgParser(
        description="Resolve a plugin for addition to the Jenkins BOM. Read-only.",
        epilog="Exit: 0 ok, 1 already managed, 2 no such plugin, 3 bad arguments, 4 environment.",
    )
    parser.add_argument("plugin", help="plugin short name, e.g. hashicorp-vault-plugin")
    parser.add_argument(
        "--bom-dir", default=".", help="path to the bom checkout (default: current directory)"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--refresh", action="store_true", help="re-download the cached update-centre index"
    )
    args = parser.parse_args(argv)

    for required in ("bom-weekly/pom.xml", "sample-plugin/pom.xml"):
        if not os.path.exists(os.path.join(args.bom_dir, required)):
            print(
                f"{args.bom_dir!r} is not a bom checkout (no {required}); pass --bom-dir",
                file=sys.stderr,
            )
            return EXIT_ENV

    report = collect(args.plugin, args.bom_dir, args.refresh)
    print(json.dumps(report, indent=2) if args.json else render(report))
    return EXIT_MANAGED if report["alreadyManaged"] else EXIT_OK


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Failure as failure:
        print(f"error: {failure}", file=sys.stderr)
        sys.exit(failure.code)
    except KeyboardInterrupt:
        sys.exit(EXIT_ENV)

#!/usr/bin/env python3
"""Summarize usage-in-plugins reports.

    summarize.py REPORT_DIR [--top N] [--plugins-only] [--api-only]
                            [--plugin ID] [--csv FILE]

REPORT_DIR is a directory holding usage-by-plugin.json and usage-by-api.json,
i.e. what `uip.sh fetch` wrote. Plugins with no hits are dropped: the scanner
lists every plugin it scanned, most of them with empty results.
"""
import argparse
import csv
import json
import os
import sys


def load(report_dir, name):
    path = os.path.join(report_dir, name)
    if not os.path.exists(path):
        sys.exit("missing %s -- is %s a fetched report directory?" % (name, report_dir))
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def hits(entry):
    """Every matched class, method and field for one plugin."""
    return entry.get("classes", []) + entry.get("methods", []) + entry.get("fields", [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("report_dir")
    ap.add_argument("--top", type=int, default=25, help="APIs to list (default 25, 0 for all)")
    ap.add_argument("--plugins-only", action="store_true", help="print matching plugin IDs, one per line")
    ap.add_argument("--api-only", action="store_true", help="print matching API names, one per line")
    ap.add_argument("--plugin", help="show every API one plugin uses")
    ap.add_argument("--csv", help="write plugin,version,api rows to this file")
    args = ap.parse_args()

    by_plugin = load(args.report_dir, "usage-by-plugin.json")
    by_api = load(args.report_dir, "usage-by-api.json")

    used = {pid: e for pid, e in by_plugin.items() if hits(e)}
    apis = {}
    for kind in ("classes", "methods", "fields"):
        for api, plugins in (by_api.get(kind) or {}).items():
            apis.setdefault(api, set()).update(plugins)

    if args.plugins_only:
        for pid in sorted(used):
            print(pid)
        return
    if args.api_only:
        for api in sorted(apis):
            print(api)
        return
    if args.plugin:
        entry = by_plugin.get(args.plugin)
        if entry is None:
            sys.exit("plugin %s was not scanned" % args.plugin)
        print(entry["plugin"])
        for api in sorted(hits(entry)):
            print("  " + api)
        return

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["plugin", "version", "api"])
            for pid in sorted(used):
                version = used[pid]["plugin"].split(":", 1)[-1]
                for api in sorted(hits(used[pid])):
                    w.writerow([pid, version, api])
        print("wrote %s" % args.csv)

    scanned = len(by_plugin)
    print("%d of %d scanned plugins match, across %d distinct APIs\n" % (len(used), scanned, len(apis)))

    ranked = sorted(apis.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    shown = ranked if args.top == 0 else ranked[: args.top]
    print("Most-used APIs")
    for api, plugins in shown:
        print("  %5d  %s" % (len(plugins), api))
    if len(ranked) > len(shown):
        print("  ... %d more (--top 0 for all)" % (len(ranked) - len(shown)))

    heaviest = sorted(used.items(), key=lambda kv: (-len(hits(kv[1])), kv[0]))[:15]
    print("\nPlugins with the most distinct APIs")
    for pid, entry in heaviest:
        print("  %5d  %s" % (len(hits(entry)), entry["plugin"]))


if __name__ == "__main__":
    main()

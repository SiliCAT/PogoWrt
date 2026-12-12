#!/usr/bin/env python3
"""Observe actual ordinary PogoWrt and DHCP lab RootFS trees, without admission policy."""

import argparse
from pathlib import Path
import runpy

from reporting import Report, digest


# Reuse the existing read-only packed-tree inventory, not its Layout-specific policy.
inventory = runpy.run_path(str(Path(__file__).with_name("report-layout-rootfs.py")))["inventory"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plain", type=Path, required=True)
    parser.add_argument("--lab", type=Path, required=True)
    args = parser.parse_args()
    report = Report()
    a, al, ae = inventory(args.plain)
    b, bl, be = inventory(args.lab)
    report.add("Path inventory counts", "Record both extracted trees",
               {"plain": len(a), "lab": len(b)})
    for label, errors in (("plain", ae), ("lab", be)):
        report.add(f"Unavailable paths: {label}", {}, errors,
                   "Some paths could not be inspected" if errors else None)
    report.add("Added paths", [], sorted(b.keys() - a.keys()))
    report.add("Removed paths", [], sorted(a.keys() - b.keys()))
    changed, times, children = {}, {}, {}
    for name in sorted(a.keys() & b.keys()):
        left, right = a[name].copy(), b[name].copy()
        for field, collection in (("mtime_ns", times), ("children", children)):
            x, y = left.pop(field, None), right.pop(field, None)
            if x != y:
                collection[name] = {"plain": x, "lab": y}
        if left != right:
            changed[name] = {"plain": left, "lab": right}
    report.add("Existing path content/metadata differences",
               "Expected recipe change: /etc/config/network; record all generated differences", changed)
    report.add("Existing path mtime differences", "Record timestamps separately", times)
    report.add("Existing directory child-list differences", {}, children)
    report.add("Hardlink groups", al, bl)
    project = Path(__file__).resolve().parents[1]
    for label, root, recipe, tree in (
        ("plain", args.plain, "pogowrt", a),
        ("lab", args.lab, "pogowrt-lab", b),
    ):
        for name in ("etc/config/network", "etc/config/dhcp", "etc/config/firewall"):
            expected = report.observe(f"{label} recipe contents: /{name}", "Selected recipe",
                                      lambda: (project / "images" / recipe / "files" / name).read_text())
            report.observe(f"{label} packed contents: /{name}", expected,
                           lambda: (root / name).read_text())
        for service in ("dnsmasq", "odhcpd"):
            report.add(f"{label} {service} startup links", [],
                       sorted(p for p in tree if p.startswith("/etc/rc.d/S")
                              and p.rsplit("/", 1)[-1][3:] == service))
        for name in ("/.exitrd", "/boot"):
            report.add(f"{label} Layout anchor: {name}", "No Layout increment", tree.get(name))
    report.emit()


if __name__ == "__main__":
    main()

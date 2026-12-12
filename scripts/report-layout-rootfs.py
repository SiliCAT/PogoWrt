#!/usr/bin/env python3
"""Observe packed RootFS tree differences; no firmware admission decision."""
import argparse
import os
from pathlib import Path
import stat

from reporting import Report, digest


def inventory(root):
    entries, groups, unavailable = {}, {}, {}
    def walk(path, name):
        try:
            st = path.lstat()
            mode = st.st_mode
            row = {
                "type": stat.filemode(mode)[0], "mode": f"{stat.S_IMODE(mode):04o}",
                "uid": st.st_uid, "gid": st.st_gid, "mtime_ns": st.st_mtime_ns,
                "xattrs": {x: os.getxattr(path, x, follow_symlinks=False).hex()
                           for x in sorted(os.listxattr(path, follow_symlinks=False))},
            }
            if stat.S_ISREG(mode):
                row.update(bytes=st.st_size, sha256=digest(path))
            elif stat.S_ISLNK(mode):
                row["target"] = os.readlink(path)
            elif stat.S_ISCHR(mode) or stat.S_ISBLK(mode):
                row["device"] = [os.major(st.st_rdev), os.minor(st.st_rdev)]
            entries[name] = row
            if stat.S_ISDIR(mode):
                children = sorted(path.iterdir())
                row["children"] = [p.name for p in children]
                for child in children:
                    walk(child, name.rstrip("/") + "/" + child.name)
            elif st.st_nlink > 1:
                groups.setdefault((st.st_dev, st.st_ino), []).append(name)
        except (OSError, ValueError) as exc:
            unavailable[name] = f"{type(exc).__name__}: {exc}"
    walk(root, "/")
    return entries, sorted(sorted(v) for v in groups.values() if len(v) > 1), unavailable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plain", type=Path, required=True)
    parser.add_argument("--exitrd", type=Path, required=True)
    args = parser.parse_args()
    report = Report()
    a, al, ae = inventory(args.plain)
    b, bl, be = inventory(args.exitrd)
    report.add("Path inventory counts", "Record both extracted trees",
               {"plain": len(a), "exitrd": len(b)})
    for label, errors in (("plain", ae), ("exitrd", be)):
        report.add(f"Unavailable paths: {label}", "Record inaccessible paths and reasons",
                   errors, "Some paths could not be inspected" if errors else None)
    report.add("Added paths", ["/.exitrd"], sorted(b.keys()-a.keys()))
    report.add("Removed paths", [], sorted(a.keys()-b.keys()))
    for label, tree in (("plain", a), ("exitrd", b)):
        for name in ("/.exitrd", "/boot", "/dev/console"):
            requirement = ({"type": "d", "mode": "0755", "uid": 0, "gid": 0, "children": []}
                           if name == "/.exitrd" and label == "exitrd" else
                           {"type": "c", "device": [5, 1]} if name == "/dev/console"
                           else "No Layout-injected directory")
            report.add(f"{label}: {name}", requirement, tree.get(name),
                       "Path not observed; see inventory" if name not in tree else None)
    changed, times, children = {}, {}, {}
    for name in sorted(a.keys() & b.keys()):
        left, right = a[name].copy(), b[name].copy()
        for field, collection in (("mtime_ns", times), ("children", children)):
            x, y = left.pop(field, None), right.pop(field, None)
            if x != y:
                collection[name] = {"plain": x, "exitrd": y}
        if left != right:
            changed[name] = {"plain": left, "exitrd": right}
    report.add("Existing path content/metadata differences", {}, changed)
    report.add("Existing path mtime differences", "Record build timestamps separately", times)
    report.add("Existing directory child-list differences", "Expected root gains only /.exitrd", children)
    report.add("Hardlink groups", al, bl)
    report.emit()


if __name__ == "__main__":
    main()

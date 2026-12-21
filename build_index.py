#!/usr/bin/env python3
"""Rebuild index.json from the plugins in plugins/.

    python build_index.py           write index.json
    python build_index.py --check   only say whether index.json is up to date (exit 1 if not)

Each plugin's MANIFEST is read without running the file (the same way Tripwire reads it), and its
SHA-256 fingerprint is worked out from the exact bytes. Run this after every change to a plugin,
and commit the plugin and index.json together: if they don't match, Tripwire refuses the install.
Standard library only.
"""

import ast
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CATALOG_NAME = "Cranberrycircuit's Tripwire plugins"
KEEP = ("id", "name", "devil", "version", "author", "description", "tripwire", "sites", "color", "changes", "homepage")
REQUIRED = ("id", "name", "devil", "version", "author", "description", "tripwire", "sites")


def manifest(path: Path) -> dict:
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "MANIFEST" for t in node.targets):
            m = ast.literal_eval(node.value)
            missing = [k for k in REQUIRED if k not in m]
            if missing:
                raise SystemExit(f"{path.name}: MANIFEST is missing {', '.join(missing)}")
            if m["id"] != path.stem:
                raise SystemExit(f"{path.name}: the file must be named after its id ({m['id']}.py)")
            return m
    raise SystemExit(f"{path.name}: no MANIFEST = {{...}} found")


def build() -> dict:
    plugins = []
    for f in sorted((HERE / "plugins").glob("*.py")):
        if f.name.startswith("_"):
            continue
        data = f.read_bytes()
        m = manifest(f)
        plugins.append({**{k: m[k] for k in KEEP if k in m}, "file": f"plugins/{f.name}",
                        "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
    return {"catalog": CATALOG_NAME, "format": 1, "plugins": plugins}


def main() -> None:
    new = build()
    path = HERE / "index.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if "--check" in sys.argv:
        same = old.get("plugins") == new["plugins"]
        print("index.json is up to date" if same else "index.json is OUT OF DATE: run python build_index.py")
        raise SystemExit(0 if same else 1)
    path.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
    for p in new["plugins"]:
        print(f"  {p['devil']:<14} {p['id']:<18} v{p['version']:<6} {p['sha256'][:12]}…  {', '.join(p['sites'])}")
    print(f"wrote index.json ({len(new['plugins'])} plugins)")


if __name__ == "__main__":
    main()

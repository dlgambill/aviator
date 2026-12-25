"""Build an installable copy of the Aviator plugin.

    python tools/build.py            -> dist/aviator.py, dist/aviator-<version>.zip and
                                        dist/aviator-companion.pyz (for slicers without plugins)

OrcaSlicer installs a Python plugin from a single .py file (main menu > Plugins > Install local
plugin). Aviator is one file with no dependencies, so the package is that file, checked:

- the PEP 723 header Orca reads (name, description, author, version) is at the top and complete,
- its version matches PLUGIN_VERSION in the code,
- it declares no dependencies and imports only the standard library and orca,
- it compiles.

The file keeps the name aviator.py: Orca derives the plugin's key, and with it the saved
settings and permissions, from the file name, so a release must never be renamed (a wheel would
be named after its version and change that key on every update). The zip only bundles the same
file with the README for a download page.
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "aviator.py")
ENTRY = "aviator.py"


def manifest(text: str) -> dict:
    """The fields Orca's TOML-subset parser reads from the # /// script block."""
    if not text.startswith("# /// script"):
        raise ValueError("the file must start with the '# /// script' block")
    end = text.find("\n# ///", 1)
    if end < 0:
        raise ValueError("the '# /// script' block is not closed")
    block = [ln[2:] if ln.startswith("# ") else ln.lstrip("#") for ln in text[:end].splitlines()[1:]]
    out, section = {"dependencies": None}, ""
    for ln in block:
        ln = ln.strip()
        if ln.startswith("["):
            section = ln.strip("[]").strip()
            continue
        m = re.match(r'([A-Za-z_-]+)\s*=\s*(.+)$', ln)
        if not m:
            continue
        k, v = m.group(1), m.group(2).strip()
        if section == "" and k == "dependencies":
            out["dependencies"] = ast.literal_eval(v)
        elif section == "" and k == "requires-python":
            out[k] = ast.literal_eval(v)
        elif section == "tool.orcaslicer.plugin" and k in ("name", "description", "author", "version"):
            out[k] = ast.literal_eval(v)
    return out


def check(path: str = SRC) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    m = manifest(text)
    for k in ("name", "description", "author", "version"):
        if not m.get(k):
            raise ValueError(f"the plugin header has no {k}")
    if m["name"] != "Aviator":
        raise ValueError(f"the plugin is named {m['name']!r}, not 'Aviator'")
    code_version = re.search(r'^PLUGIN_VERSION = "([^"]+)"', text, re.M)
    if not code_version or code_version.group(1) != m["version"]:
        raise ValueError(f"header version {m['version']} does not match PLUGIN_VERSION {code_version and code_version.group(1)}")
    if m["dependencies"]:
        raise ValueError(f"Aviator must not declare dependencies, found {m['dependencies']}")
    stdlib = set(sys.stdlib_module_names) | {"__future__", "orca"}
    for node in ast.walk(ast.parse(text)):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else []
        for n in names:
            if n and n.split(".")[0] not in stdlib:
                raise ValueError(f"imports {n}, which is not in the standard library")
    compile(text, path, "exec")  # a syntax error stops the build
    return m


COMPANION_DIR = os.path.join(ROOT, "aviator_companion")
COMPANION_MAIN = b"""import sys
from aviator_companion.cli import main
sys.exit(main())
"""


def build_companion(out_dir: str, version: str) -> str:
    """dist/aviator-companion.pyz: aviator.py (the same core file the plugin installs) and the
    aviator_companion package in one zip Python runs directly (python aviator-companion.pyz)."""
    path = os.path.join(out_dir, "aviator-companion.pyz")
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(SRC, ENTRY)
        for n in sorted(os.listdir(COMPANION_DIR)):
            if n.endswith(".py"):
                with open(os.path.join(COMPANION_DIR, n), "rb") as f:
                    data = f.read()
                compile(data, n, "exec")
                z.writestr("aviator_companion/" + n, data)
        z.writestr("__main__.py", COMPANION_MAIN)
    with open(tmp, "rb") as f:
        body = f.read()
    with open(path, "wb") as f:
        f.write(b"#!/usr/bin/env python3\n" + body)   # a zip may start with anything; this makes it runnable on macOS/Linux
    os.remove(tmp)
    os.chmod(path, 0o755)
    return path


def build(out_dir: str = os.path.join(ROOT, "dist"), companion: bool = False) -> list[str]:
    m = check(SRC)
    os.makedirs(out_dir, exist_ok=True)
    with open(SRC, "rb") as f:
        data = f.read()
    py = os.path.join(out_dir, ENTRY)
    with open(py, "wb") as f:
        f.write(data)
    zpath = os.path.join(out_dir, f"aviator-{m['version']}.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(ENTRY, data)
        readme = os.path.join(ROOT, "README.md")
        if os.path.exists(readme):
            z.write(readme, "README.md")
        lic = os.path.join(ROOT, "LICENSE")
        if os.path.exists(lic):
            z.write(lic, "LICENSE")
    return [py, zpath] + ([build_companion(out_dir, m["version"])] if companion else [])


if __name__ == "__main__":
    try:
        files = build(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "dist"), companion=True)
    except (ValueError, SyntaxError) as e:
        sys.exit(f"build failed: {e}")
    for p in files:
        with open(p, "rb") as f:
            print(f"{os.path.relpath(p, ROOT)}  sha256 {hashlib.sha256(f.read()).hexdigest()}")
    print("Install dist/aviator.py with Plugins > Install local plugin in OrcaSlicer 2.5.4 or newer.")
    print("Other slicers: run  python dist/aviator-companion.pyz  (window) or add --help (command line).")

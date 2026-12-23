"""Complete preset files for the slicer's command line (STL / STEP import).

A preset you save in an Orca-family slicer is stored as only the values you changed, plus
"inherits": the name of the preset it builds on, which builds on another, down to the vendor's
base files. The GUI follows that chain; the command line does not (OrcaSlicer 2.4.2 reads
--load-settings files as they are, needs "type" and "from" fields, and checks a process against
the printer through the printer's "inherits" name). So the companion follows the chain itself:

    flatten("My U1 PLA", "filament", index)  ->  one complete filament preset

found through the slicer's own folders (user presets, its copy of the system presets, and the
profiles it ships with), with "type", "from" and "name" set, and "inherits" naming the nearest
system preset, which is what the command line compares against a process's compatible printers.
"""
import json
import ntpath
import os
import posixpath
import sys

TYPES = ("machine", "process", "filament")

# Fields that describe a preset rather than set anything; never compared between slicers.
META = {"name", "inherits", "from", "type", "instantiation", "setting_id", "filament_id", "include",
        "compatible_printers", "compatible_printers_condition", "compatible_prints", "compatible_prints_condition",
        "version", "is_custom_defined", "base_id", "user_id", "updated_time", "description", "renamed_from",
        "print_settings_id", "printer_settings_id", "filament_settings_id", "default_print_profile",
        "default_filament_profile", "printer_variant", "nozzle_volume_type"}


class PresetError(ValueError):
    pass


# ---- where a slicer keeps its presets ----------------------------------------------------------
def data_dirs(data_names, env=None, platform=None, home=None):
    """Candidate data folders of a slicer (the folder that holds user/ and system/)."""
    env = os.environ if env is None else env
    platform = platform or sys.platform
    home = home or os.path.expanduser("~")
    out = []
    for n in data_names:
        if platform.startswith("win"):
            base = env.get("APPDATA") or ntpath.join(home, "AppData", "Roaming")
            out.append(ntpath.join(base, n))
        elif platform == "darwin":
            out.append(posixpath.join(home, "Library", "Application Support", n))
        else:
            out.append(posixpath.join(env.get("XDG_CONFIG_HOME") or posixpath.join(home, ".config"), n))
    return out


def resource_dirs(exe, platform=None):
    """The profiles folder shipped with the slicer at exe."""
    if not exe or exe.startswith("flatpak:"):
        return []
    platform = platform or sys.platform
    if platform == "darwin" and exe.rstrip("/").endswith(".app"):
        return [posixpath.join(exe, "Contents", "Resources", "profiles")]
    pm = ntpath if platform.startswith("win") else posixpath
    d = pm.dirname(exe)
    return [pm.join(d, "resources", "profiles"), pm.join(pm.dirname(d), "resources", "profiles"),
            pm.join(pm.dirname(d), "share", pm.basename(exe), "profiles")]


def data_dir_of(preset_path):
    """The slicer data folder a preset file lives in: <data>/user/<id>/<type>/x.json or
    <data>/system/<vendor>/<type>/x.json. None for a file somewhere else."""
    p = os.path.abspath(preset_path)
    parts = []
    for _ in range(4):
        p, tail = os.path.split(p)
        parts.append(tail)
    return p if parts[1] in TYPES and parts[3] in ("user", "system") else None


# ---- the index ----------------------------------------------------------------------------------
def _type_of(dirpath, root):
    rel = os.path.relpath(dirpath, root)
    for part in reversed(rel.replace("\\", "/").split("/")):
        if part in TYPES:
            return part
    return None


def _read(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            j = json.load(f)
    except (OSError, ValueError) as e:
        raise PresetError(f"Could not read the preset {path}: {e}") from None
    if not isinstance(j, dict):
        raise PresetError(f"{path} is not a preset file")
    return j


class Index:
    """Every preset under the given folders, by (type, name). Earlier folders win, so user presets
    come before the slicer's system copy, which comes before the profiles it ships with."""

    def __init__(self, roots):
        self.roots = [r for r in roots if r and os.path.isdir(r)]
        self.by = {}
        self.system = set()     # paths that are system presets (not the user's own)
        for root in self.roots:
            for dirpath, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                t = _type_of(dirpath, root)
                if not t:
                    continue
                for fn in files:
                    if not fn.lower().endswith(".json"):
                        continue
                    path = os.path.join(dirpath, fn)
                    name = os.path.splitext(fn)[0]
                    self.by.setdefault((t, name), path)   # file name is the preset name in every Orca fork
        self._named = None

    def _by_inner_name(self, t, name):
        """Fallback: a preset whose "name" field differs from its file name."""
        if self._named is None:
            self._named = {}
            for (tt, _), path in self.by.items():
                try:
                    n = _read(path).get("name")
                except PresetError:
                    continue
                if n:
                    self._named.setdefault((tt, n), path)
        return self._named.get((t, name))

    def find(self, t, name):
        return self.by.get((t, name)) or self._by_inner_name(t, name)


# ---- flattening ---------------------------------------------------------------------------------
def load(ref, t, index):
    """A preset by file path or by name -> (path, json)."""
    if os.path.isfile(ref):
        return ref, _read(ref)
    path = index.find(t, ref)
    if not path:
        raise PresetError(f"No {t} preset named {ref!r} in {', '.join(index.roots) or 'the slicer folders'}.")
    return path, _read(path)


def flatten(ref, t, index):
    """A complete preset: every value from the chain, the preset's own values last.
    Returns (preset dict, system name or None)."""
    path, own = load(ref, t, index)
    chain, seen = [own], {os.path.normcase(os.path.abspath(path))}
    system_name = own.get("name") if str(own.get("from") or "").lower() == "system" else None
    cur = own
    while True:
        parents = [cur.get("inherits")] if cur.get("inherits") else []
        if not parents:
            break
        pname = parents[0]
        ppath = index.find(t, pname)
        if not ppath:
            raise PresetError(f"The {t} preset {cur.get('name') or path!r} builds on {pname!r}, which is not in "
                              f"{', '.join(index.roots) or 'the slicer folders'}. Point Aviator at the slicer that saved it.")
        key = os.path.normcase(os.path.abspath(ppath))
        if key in seen:
            raise PresetError(f"The {t} preset {pname!r} inherits from itself.")
        seen.add(key)
        cur = _read(ppath)
        chain.append(cur)
        if system_name is None and str(cur.get("from") or "").lower() == "system" and str(cur.get("instantiation", "true")).lower() != "false":
            system_name = cur.get("name") or pname
    out = {}
    for p in reversed(chain):
        for inc in p.get("include") or []:   # some vendor files pull in shared parts
            ipath = index.find(t, inc)
            if ipath:
                out.update({k: v for k, v in _read(ipath).items() if k not in ("name", "inherits", "from", "instantiation")})
        out.update(p)
    is_system = str(own.get("from") or "").lower() == "system"
    out.update({"type": t, "name": own.get("name") or os.path.splitext(os.path.basename(path))[0],
                "from": "system" if is_system else "User", "inherits": "" if is_system else (system_name or "")})
    out.pop("include", None)
    out["instantiation"] = "true"
    return out, (out["name"] if is_system else system_name)


def flatten_set(presets, index):
    """{"machine", "process", "filaments"} refs -> complete presets the command line accepts."""
    if not presets.get("machine"):
        raise PresetError("No printer preset is set.")
    machine, m_sys = flatten(presets["machine"], "machine", index)
    printer_sys = m_sys or machine["name"]
    out = {"machine": machine, "process": None, "filaments": [], "printer_system_name": printer_sys}
    if presets.get("process"):
        proc, _ = flatten(presets["process"], "process", index)
        # An empty list means "every printer" in the GUI; the command line wants the printer named.
        if not proc.get("compatible_printers"):
            proc["compatible_printers"] = [printer_sys]
        elif printer_sys not in proc["compatible_printers"]:
            raise PresetError(f"The process preset {proc['name']!r} is not made for the printer {printer_sys!r}. "
                              "Pick a process preset of that printer.")
        out["process"] = proc
    for ref in presets.get("filaments") or []:
        fil, _ = flatten(ref, "filament", index)
        if not fil.get("compatible_printers"):
            fil.pop("compatible_printers", None)
        out["filaments"].append(fil)
    return out


def write_set(flat, folder):
    """Write the complete presets as files the command line takes: {"machine", "process", "filaments"}."""
    os.makedirs(folder, exist_ok=True)

    def put(name, j):
        p = os.path.join(folder, name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(j, f, indent=4, ensure_ascii=False)
        return p
    return {"machine": put("machine.json", flat["machine"]),
            "process": put("process.json", flat["process"]) if flat.get("process") else None,
            "filaments": [put(f"filament_{i + 1}.json", j) for i, j in enumerate(flat.get("filaments") or [])]}


# ---- did another slicer keep everything? --------------------------------------------------------
CRITICAL = ("printer_model", "nozzle_diameter", "printable_area", "printable_height", "filament_type",
            "nozzle_temperature", "hot_plate_temp", "layer_height", "wall_loops", "sparse_infill_density")


def _norm(v):
    vals = v if isinstance(v, list) else [v]
    out = []
    for x in vals:
        s = str(x).strip()
        try:
            s = repr(float(s.rstrip("%"))) + ("%" if s.endswith("%") else "")
        except ValueError:
            pass
        out.append(s)
    return out


def lost_settings(flat, ps):
    """What a project built by another slicer dropped or changed from the complete presets:
    (keys missing from the project, critical keys whose value differs). Both empty = kept."""
    missing, changed = set(), set()
    sources = [(flat.get("machine") or {}, None), (flat.get("process") or {}, None)]
    sources += [(f, i) for i, f in enumerate(flat.get("filaments") or [])]
    for src, slot in sources:
        for k, v in src.items():
            if k in META:
                continue
            if k not in ps:
                missing.add(k)
                continue
            if k not in CRITICAL:
                continue
            a, b = _norm(v), _norm(ps[k])
            if slot is not None:            # a filament's value sits at its slot in the project
                b = b[slot:slot + 1]
            if a and b and a[0] != b[0]:
                changed.add(k)
    return sorted(missing), sorted(changed)

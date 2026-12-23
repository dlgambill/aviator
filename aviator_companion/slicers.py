"""Which slicers are installed, which one wrote a project, and how to start one.

FLAVORS is the small per-flavor table: where each slicer installs, what its program is called,
how its 3MF names itself, and which of Aviator's settings it does not know. On top of the table,
a setting is only written when the project's own settings (a full dump the slicer wrote) carry
that key, so a key a flavor does not know is dropped, never written, even if the table misses it.

Install locations and program names marked "verified" come from Danny's own Windows setup or
the slicer's published packages; the rest are the usual locations, and a manual path
("config set slicer ...") always wins.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

from . import core

FLAVORS = {
    "orca": {
        "label": "OrcaSlicer",
        "exe": {"win": ["OrcaSlicer\\orca-slicer.exe"],                                   # verified (U1 Print Hub)
                "mac": ["OrcaSlicer.app"], "linux": ["orca-slicer", "OrcaSlicer"]},
        "flatpak": "io.github.softfever.OrcaSlicer",
        "appimage": "OrcaSlicer*.AppImage",
        # Keys Aviator can set that this flavor does not have.
        "unknown_keys": set(),
        "unknown_values": {},
        "renamed": {},
        "plugins_from": (2, 5),   # OrcaSlicer 2.5 and newer can run the Aviator plugin instead
    },
    "snapmaker": {
        "label": "Snapmaker Orca",
        "exe": {"win": ["Snapmaker_Orca\\snapmaker-orca.exe"],                            # verified (U1 Print Hub)
                "mac": ["Snapmaker Orca.app", "Snapmaker_Orca.app"], "linux": ["snapmaker-orca", "Snapmaker_Orca"]},
        "flatpak": None,
        "appimage": "Snapmaker*Orca*.AppImage",
        "unknown_keys": set(),
        "unknown_values": {},
        "renamed": {},
        "plugins_from": None,
    },
    "flashforge": {
        "label": "Flash Studio / Orca-Flashforge",
        "exe": {"win": ["Flash Studio\\flash-studio.exe", "Flashforge\\Flash Studio\\flash-studio.exe",
                        "Orca-Flashforge\\orca-flashforge.exe", "Flashforge\\Orca-Flashforge\\orca-flashforge.exe"],
                "mac": ["Flash Studio.app", "Orca-Flashforge.app"], "linux": ["flash-studio", "orca-flashforge"]},
        "flatpak": None,
        "appimage": "*Flash*.AppImage",
        # Built on OrcaSlicer 2.3: no idle temperature for parked heads.
        "unknown_keys": {"idle_temperature"},
        "unknown_values": {},
        "renamed": {},
        "plugins_from": None,
    },
    "bambu": {
        "label": "Bambu Studio",
        "exe": {"win": ["Bambu Studio\\bambu-studio.exe"],
                "mac": ["BambuStudio.app", "Bambu Studio.app"], "linux": ["bambu-studio", "BambuStudio"]},
        "flatpak": "com.bambulab.BambuStudio",
        "appimage": "Bambu*Studio*.AppImage",
        # OrcaSlicer additions Bambu Studio does not have.
        "unknown_keys": {"idle_temperature", "tree_support_branch_distance_organic", "support_material_interface_fan_speed"},
        "unknown_values": {"sparse_infill_pattern": {"crosshatch", "zig-zag"}},
        "renamed": {},
        "plugins_from": None,
    },
}

ORDER = ("snapmaker", "flashforge", "bambu", "orca")


def os_key(platform=None):
    p = platform or sys.platform
    return "win" if p.startswith("win") else "mac" if p == "darwin" else "linux"


# ---- which slicer wrote this project --------------------------------------------------------
_APP_RE = re.compile(rb'<metadata name="Application">([^<]*)</metadata>')
_ORCA_RE = re.compile(rb'<metadata name="OrcaSlicer">([^<]*)</metadata>')


def _version(s):
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", s or "")
    return tuple(int(x or 0) for x in m.groups()) if m else None


def flavor_of_text(app="", orca_ver="", ps=None):
    """Flavor id from the 3MF's Application metadata, its OrcaSlicer version tag and settings."""
    a = (app or "").lower()
    ps = ps or {}
    printer = " ".join(str(x) for x in core.as_list(ps.get("printer_settings_id")) + [str(ps.get("printer_model") or "")]).lower()
    if "snapmaker" in a:
        return "snapmaker"
    if "flashforge" in a or "flash studio" in a or "flashstudio" in a:
        return "flashforge"
    if orca_ver or "orca" in a:
        return "orca"
    if "bambu" in a:
        # Snapmaker Orca and Orca-Flashforge keep Bambu Studio's Application tag in some builds;
        # without an OrcaSlicer tag this is Bambu Studio's own file.
        return "bambu" if "snapmaker" not in printer else "snapmaker"
    return None


def read_origin(path):
    """{"flavor", "app", "orca_version"} for a 3MF, from its metadata (None values when unknown)."""
    with zipfile.ZipFile(path) as zf:
        names = {i.filename.lstrip("/"): i for i in zf.infolist()}
        head = zf.read(names["3D/3dmodel.model"])[:16384] if "3D/3dmodel.model" in names else b""
        ps = {}
        if core._PS in names:
            try:
                ps = json.loads(zf.read(names[core._PS]).decode("utf-8"))
            except ValueError:
                ps = {}
    m, o = _APP_RE.search(head), _ORCA_RE.search(head)
    app = m.group(1).decode("utf-8", "replace") if m else ""
    orca_ver = o.group(1).decode("utf-8", "replace") if o else ""
    return {"flavor": flavor_of_text(app, orca_ver, ps), "app": app or None, "orca_version": orca_ver or None}


def flavor_of_path(path):
    """Flavor id guessed from a slicer's program path."""
    p = os.path.basename(str(path or "").rstrip("\\/")).lower()
    full = str(path or "").lower()
    if "snapmaker" in full:
        return "snapmaker"
    if "flash" in full:
        return "flashforge"
    if "bambu" in p:
        return "bambu"
    if "orca" in p:
        return "orca"
    return None


def can_run_plugin(origin):
    """True when the project came from an OrcaSlicer that can run the Aviator plugin itself."""
    v = _version((origin or {}).get("orca_version"))
    need = FLAVORS["orca"]["plugins_from"]
    return (origin or {}).get("flavor") == "orca" and v is not None and v[:2] >= need


# ---- which settings a flavor can take ---------------------------------------------------------
FULL_DUMP = 100   # a slicer writes every option it knows; a settings file this big is one


def filter_rows(rows, flavor, ps):
    """Split 'apply' rows into (kept, dropped). dropped rows carry a reason.

    A key is dropped when the flavor's table lists it as unknown, when its value is one the
    flavor does not offer, or when the project carries a full settings dump without that key
    (the slicer that wrote it does not know it). Renamed keys are written under their own name."""
    f = FLAVORS.get(flavor or "") or {}
    unknown = f.get("unknown_keys") or set()
    bad_vals = f.get("unknown_values") or {}
    renamed = f.get("renamed") or {}
    ps = ps or {}
    full = len(ps) >= FULL_DUMP
    label = f.get("label") or "this slicer"
    kept, dropped = [], []
    for r in rows:
        if r.get("status") != "apply":
            continue
        k = r["key"]
        if k in unknown:
            dropped.append({**r, "reason": f"{label} has no {k} setting"})
            continue
        if str(r.get("set")) in (bad_vals.get(k) or ()):
            dropped.append({**r, "reason": f"{label} does not offer {r.get('set')} for {k}"})
            continue
        name = renamed.get(k, k)
        if full and name not in ps:
            dropped.append({**r, "reason": f"the slicer that saved this project has no {name} setting"})
            continue
        kept.append({**r, "key": name} if name != k else r)
    return kept, dropped


# ---- finding installed slicers ---------------------------------------------------------------
def _win_roots(env):
    roots = [env.get("ProgramFiles"), env.get("ProgramW6432"), env.get("ProgramFiles(x86)"),
             os.path.join(env.get("LOCALAPPDATA") or "", "Programs") if env.get("LOCALAPPDATA") else None,
             "C:\\Program Files"]
    out = []
    for r in roots:
        if r and r not in out:
            out.append(r)
    return out


def detect(env=None, platform=None, exists=os.path.exists, which=shutil.which, globber=glob.glob, home=None):
    """Installed slicers: [{"flavor", "label", "path"}], plugin-less flavors first."""
    env = os.environ if env is None else env
    osk = os_key(platform)
    home = home or os.path.expanduser("~")
    found = []

    def add(fl, p):
        if p and not any(x["path"] == p for x in found):
            found.append({"flavor": fl, "label": FLAVORS[fl]["label"], "path": p})
    for fl in ORDER:
        f = FLAVORS[fl]
        if osk == "win":
            for root in _win_roots(env):
                for rel in f["exe"]["win"]:
                    p = os.path.join(root, rel)
                    if exists(p):
                        add(fl, p)
        elif osk == "mac":
            for root in ("/Applications", os.path.join(home, "Applications")):
                for app in f["exe"]["mac"]:
                    p = os.path.join(root, app)
                    if exists(p):
                        add(fl, p)
        else:
            for name in f["exe"]["linux"]:
                p = which(name)
                if p:
                    add(fl, p)
            for d in (os.path.join(home, "Applications"), os.path.join(home, "Downloads"), os.path.join(home, ".local", "bin")):
                for p in sorted(globber(os.path.join(d, f["appimage"]))):
                    add(fl, p)
            if f.get("flatpak"):
                for base in ("/var/lib/flatpak/app", os.path.join(home, ".local/share/flatpak/app")):
                    if exists(os.path.join(base, f["flatpak"])):
                        add(fl, "flatpak:" + f["flatpak"])
    return found


def choose(c, origin=None, detected=None):
    """The slicer to open copies in: the manual path if set, else the installed slicer of the
    project's flavor, else the first one found. None when nothing is installed."""
    s = (c or {}).get("slicer") or {}
    if s.get("path"):
        return {"flavor": s.get("flavor") or flavor_of_path(s["path"]) or "orca", "path": s["path"], "manual": True}
    found = detected if detected is not None else detect()
    want = s.get("flavor") or (origin or {}).get("flavor")
    hit = next((x for x in found if x["flavor"] == want), None) or (found[0] if found else None)
    return {**hit, "manual": False} if hit else None


# ---- starting a slicer -------------------------------------------------------------------------
def launch_command(exe, files, platform=None):
    """argv that opens files in the slicer at exe (an .app bundle, a flatpak id or a program)."""
    files = [str(f) for f in files]
    if exe.startswith("flatpak:"):
        return ["flatpak", "run", exe[8:]] + files
    if os_key(platform) == "mac" and exe.rstrip("/").endswith(".app"):
        return ["open", "-a", exe] + files
    return [exe] + files


def open_in_slicer(exe, path, popen=subprocess.Popen, platform=None):
    """Start the slicer with the file loaded. Does not wait for it."""
    argv = launch_command(exe, [path], platform)
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os_key(platform) == "win":
        kw["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    else:
        kw["start_new_session"] = True
    popen(argv, **kw)
    return argv


MODEL_EXTS = (".stl", ".step", ".stp", ".obj")


def import_command(exe, model, out_3mf, presets, platform=None):
    """argv that turns an STL / STEP / OBJ into a 3MF project with the slicer's own command line:
    machine and process presets, one filament preset per slot, arranged on the plate, not sliced."""
    if os_key(platform) == "mac" and exe.rstrip("/").endswith(".app"):
        name = os.path.splitext(os.path.basename(exe.rstrip("/")))[0]
        exe = os.path.join(exe, "Contents", "MacOS", name)
    base = ["flatpak", "run", exe[8:]] if exe.startswith("flatpak:") else [exe]
    argv = base + ["--arrange", "1"]
    settings = [p for p in (presets.get("machine"), presets.get("process")) if p]
    if settings:
        argv += ["--load-settings", ";".join(settings)]
    fil = [p for p in presets.get("filaments") or [] if p]
    if fil:
        argv += ["--load-filaments", ";".join(fil)]
    return argv + ["--export-3mf", str(out_3mf), str(model)]


def import_model(exe, model, out_3mf, presets, run=subprocess.run, timeout=300, platform=None):
    """Run the slicer's command line to make a 3MF project from a model file. Returns out_3mf, or
    raises RuntimeError with what the slicer printed. The slicer must not already be open (a
    running copy can take the request over and nothing is written)."""
    if os.path.exists(out_3mf):
        os.remove(out_3mf)
    argv = import_command(exe, model, out_3mf, presets or {}, platform)
    try:
        r = run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"Could not run {exe}: {e}") from None
    if not os.path.exists(out_3mf):
        tail = "\n".join(((r.stdout or "") + "\n" + (r.stderr or "")).strip().splitlines()[-8:])
        raise RuntimeError("The slicer did not write a project (exit code {}). Close the slicer if it is open and try again, "
                           "or open the model in the slicer, save it as a project (.3mf) and fly that.{}".format(
                               r.returncode, ("\n" + tail) if tail else ""))
    return out_3mf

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
import ntpath
import os
import posixpath
import re
import shutil
import subprocess
import sys
import zipfile

from . import core

FLAVORS = {
    "orca": {
        "data": ["OrcaSlicer"],   # its data folder name (user and system presets)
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
        "data": ["Snapmaker_Orca", "Snapmaker Orca", "SnapmakerOrca"],   # its data folder name (user and system presets)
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
        "data": ["Flash Studio", "FlashStudio", "Orca-Flashforge"],   # its data folder name (user and system presets)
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
        "data": ["BambuStudio"],   # its data folder name (user and system presets)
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


def path_module(platform=None):
    """ntpath or posixpath: paths for that OS, built the same on whichever computer runs this."""
    return ntpath if os_key(platform) == "win" else posixpath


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


def same_program(a, b):
    """True when two slicer paths name the same program: on Windows "C:/Program Files/X.exe" and
    "c:\\program files\\x.exe" are one file."""
    if not a or not b:
        return False
    a, b = str(a), str(b)
    if a.startswith("flatpak:") or b.startswith("flatpak:"):
        return a == b
    windowsy = "\\" in a + b or re.match(r"^[A-Za-z]:", a) or re.match(r"^[A-Za-z]:", b)
    pm = ntpath if windowsy else posixpath
    return pm.normcase(pm.normpath(a)).rstrip("\\/") == pm.normcase(pm.normpath(b)).rstrip("\\/")


# ---- finding installed slicers ---------------------------------------------------------------
def _win_roots(env):
    pm = ntpath
    roots = [env.get("ProgramFiles"), env.get("ProgramW6432"), env.get("ProgramFiles(x86)"),
             pm.join(env.get("LOCALAPPDATA") or "", "Programs") if env.get("LOCALAPPDATA") else None] + SYSTEM_ROOTS["win"]
    out = []
    for r in roots:
        if r and r not in out:
            out.append(r)
    return out


# Fixed system folders searched besides the ones the environment names (tests point these elsewhere).
SYSTEM_ROOTS = {"win": ["C:\\Program Files"], "mac": ["/Applications"], "flatpak": ["/var/lib/flatpak/app"]}


def _which(name):
    return shutil.which(name)


def detect(env=None, platform=None, exists=None, which=None, globber=None, home=None):
    """Installed slicers: [{"flavor", "label", "path"}], plugin-less flavors first."""
    env = os.environ if env is None else env
    exists = exists or os.path.exists
    which = which or _which
    globber = globber or glob.glob
    osk = os_key(platform)
    home = home or os.path.expanduser("~")
    pm = path_module(platform)
    found = []

    def add(fl, p):
        if p and not any(same_program(x["path"], p) for x in found):
            found.append({"flavor": fl, "label": FLAVORS[fl]["label"], "path": p})
    for fl in ORDER:
        f = FLAVORS[fl]
        if osk == "win":
            for root in _win_roots(env):
                for rel in f["exe"]["win"]:
                    p = pm.join(root, rel)
                    if exists(p):
                        add(fl, p)
        elif osk == "mac":
            for root in SYSTEM_ROOTS["mac"] + [pm.join(home, "Applications")]:
                for app in f["exe"]["mac"]:
                    p = pm.join(root, app)
                    if exists(p):
                        add(fl, p)
        else:
            for name in f["exe"]["linux"]:
                p = which(name)
                if p:
                    add(fl, p)
            for d in (pm.join(home, "Applications"), pm.join(home, "Downloads"), pm.join(home, ".local", "bin")):
                for p in sorted(globber(pm.join(d, f["appimage"]))):
                    add(fl, p)
            if f.get("flatpak"):
                for base in SYSTEM_ROOTS["flatpak"] + [pm.join(home, ".local/share/flatpak/app")]:
                    if exists(pm.join(base, f["flatpak"])):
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


class ImportFailed(RuntimeError):
    """The slicer's command line did not make a project. kind: "crash" (it died: a signal or an
    access violation), "version" (the file is from a newer slicer), or "error" (it refused, with
    the reason it gave)."""

    def __init__(self, kind, message, detail=""):
        super().__init__(message)
        self.kind, self.detail = kind, detail


def import_command(exe, model, out_3mf, presets, platform=None):
    """argv that turns an STL / STEP / OBJ into a 3MF project with the slicer's own command line:
    machine and process presets, one filament preset per slot, arranged on the plate, not sliced.
    presets holds file paths of complete presets (see presets.write_set)."""
    if os_key(platform) == "mac" and exe.rstrip("/").endswith(".app"):
        name = posixpath.splitext(posixpath.basename(exe.rstrip("/")))[0]
        exe = posixpath.join(exe, "Contents", "MacOS", name)
    base = ["flatpak", "run", exe[8:]] if exe.startswith("flatpak:") else [exe]
    argv = base + ["--arrange", "1"]
    settings = [p for p in (presets.get("machine"), presets.get("process")) if p]
    if settings:
        argv += ["--load-settings", ";".join(settings)]
    fil = [p for p in presets.get("filaments") or [] if p]
    if fil:
        argv += ["--load-filaments", ";".join(fil)]
    return argv + ["--export-3mf", str(out_3mf), str(model)]


# Windows reports a crashed program through an NTSTATUS exit code whose top four bits are 0xC
# (0xC0000005 access violation, 0xC0000409 stack buffer overrun, ...) or the breakpoint code
# 0x80000003. Orca's own refusals are small negative numbers (-24 "file version not supported",
# -17 "process not compatible"), which Windows hands over as 0xFFFFFFE8, 0xFFFFFFEF: those are
# errors, not crashes. POSIX reports a crash as a negative code (the signal), or 128 + the signal
# when a wrapper such as flatpak passes it on.
_CRASH_SIGNALS = {4, 6, 7, 8, 11}   # SIGILL, SIGABRT, SIGBUS, SIGFPE, SIGSEGV


def is_crash(returncode, platform=None):
    if returncode is None or returncode == 0:
        return False
    if os_key(platform) == "win":
        u = returncode & 0xFFFFFFFF
        return (u & 0xF0000000) == 0xC0000000 or u == 0x80000003
    return returncode < 0 or (returncode - 128) in _CRASH_SIGNALS


def signed_code(returncode, platform=None):
    """The exit code as the program meant it: Windows' 0xFFFFFFE8 is -24, POSIX's 232 is -24."""
    if returncode is None:
        return None
    if os_key(platform) == "win":
        u = returncode & 0xFFFFFFFF
        return u - (1 << 32) if u >= (1 << 31) else u
    return returncode - 256 if 128 < returncode < 256 and (returncode - 128) not in _CRASH_SIGNALS else returncode


# OrcaSlicer's command line exit codes (src/libslic3r/Utils.hpp, 2.4.2), for when its log says nothing.
CLI_CODES = {
    -3: ("error", "The slicer could not find one of the files it was given."),
    -5: ("error", "The slicer could not read one of the preset files."),
    -6: ("error", "The slicer could not read the model file."),
    -15: ("error", "The slicer refused the printer for this project."),
    -16: ("error", "The slicer refused the printer for this project."),
    -17: ("error", "The process preset is not made for this printer. Pick a process preset of the same printer."),
    -21: ("error", "The slicer could not arrange the model on the plate (is it larger than the bed?)."),
    -24: ("version", "The file was saved by a newer slicer than this slicer's command line understands. Update the "
                     "slicer to the version that saved it, or open the file in that newer slicer and save it as a "
                     "project, then fly the project."),
}


_GENERIC = re.compile(r"found error, exit|^\s*$|^run:? *$", re.I)
_VERSION_RE = re.compile(r"File Version\s+(\S+)\s+not supported by current cli version\s+(\S+)", re.I)
_REASONS = (
    (re.compile(r"process not compatible with printer", re.I),
     "The process preset is not made for this printer. Pick a process preset of the same printer."),
    (re.compile(r"unknown config type", re.I),
     "A preset file has no type. Aviator writes complete presets, so this one came from somewhere else."),
    (re.compile(r"can not find setting file|input files to the slicer are not found", re.I),
     "The slicer could not find one of the files it was given."),
    (re.compile(r"not compatible with the 3mf|printer is not supported", re.I),
     "The slicer refused the printer for this project."),
    (re.compile(r"Loading setting file .* failed|preset file is invalid", re.I),
     "The slicer could not read one of the preset files."),
    (re.compile(r"model file to the slicer can not be parsed|load.*model.*fail", re.I),
     "The slicer could not read the model file."),
)


def failure_reason(text):
    """(kind, plain message, the slicer's own words) from what the command line printed and
    logged, or (None, None, last lines) when nothing is recognized."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip() and not _GENERIC.search(ln)]
    m = _VERSION_RE.search(text or "")
    if m:
        return ("version", f"The file was saved by a newer slicer (file version {m.group(1)}) than this slicer's "
                f"command line understands ({m.group(2)}). Update the slicer to the version that saved it, or open "
                "the file in that newer slicer and save it as a project, then fly the project.", m.group(0))
    for rx, msg in _REASONS:
        hit = next((ln for ln in lines if rx.search(ln)), None)
        if hit:
            return "error", msg, hit
    return None, None, "\n".join(lines[-6:])


def _logs(folder):
    out = []
    for p in sorted(glob.glob(os.path.join(folder, "*.log"))) + [os.path.join(folder, "result.json")]:
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                t = f.read()
        except OSError:
            continue
        if p.endswith("result.json"):
            try:
                t = str(json.loads(t).get("error_string") or "")
            except ValueError:
                pass
        out.append(t)
    return "\n".join(out)


def import_model(exe, model, out_3mf, presets, run=subprocess.run, timeout=300, platform=None):
    """Run the slicer's command line to make a 3MF project from a model file. Returns out_3mf, or
    raises ImportFailed. It runs in a temporary folder of its own, so the log the slicer writes to
    its working folder (00000.log) never lands in yours; the reason in that log is reported."""
    import tempfile
    if os.path.exists(out_3mf):
        os.remove(out_3mf)
    # Absolute paths: the command line runs in a folder of its own.
    argv = import_command(exe, os.path.abspath(model), os.path.abspath(out_3mf), presets or {}, platform)
    label = ntpath.basename(str(exe).rstrip("\\/")) or str(exe)
    with tempfile.TemporaryDirectory(prefix="aviator-cli-") as work:
        try:
            r = run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, cwd=work)
        except subprocess.TimeoutExpired:
            raise ImportFailed("error", f"{label} did not finish within {timeout // 60} minutes.") from None
        except OSError as e:
            raise ImportFailed("error", f"Could not run {exe}: {e}") from None
        said = "\n".join([r.stdout or "", r.stderr or "", _logs(work)])
    ok = r.returncode == 0 and os.path.exists(out_3mf)
    if ok:
        return out_3mf
    if os.path.exists(out_3mf):
        os.remove(out_3mf)   # a half-written project is not one
    if is_crash(r.returncode, platform):
        raise ImportFailed("crash", f"{label}'s command line crashed (exit code {r.returncode & 0xFFFFFFFF:#x}) while making a project "
                           f"from the model. If {label} is open, check that it is still running and save your work.",
                           said.strip()[-400:])
    code = signed_code(r.returncode, platform)
    kind, msg, words = failure_reason(said)
    if not kind and code in CLI_CODES:
        kind, msg = CLI_CODES[code]
    if kind:
        raise ImportFailed(kind, f"{label} could not make a project from the model: {msg}" + (f"\nThe slicer said: {words}" if words else ""), words)
    if r.returncode == 0:
        # Exit 0 and no file: an open copy of the slicer can take the request over.
        raise ImportFailed("error", f"{label} finished without writing a project. If it is open, close it and try again.", words)
    raise ImportFailed("error", f"{label} could not make a project from the model (exit code {code})."
                       + (f"\nThe slicer said: {words}" if words else ""), words)


# ---- is that slicer open right now? ----------------------------------------------------------
# On Danny's computer an open Snapmaker Orca window closed a few minutes after the companion ran
# that slicer's command line. It is not proven that the two are linked, so until it is ruled out
# the companion asks before running a slicer's command line while the same slicer is open.
def _program_name(exe):
    if exe.startswith("flatpak:"):
        return exe[8:]
    base = ntpath.basename(exe.rstrip("\\/"))
    if base.lower().endswith(".app"):
        return base[:-4]
    return base


def running(exe, platform=None, run=subprocess.run, proc="/proc"):
    """True when the slicer at exe has a process running, False when it has none, None when this
    computer cannot tell. Windows: tasklist (built into Windows). macOS: ps. Linux: /proc."""
    if not exe:
        return None
    name = _program_name(str(exe))
    osk = os_key(platform)
    try:
        if osk == "win":
            image = name if name.lower().endswith(".exe") else name + ".exe"
            r = run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=15,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            # One CSV row per process: "snapmaker-orca.exe","1234",...; none: an INFO line.
            return any(ln.strip().lower().startswith('"' + image.lower() + '"') for ln in (r.stdout or "").splitlines())
        if osk == "mac":
            r = run(["ps", "-axo", "comm="], capture_output=True, text=True, timeout=15)
            want = name.lower()
            return any(posixpath.basename(ln.strip()).lower() == want or ("/" + want + ".app/") in ln.lower()
                       for ln in (r.stdout or "").splitlines())
        if not os.path.isdir(proc):
            return None
        want = name.lower()
        for pid in os.listdir(proc):
            if not pid.isdigit():
                continue
            try:
                with open(os.path.join(proc, pid, "cmdline"), "rb") as f:
                    args = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
            except OSError:
                continue
            if args and (posixpath.basename(args[0]).lower() == want or (exe.startswith("flatpak:") and want in (a.lower() for a in args))):
                return True
        return False
    except (OSError, subprocess.SubprocessError):
        return None


OPEN_WARNING = ("{label} is open. Aviator is about to run {label}'s command line, and once an open {label} window "
                "closed a few minutes after that (it is not proven the two are linked). Save your work in {label} "
                "first, or close it.")

"""Flight outside the slicer: the same pipeline as the plugin, on a 3MF file.

    flight = analyze(path, c)        measure, check the library, ask the AI (or reuse), check rules
    saved  = apply(flight, c, keys)  write the optimized copy and its record into the library

The plugin's worker runs the same core steps (flight_measure, flight_answer, flight_result) on the
copy Orca exports; here the copy is the user's own file, read and never written.
"""
import json
import os
import tempfile
import zipfile

from . import config, core, slicers
from . import presets as P


class FlightError(RuntimeError):
    pass


def project_name(path):
    return os.path.splitext(os.path.basename(path))[0] or "Untitled project"


OPEN_AND_SAVE = ("Open {model} in {slicer}, save it as a project (File > Save project as, a .3mf), "
                 "and fly that project instead.")


def preset_index(c, sl, presets):
    """Where the presets and everything they build on can be found: the folders of the preset files
    themselves, the chosen slicer's data folder (user presets and its system copy), and the
    profiles it ships with."""
    flavor = (sl or {}).get("flavor") or (c.get("slicer") or {}).get("flavor") or "orca"
    roots = []
    for ref in [presets.get("machine"), presets.get("process")] + list(presets.get("filaments") or []):
        d = P.data_dir_of(ref) if ref and os.path.isfile(ref) else None
        if d and d not in roots:
            roots.append(d)
    for d in P.data_dirs(slicers.FLAVORS.get(flavor, {}).get("data") or []):
        if d not in roots:
            roots.append(d)
    roots += P.resource_dirs((sl or {}).get("path"))
    return P.Index(roots)


def _clear_to_run(exe, label, confirm):
    """Before running a slicer's command line: if that slicer is open, ask (confirm(message) -> bool).
    Without a way to ask, stop with the warning. True = go ahead."""
    if slicers.running(exe) is not True:
        return True
    msg = slicers.OPEN_WARNING.format(label=label)
    return bool(confirm and confirm(msg))


def prepare(path, c, cfg_path=None, presets=None, exe=None, on_status=None, confirm=None):
    """(the 3MF to analyze, notes) for path. A 3MF is used as it is. An STL / STEP / OBJ is turned
    into a project with the slicer's command line, given complete copies of the configured presets.
    If that slicer's command line crashes, another installed slicer may build the project, but only
    when the project it writes kept every setting of those presets; otherwise the person is told
    to save a project from their slicer."""
    say = on_status or (lambda s: None)
    if not os.path.isfile(path):
        raise FlightError(f"{path} is not a file")
    ext = os.path.splitext(path)[1].lower()
    if ext == ".3mf":
        return path, {}
    if ext not in slicers.MODEL_EXTS:
        raise FlightError("Aviator reads 3MF projects, or STL, STEP and OBJ models through your slicer.")
    model = os.path.basename(path)
    presets = presets or (c.get("presets") or {})
    sl = {"path": exe, "flavor": slicers.flavor_of_path(exe) or "orca"} if exe else slicers.choose(c)
    sl_label = slicers.FLAVORS.get((sl or {}).get("flavor") or "", {}).get("label") or "your slicer"
    if not presets.get("machine"):
        raise FlightError("To fly an STL or STEP file, Aviator needs your printer, process and filament presets "
                          "(config set-presets). Or: " + OPEN_AND_SAVE.format(model=model, slicer=sl_label))
    if not sl:
        raise FlightError("No slicer found. Set its path with: config set slicer \"<path to the program>\"")
    try:
        flat = P.flatten_set(presets, preset_index(c, sl, presets))
    except P.PresetError as e:
        raise FlightError(str(e)) from None
    work = config.work_dir(cfg_path)
    out = os.path.join(work, core.safe_name(project_name(path)) + ".3mf")
    with tempfile.TemporaryDirectory(prefix="aviator-presets-", dir=work) as pdir:
        files = P.write_set(flat, pdir)
        if not _clear_to_run(sl["path"], sl_label, confirm):
            raise FlightError(slicers.OPEN_WARNING.format(label=sl_label) + " Then fly again.")
        say(f"Making a project from {model} with {sl_label}")
        try:
            return slicers.import_model(sl["path"], path, out, files), {"flavor": sl.get("flavor"), "built_by": sl["path"]}
        except slicers.ImportFailed as e:
            if e.kind != "crash":
                raise FlightError(str(e)) from None
            first = e
        # The chosen slicer's command line crashed. Another installed one may build the project from
        # the same complete presets; it is kept only if nothing was lost on the way.
        tried = []
        for other in slicers.detect():
            if slicers.same_program(other["path"], sl["path"]):
                continue
            if not _clear_to_run(other["path"], other["label"], confirm):
                tried.append(f"{other['label']} (skipped: it is open)")
                continue
            say(f"{sl_label}'s command line crashed; trying {other['label']}")
            try:
                slicers.import_model(other["path"], path, out, files)
            except slicers.ImportFailed:
                tried.append(other["label"])
                continue
            try:
                with zipfile.ZipFile(out) as zf:
                    ps = json.loads(zf.read(core._PS).decode("utf-8"))
            except (OSError, KeyError, ValueError, zipfile.BadZipFile):
                ps = {}
            missing, changed = P.lost_settings(flat, ps)
            if ps and not missing and not changed:
                return out, {"flavor": sl.get("flavor"), "built_by": other["path"],
                             "note": f"{sl_label}'s command line crashed, so {other['label']} made the project from your presets."}
            os.remove(out)
            tried.append(f"{other['label']} (it would have dropped {len(missing) + len(changed)} of your settings)")
    raise FlightError(f"{first} This is a fault in the slicer, not in your file."
                      + (f" Also tried: {', '.join(tried)}." if tried else "")
                      + " " + OPEN_AND_SAVE.format(model=model, slicer=sl_label))


def analyze(path, c, plate=0, fresh=False, reuse_file=None, cfg_path=None, on_status=None, env=None, confirm=None):
    """Run Flight on path. Returns the flight dict the command line and the window show:
    result (the settings sheet), repeat (a saved copy of this model, if any) and what apply needs."""
    say = on_status or (lambda s: None)
    env = os.environ if env is None else env
    src, made = prepare(path, c, cfg_path, on_status=say, confirm=confirm)
    name = project_name(path)
    say("Measuring the model")
    try:
        g, fp = core.flight_measure(src, plate, name)
    except Exception as e:  # not a zip, no model inside
        raise FlightError(f"Could not read {os.path.basename(src)} as a 3MF project: {e}") from None
    if not g["ps"]:
        raise FlightError(f"{os.path.basename(src)} has no slicer settings inside. Open it in your slicer, "
                          "pick the printer and filament, save the project, and fly it again.")
    origin = slicers.read_origin(src)
    say("Checking your library")
    lib = core.library_dir(c)
    records = core.list_library(lib)
    printer = core.flight_printer(g)
    hits = core.find_repeats(records, (fp or {}).get("fp"), printer)
    repeat = None
    if hits:
        r = hits[0]
        repeat = {**core.record_view(r), "path": os.path.join(r["_dir"], r["file"]),
                  "same_printer": (r.get("printer") or "") == (printer or ""), "is_copy": core.in_library(src, lib)}
    prov = core.provider_of(c.get("provider"))
    key, _ = core.key_for(c, prov, env)
    cache = config.load_cache(cfg_path)
    ans = core.flight_answer(g, fp, c, records, printer, cache, key, force=fresh, reuse_file=reuse_file,
                             on_ask=lambda label: say("Asking " + label))
    if "error" in ans:
        raise FlightError(ans["error"])
    if ans["cache"] is not None:
        config.save_cache(ans["cache"], cfg_path)
    say("Checking the answer against your rules")
    res = core.flight_result(g, ans)
    # A project made from a model is for the slicer chosen for it, whichever command line built it.
    flavor = (c.get("slicer") or {}).get("flavor") or made.get("flavor") or origin["flavor"] or "orca"
    if made.get("flavor"):
        origin = {**origin, "flavor": made["flavor"]}
    kept, dropped = slicers.filter_rows([r for r in res["rows"] if r["status"] == "apply"], flavor, g["ps"])
    dropped_keys = {r["key"] for r in dropped}
    for r in res["rows"]:
        if r["status"] == "apply" and r["key"] in dropped_keys:
            r.update(status="blocked", reason=next(d["reason"] for d in dropped if d["key"] == r["key"]))
    return {"path": path, "source": src, "name": name, "plate": plate, "ps": g["ps"], "fp": fp, "printer": printer,
            "origin": origin, "flavor": flavor, "repeat": repeat, "result": res, "suggestion": ans["suggestion"],
            "provider": ans["provider"], "source_kind": ans["meta"]["source"],
            "from_file": (ans["meta"].get("library") or {}).get("file"), "lib": lib, "records": records,
            "made": made}


def applicable(flight):
    return [r for r in flight["result"]["rows"] if r["status"] == "apply"]


def apply(flight, c, keys=None, now=None):
    """Write the optimized copy for the chosen rows (all applicable rows when keys is None) into
    the library, with its record beside it. The analyzed file is never written."""
    rows = applicable(flight)
    if keys is not None:
        want = set(keys)
        unknown = want - {r["key"] for r in rows}
        if unknown:
            raise FlightError("Not on the sheet as a change to apply: " + ", ".join(sorted(unknown)))
        rows = [r for r in rows if r["key"] in want]
    if not rows:
        raise FlightError("Nothing to apply: the sheet has no changes for this file.")
    if not flight.get("fp"):
        raise FlightError("This project has no mesh Aviator can read, so it cannot be kept in the library.")
    err = core.check_library_dir(c.get("libraryDir"))
    if err:
        raise FlightError(err)
    lib = flight["lib"]
    os.makedirs(lib, exist_ok=True)
    records = core.list_library(lib)
    if flight.get("from_file"):  # reused from a saved copy: refresh that same copy
        records = [r for r in records if r.get("file") == flight["from_file"]] + [r for r in records if r.get("file") != flight["from_file"]]
    out = core.library_file_for(lib, flight["name"], flight["printer"], flight["fp"]["fp"], records, os.listdir(lib))
    ps, done = core.embed_settings(flight["ps"], rows)
    _write_copy(flight["source"], out, ps)
    done_rows = [r for r in rows if any(a["key"] == r["key"] for a in done)]
    rec = core.build_record(out, flight["name"], flight["ps"], flight["fp"], flight["suggestion"], done_rows,
                            flight["provider"], flight["result"].get("model"), flight["source_kind"],
                            flight["path"], now=now)
    rec["made_by"] = "companion"
    rec["slicer"] = flight.get("flavor")
    core.write_record(out, rec)
    return {"path": out, "record": rec, "applied": done}


def _write_copy(src, out, ps):
    """write_settings_3mf, also when out is src itself (a library copy flown again)."""
    if os.path.normcase(os.path.abspath(out)) != os.path.normcase(os.path.abspath(src)):
        return core.write_settings_3mf(src, out, ps)
    staged = out + ".src"
    os.replace(src, staged)
    try:
        core.write_settings_3mf(staged, out, ps)
    except Exception:
        os.replace(staged, src)
        raise
    os.remove(staged)
    return out


def open_copy(path, c, origin=None):
    """Open a file in the user's slicer. Returns the slicer used, or raises FlightError."""
    sl = slicers.choose(c, origin)
    if not sl:
        raise FlightError("No slicer found. Set its path with: config set slicer \"<path to the program>\"")
    if not sl["path"].startswith("flatpak:") and not os.path.exists(sl["path"]):
        raise FlightError(f"{sl['path']} does not exist. Fix it with: config set slicer \"<path to the program>\"")
    slicers.open_in_slicer(sl["path"], path)
    return sl


def find_in_library(c, name):
    """A saved copy by file name, project name or the start of either."""
    lib = core.library_dir(c)
    recs = core.list_library(lib)
    n = str(name or "").lower()
    for test in (lambda r: r["file"].lower() == n, lambda r: (r.get("name") or "").lower() == n,
                 lambda r: r["file"].lower().startswith(n) or (r.get("name") or "").lower().startswith(n)):
        hits = [r for r in recs if test(r)]
        if hits:
            return os.path.join(hits[0]["_dir"], hits[0]["file"])
    return None

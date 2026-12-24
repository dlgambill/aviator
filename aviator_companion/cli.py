"""Command line for the Aviator companion.

    aviator-companion fly MODEL.3mf          analyze, show the sheet, ask to apply, ask to open
    aviator-companion analyze MODEL.3mf      show the sheet only
    aviator-companion apply MODEL.3mf        write the optimized copy (all changes, or --only k1,k2)
    aviator-companion library                list the optimized copies
    aviator-companion open NAME|FILE         open a copy (or any file) in your slicer
    aviator-companion slicers                the slicers found on this computer
    aviator-companion config show|set|set-key|set-presets
    aviator-companion gui                    the small window

"analyze" keeps the answer, so a later "apply" on the same file costs no second AI call.
"""
import argparse
import getpass
import json
import os
import sys

from . import COMPANION_VERSION, config, core, engine, slicers

KEY_WARNING = "Keys are stored unencrypted in {path}. Anyone who can read your files can read them."


def _out(s=""):
    print(s)


def sheet_lines(flight):
    """The settings sheet as text."""
    res = flight["result"]
    L = []
    src = {"library": "reused from your library (no AI call)", "cache": "same answer as last time (no AI call)"}.get(flight["source_kind"])
    who = core.model_label(flight["provider"], res.get("model")) if res.get("model") else core.PROVIDERS[flight["provider"]]["label"]
    L.append(f"{flight['name']}  ·  {flight['printer'] or 'printer not named'}  ·  {src or who}")
    if (flight.get("made") or {}).get("note"):
        L.append(flight["made"]["note"])
    if res.get("cost") is not None:
        L.append(f"Cost: about ${res['cost']:.3f}")
    if flight.get("repeat") and flight["source_kind"] != "library":
        r = flight["repeat"]
        L.append(f"In your library: {r['file']} ({r['printer'] or 'no printer'}, {r['saved_at']})")
    an = res.get("analysis") or {}
    if an.get("object") or an.get("use"):
        L += ["", "Analysis: " + " - ".join(x for x in (an.get("object"), an.get("use")) if x)]
    if an.get("priorities"):
        L.append("  Priorities: " + "; ".join(an["priorities"]))
    if an.get("risks"):
        L.append("  Risks: " + "; ".join(an["risks"]))
    if res.get("summary"):
        L += ["", res["summary"]]
    groups = (("apply", "Changes"), ("same", "Already set"), ("blocked", "Not applied"), ("advice", "Set by hand"))
    for status, title in groups:
        rows = [r for r in res["rows"] if r["status"] == status]
        if not rows:
            continue
        L += ["", title + ":"]
        for r in rows:
            if status == "apply":
                cur = r.get("current")
                L.append(f"  [{r['key']}] {r['label']}: {cur if cur is not None else '?'} -> {r['set']}")
                if r.get("why"):
                    L.append(f"      {r['why']}")
            elif status == "advice":
                L.append(f"  {r['label']}: {r['value']}" + (f"  ({r['why']})" if r.get("why") else ""))
            else:
                L.append(f"  {r['label']}: {r.get('value') or r.get('set') or ''}  ({r.get('reason')})")
    if res.get("watch"):
        L += ["", "Watch:"] + [f"  - {w}" for w in res["watch"]]
    if res.get("orientation"):
        L += ["", f"Orientation: {res['orientation']}"]
    return L


def _flight_json(f):
    return {k: f[k] for k in ("path", "name", "printer", "flavor", "origin", "repeat", "result", "provider", "source_kind")}


def _ask(q, yes=False):
    if yes:
        return True
    try:
        return input(q + " [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _status(args):
    return None if getattr(args, "json", False) else (lambda s: print("  " + s + "...", file=sys.stderr))


def _confirm(args):
    """How the command line answers "that slicer is open, go on?": --yes says yes (after showing
    the warning), a terminal asks, anything else (a script) stops with the warning."""
    def ask(msg):
        print("\n" + msg, file=sys.stderr)
        if getattr(args, "yes", False):
            return True
        if not sys.stdin or not sys.stdin.isatty():
            return False
        return _ask("Have you saved your work there, and should Aviator go on?")
    return ask


def _analyze(args, c):
    return engine.analyze(args.file, c, plate=max(args.plate - 1, 0), fresh=args.fresh, cfg_path=args.config,
                          on_status=_status(args), confirm=_confirm(args))


def cmd_analyze(args, c):
    f = _analyze(args, c)
    if args.json:
        _out(json.dumps(_flight_json(f), indent=2, default=str))
    else:
        _out("\n".join(sheet_lines(f)))
        if engine.applicable(f):
            _out(f"\nTo write the optimized copy: apply \"{args.file}\"  (or --only key,key)")
    return 0


def _apply_and_report(f, c, keys, args):
    saved = engine.apply(f, c, keys)
    _out(f"Saved {len(saved['applied'])} change(s) to {saved['path']}")
    _out("The original file was not changed.")
    return saved


def cmd_apply(args, c):
    f = _analyze(args, c)
    keys = [k.strip() for k in args.only.split(",") if k.strip()] if args.only else None
    saved = _apply_and_report(f, c, keys, args)
    if args.open:
        sl = engine.open_copy(saved["path"], c, f["origin"])
        _out(f"Opening it in {sl['path']}")
    return 0


def cmd_fly(args, c):
    f = _analyze(args, c)
    _out("\n".join(sheet_lines(f)))
    rows = engine.applicable(f)
    target = None
    if rows:
        _out("")
        if _ask(f"Apply these {len(rows)} change(s) and save an optimized copy to your library?", args.yes):
            target = _apply_and_report(f, c, None, args)["path"]
    elif f.get("repeat"):
        _out("\nNothing new to change. Your saved copy: " + f["repeat"]["path"])
        target = f["repeat"]["path"]
    if target and (args.open or (not args.no_open and _ask("Open it in your slicer?", args.yes))):
        sl = engine.open_copy(target, c, f["origin"])
        _out(f"Opening it in {sl['path']}")
    return 0


def cmd_library(args, c):
    lib = core.library_dir(c)
    recs = core.list_library(lib)
    if args.json:
        _out(json.dumps([core.record_view(r) for r in recs], indent=2))
        return 0
    _out(f"Library: {lib}")
    if not recs:
        _out("  (empty)")
    for r in recs:
        v = core.record_view(r)
        _out(f"  {v['file']}  ·  {v['printer'] or '-'}  ·  {v['saved_at']}  ·  {v['changed']} change(s)  ·  {v['provider'] or ''}")
    return 0


def cmd_open(args, c):
    path = args.target if os.path.isfile(args.target) else engine.find_in_library(c, args.target)
    if not path:
        raise engine.FlightError(f"No file or library copy named {args.target!r}.")
    origin = slicers.read_origin(path) if path.lower().endswith(".3mf") else None
    sl = engine.open_copy(path, c, origin)
    _out(f"Opening {path} in {sl['path']}")
    return 0


def cmd_slicers(args, c):
    found = slicers.detect()
    chosen = slicers.choose(c, detected=found)
    if not found:
        _out("No slicer found in the usual places. Set yours with: config set slicer \"<path to the program>\"")
    for x in found:
        _out(f"  {x['label']}: {x['path']}")
    if chosen:
        _out(f"Copies open in: {chosen['path']}" + (" (set by you)" if chosen.get("manual") else ""))
    return 0


def cmd_config(args, c):
    if args.action == "show":
        _out(json.dumps(config.view(c), indent=2, ensure_ascii=False))
        _out(f"Settings file: {args.config}")
        return 0
    if args.action == "set":
        if not args.name:
            _out("Settings you can set:")
            for k, v in config.SIMPLE.items():
                _out(f"  {k}: {v}")
            return 0
        config.set_value(c, args.name, " ".join(args.value))
        config.save(c, args.config)
        _out(f"Saved {args.name}.")
        return 0
    if args.action == "set-key":
        prov = args.name or core.provider_of(c.get("provider"))
        key = " ".join(args.value) if args.value else getpass.getpass(f"{core.PROVIDERS.get(prov, {}).get('label', prov)} API key (blank removes it): ")
        config.set_key(c, prov, key)
        c.setdefault("provider", prov)
        config.save(c, args.config)
        _out("Key saved." if key.strip() else "Key removed.")
        _out(KEY_WARNING.format(path=args.config))
        return 0
    if args.action == "set-presets":
        if not args.machine:
            raise engine.FlightError("Give at least the printer: config set-presets --machine \"<preset name or .json file>\"")
        # A file path or a preset name as the slicer shows it; names are looked up when you fly.
        c["presets"] = {"machine": args.machine, "process": args.process, "filaments": list(args.filament or [])}
        config.save(c, args.config)
        _out("Presets saved for STL and STEP files. Aviator follows each preset back to the slicer's own "
             "system presets and hands the command line complete copies.")
        return 0
    return 2


def cmd_gui(args, c):
    from . import gui
    return gui.main(args.config)


def parser():
    p = argparse.ArgumentParser(prog="aviator-companion", description="Aviator for slicers without OrcaSlicer's plugin system.")
    p.add_argument("--version", action="version", version=f"Aviator companion {COMPANION_VERSION}")
    p.add_argument("--config", help="settings file (default: in your user profile)")
    sub = p.add_subparsers(dest="cmd")

    def file_cmd(name, help_):
        s = sub.add_parser(name, help=help_)
        s.add_argument("file", help="a 3MF project (or an STL / STEP / OBJ model, with presets set)")
        s.add_argument("--plate", type=int, default=1, help="plate number (default 1)")
        s.add_argument("--fresh", action="store_true", help="ask the AI again, even for a model already in the library")
        return s
    s = file_cmd("fly", "analyze, review, apply and open")
    s.add_argument("--yes", action="store_true", help="answer yes to every question")
    s.add_argument("--open", action="store_true", help="open the copy without asking")
    s.add_argument("--no-open", action="store_true", help="do not offer to open the copy")
    s = file_cmd("analyze", "show the settings sheet")
    s.add_argument("--json", action="store_true")
    s.add_argument("--yes", action="store_true", help="go on even if the slicer is open (after saving your work there)")
    s = file_cmd("apply", "write the optimized copy to the library")
    s.add_argument("--only", help="comma-separated setting keys to apply (default: every change)")
    s.add_argument("--yes", action="store_true", help="go on even if the slicer is open (after saving your work there)")
    s.add_argument("--open", action="store_true", help="open the copy in your slicer")
    s = sub.add_parser("library", help="list the optimized copies")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("open", help="open a library copy or a file in your slicer")
    s.add_argument("target")
    sub.add_parser("slicers", help="the slicers found on this computer")
    s = sub.add_parser("config", help="show or change settings")
    s.add_argument("action", choices=["show", "set", "set-key", "set-presets"])
    s.add_argument("name", nargs="?")
    s.add_argument("value", nargs="*")
    s.add_argument("--machine")
    s.add_argument("--process")
    s.add_argument("--filament", action="append")
    sub.add_parser("gui", help="open the window")
    return p


COMMANDS = {"fly": cmd_fly, "analyze": cmd_analyze, "apply": cmd_apply, "library": cmd_library, "open": cmd_open,
            "slicers": cmd_slicers, "config": cmd_config, "gui": cmd_gui}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # an AI summary can hold any character; never crash printing it
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    args = parser().parse_args(argv)
    args.config = args.config or config.config_path()
    if not args.cmd:
        args.cmd = "gui"   # double-clicking the .pyz opens the window
    try:
        c = config.load(args.config)
        return COMMANDS[args.cmd](args, c) or 0
    except (engine.FlightError, ValueError) as e:
        print(f"aviator-companion: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130

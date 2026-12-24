"""The companion for slicers without a plugin system: the 3MF write, the flavor table, slicer
detection, library reuse and the command line. Offline: the AI and the slicer are faked.
Run with  python3 -m pytest tests
"""
import hashlib, io, json, os, subprocess, sys, zipfile
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import aviator as A  # noqa: E402
import aviator_companion as AC  # noqa: E402
from aviator_companion import cli, config, engine, slicers  # noqa: E402
from test_geometry import _object, _sphere  # noqa: E402

# The real module values, taken before conftest points them away from this computer; a test that
# checks detection itself puts them back with fake file checks, so nothing real is looked at.
REAL_ROOTS = dict(slicers.SYSTEM_ROOTS)
REAL_RUNNING = slicers.running

V, T = _sphere(0, 0, 20, 20, 24, 12)
KEY = "sk-ant-" + "k" * 30
PS = {"printer_settings_id": "Snapmaker U1 (0.4 nozzle)", "printer_model": "Snapmaker U1", "print_settings_id": "0.20mm Standard",
      "filament_settings_id": ["PLA A", "PLA A"], "filament_type": ["PLA", "PLA"], "brim_width": "0", "brim_type": "no_brim",
      "layer_height": "0.2", "outer_wall_speed": ["200"], "nozzle_temperature": ["210", "210"], "wall_loops": "2",
      "different_settings_to_system": ["", "", "", ""]}
SUG = {"summary": "Tall ball", "settings": [
    {"key": "brim_width", "label": "Brim width", "value": "8 mm", "set": "8", "from": "0", "why": "small base"},
    {"key": "outer_wall_speed", "label": "Outer wall speed", "value": "120", "set": "120", "why": "smooth curve"},
    {"key": "nozzle_temperature", "label": "Nozzle temperature", "value": "215", "set": "215", "why": "layer bond"},
    {"key": "fuzzy_skin", "label": "Fuzzy skin", "value": "none", "why": "keep it smooth"}],
    "structural": {"is": False, "why": None}, "watch": ["Thin neck"], "orientation": None}
APP_ORCA = '<metadata name="Application">BambuStudio-02.06.00.51</metadata><metadata name="OrcaSlicer">2.4.2</metadata>'


def project(path, ps=PS, app=APP_ORCA, verts=V):
    xml = ('<?xml version="1.0"?><model unit="millimeter">' + app + '<resources>' + _object(1, verts, T) +
           '</resources><build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 100 100 0"/></build></model>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("3D/3dmodel.model", xml)
        z.writestr("Metadata/project_settings.config", json.dumps(ps))
        z.writestr("Metadata/model_settings.config", '<config><object id="1"><metadata key="name" value="Ball"/></object></config>')
        z.writestr("Metadata/plate_1.png", b"\x89PNG fake")
    return str(path)


def members(path):
    with zipfile.ZipFile(path) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


@pytest.fixture
def env(tmp_path, monkeypatch):
    cfg = str(tmp_path / "profile" / "companion.json")
    lib = str(tmp_path / "Library")
    c = {"provider": "anthropic", "keys": {"anthropic": KEY}, "libraryDir": lib}
    config.save(c, cfg)
    calls = []

    def fake_ask(prov, key, model, req, base=None):
        calls.append((prov, key, model))
        return {"suggestion": json.loads(json.dumps(SUG)), "model": model, "cost": 0.012}
    monkeypatch.setattr(A, "ask_for_suggestion", fake_ask)
    for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "models").mkdir()
    src = project(tmp_path / "models" / "Ball.3mf")
    opened = []
    monkeypatch.setattr(slicers, "open_in_slicer", lambda exe, path, **kw: opened.append((exe, path)) or [exe, path])
    return type("E", (), {"cfg": cfg, "lib": lib, "c": c, "calls": calls, "src": src, "tmp": tmp_path, "opened": opened})


# ---- one core ----------------------------------------------------------------------------------
def test_companion_uses_the_plugin_file_as_its_core():
    assert AC.core is A                       # the very module the plugin installs, not a copy
    assert AC.COMPANION_VERSION == A.PLUGIN_VERSION
    assert A.orca is None                     # importing the core outside Orca needs no orca module
    for name in ("flight_measure", "flight_answer", "flight_result", "embed_settings", "write_settings_3mf"):
        assert callable(getattr(A, name))


def test_companion_package_has_no_rules_of_its_own():
    """The decisions stay in the core: the companion never defines the guardrail or house rules."""
    for f in os.listdir(os.path.join(ROOT, "aviator_companion")):
        if f.endswith(".py"):
            text = open(os.path.join(ROOT, "aviator_companion", f), encoding="utf-8").read()
            for name in ("TUNE =", "def plan_rows", "def normalize", "def house_rules", "def mesh_signature", "RESPONSE_SCHEMA ="):
                assert name not in text, (f, name)


# ---- the 3MF write -----------------------------------------------------------------------------
def test_embed_round_trip_values_markers_and_geometry(tmp_path):
    src = project(tmp_path / "in.3mf")
    before = sha(src)
    rows = [{"key": "brim_width", "set": "8", "status": "apply", "filament": False},
            {"key": "outer_wall_speed", "set": "120", "status": "apply", "filament": False},
            {"key": "nozzle_temperature", "set": "215", "status": "apply", "filament": True},
            {"key": "wall_loops", "set": "3", "status": "same"}]
    ps, applied = A.embed_settings(PS, rows)
    assert [a["key"] for a in applied] == ["brim_width", "outer_wall_speed", "nozzle_temperature"]
    out = A.write_settings_3mf(src, str(tmp_path / "out.3mf"), ps)
    a, b = members(src), members(out)
    assert set(a) == set(b)
    for name in a:
        if name != "Metadata/project_settings.config":
            assert a[name] == b[name], name           # geometry, plate data, picture: unchanged
    got = json.loads(b["Metadata/project_settings.config"])
    assert got["brim_width"] == "8"
    assert got["outer_wall_speed"] == ["120"]        # a list keeps its shape
    assert got["nozzle_temperature"] == ["215", "215"]
    assert got["wall_loops"] == "2"                  # a row that is not 'apply' is not written
    diff = got["different_settings_to_system"]
    assert diff[0] == "brim_width;outer_wall_speed"  # process edits
    assert diff[1] == diff[2] == "nozzle_temperature"  # each filament slot
    assert diff[3] == ""                             # printer untouched
    assert sha(src) == before                        # the source is never written
    assert PS["brim_width"] == "0"                   # nor the dict it came from
    # the copy reads back through the same core as any project
    g = A.gather(out)
    assert g["ps"]["brim_width"] == "8" and g["facts"]["ok"]
    assert A.fingerprint_file(out) == A.fingerprint_file(src)


def test_embed_creates_markers_and_covers_all_slots(tmp_path):
    ps0 = {k: v for k, v in PS.items() if k != "different_settings_to_system"}
    ps, _ = A.embed_settings(ps0, [{"key": "idle_temperature", "set": "180", "status": "apply", "filament": True, "allSlots": True}])
    assert ps["idle_temperature"] == ["180", "180"]
    assert ps["different_settings_to_system"] == ["", "idle_temperature", "idle_temperature", ""]
    ps2, applied = A.embed_settings(ps0, [])
    assert applied == [] and "different_settings_to_system" not in ps2


def test_write_refuses_to_replace_its_source(tmp_path):
    src = project(tmp_path / "in.3mf")
    with pytest.raises(ValueError):
        A.write_settings_3mf(src, src, PS)
    assert not os.path.exists(src + ".tmp")


# ---- flavors -------------------------------------------------------------------------------------
@pytest.mark.parametrize("app,orca,ps,want", [
    ("BambuStudio-02.06.00.51", "2.4.2", {}, "orca"),                  # what OrcaSlicer 2.4.2 really writes
    ("Snapmaker_Orca-2.4.2", "", {}, "snapmaker"),
    ("BambuStudio-01.10.01.50", "", {"printer_settings_id": "Snapmaker U1 (0.4 nozzle)"}, "snapmaker"),
    ("Orca-Flashforge-1.4.0", "", {}, "flashforge"),
    ("Flash Studio 1.2", "", {}, "flashforge"),
    ("BambuStudio-02.03.00.70", "", {"printer_settings_id": "Bambu Lab P1S 0.4 nozzle"}, "bambu"),
    ("", "", {}, None),
])
def test_flavor_of_a_project(app, orca, ps, want):
    assert slicers.flavor_of_text(app, orca, ps) == want


def test_read_origin_and_plugin_check(tmp_path):
    o = slicers.read_origin(project(tmp_path / "a.3mf"))
    assert o == {"flavor": "orca", "app": "BambuStudio-02.06.00.51", "orca_version": "2.4.2"}
    assert not slicers.can_run_plugin(o)
    assert slicers.can_run_plugin({"flavor": "orca", "orca_version": "2.5.4"})
    assert not slicers.can_run_plugin({"flavor": "snapmaker", "orca_version": "2.5.0"})


def test_every_flavor_has_the_table_fields():
    for fid, f in slicers.FLAVORS.items():
        assert set(f) >= {"label", "exe", "unknown_keys", "unknown_values", "renamed"}, fid
        assert set(f["exe"]) == {"win", "mac", "linux"}
        for k in f["unknown_keys"] | set(f["unknown_values"]) | set(f["renamed"]):
            assert k in A.TUNE, (fid, k)                 # the table only speaks of keys Aviator can set


def test_filter_rows_drops_what_a_flavor_does_not_know():
    rows = [{"key": "idle_temperature", "set": "180", "status": "apply"},
            {"key": "sparse_infill_pattern", "set": "crosshatch", "status": "apply"},
            {"key": "brim_width", "set": "8", "status": "apply"},
            {"key": "layer_height", "set": "0.2", "status": "same"}]
    kept, dropped = slicers.filter_rows(rows, "bambu", {"brim_width": "0"})
    assert [r["key"] for r in kept] == ["brim_width"]
    assert {r["key"] for r in dropped} == {"idle_temperature", "sparse_infill_pattern"}
    kept, _ = slicers.filter_rows(rows, "orca", {})
    assert [r["key"] for r in kept] == ["idle_temperature", "sparse_infill_pattern", "brim_width"]
    # A full settings dump without the key: the slicer that wrote it does not know it.
    full = {f"k{i}": "1" for i in range(150)} | {"brim_width": "0"}
    kept, dropped = slicers.filter_rows(rows, "orca", full)
    assert [r["key"] for r in kept] == ["brim_width"]
    assert "saved this project has no idle_temperature" in dropped[0]["reason"]


# ---- detection and launching ------------------------------------------------------------------
def test_detect_on_windows():
    have = {"C:\\Program Files\\Snapmaker_Orca\\snapmaker-orca.exe", "C:\\Program Files\\OrcaSlicer\\orca-slicer.exe"}
    env = {"ProgramFiles": "C:\\Program Files"}
    found = slicers.detect(env=env, platform="win32", exists=lambda p: p.replace("/", "\\") in have)
    assert [x["flavor"] for x in found] == ["snapmaker", "orca"]


def test_detect_on_mac_and_linux(monkeypatch):
    monkeypatch.setattr(slicers, "SYSTEM_ROOTS", REAL_ROOTS)
    _detect_on_mac_and_linux()


def _detect_on_mac_and_linux():
    found = slicers.detect(env={}, platform="darwin", exists=lambda p: p in ("/Applications/BambuStudio.app", "/Users/maker/Applications/OrcaSlicer.app"),
                           home="/Users/maker")
    assert found == [{"flavor": "bambu", "label": "Bambu Studio", "path": "/Applications/BambuStudio.app"},
                     {"flavor": "orca", "label": "OrcaSlicer", "path": "/Users/maker/Applications/OrcaSlicer.app"}]
    globs = []
    found = slicers.detect(env={}, platform="linux", exists=lambda p: p == "/home/d/.local/share/flatpak/app/io.github.softfever.OrcaSlicer",
                           which=lambda n: "/usr/bin/snapmaker-orca" if n == "snapmaker-orca" else None,
                           globber=lambda pat: globs.append(pat) or [], home="/home/d")
    assert [x["path"] for x in found] == ["/usr/bin/snapmaker-orca", "flatpak:io.github.softfever.OrcaSlicer"]
    assert "/home/d/Downloads/OrcaSlicer*.AppImage" in globs


def test_paths_do_not_depend_on_the_computer_running_them(monkeypatch):
    """The answers for each OS are the same when this runs on Windows (os.path = ntpath)."""
    import ntpath
    monkeypatch.setattr(slicers, "SYSTEM_ROOTS", REAL_ROOTS)
    monkeypatch.setattr(os, "path", ntpath)
    test_config_paths_per_os()
    _detect_on_mac_and_linux()
    test_detect_on_windows()
    assert slicers.import_command("/Applications/OrcaSlicer.app", "m.stl", "o.3mf", {}, "darwin")[0] == "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer"


def test_choose_prefers_the_manual_path_then_the_projects_flavor():
    found = [{"flavor": "orca", "label": "OrcaSlicer", "path": "/o"}, {"flavor": "snapmaker", "label": "Snapmaker Orca", "path": "/s"}]
    assert slicers.choose({"slicer": {"path": "/mine"}}, detected=found)["path"] == "/mine"
    assert slicers.choose({}, {"flavor": "snapmaker"}, detected=found)["path"] == "/s"
    assert slicers.choose({}, {"flavor": "bambu"}, detected=found)["path"] == "/o"
    assert slicers.choose({}, detected=[]) is None


def test_launch_and_import_commands():
    assert slicers.launch_command("C:\\S\\snapmaker-orca.exe", ["x.3mf"], "win32") == ["C:\\S\\snapmaker-orca.exe", "x.3mf"]
    assert slicers.launch_command("/Applications/OrcaSlicer.app", ["x.3mf"], "darwin") == ["open", "-a", "/Applications/OrcaSlicer.app", "x.3mf"]
    assert slicers.launch_command("flatpak:io.x", ["x.3mf"], "linux") == ["flatpak", "run", "io.x", "x.3mf"]
    argv = slicers.import_command("/Applications/OrcaSlicer.app", "m.stl", "o.3mf",
                                  {"machine": "m.json", "process": "p.json", "filaments": ["a.json", "b.json"]}, "darwin")
    assert argv == ["/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer", "--arrange", "1", "--load-settings", "m.json;p.json",
                    "--load-filaments", "a.json;b.json", "--export-3mf", "o.3mf", "m.stl"]


def test_import_model_reports_a_silent_failure(tmp_path):
    out = str(tmp_path / "o.3mf")

    def ok(argv, **kw):
        project(argv[argv.index("--export-3mf") + 1])
        return subprocess.CompletedProcess(argv, 0, "", "")
    assert slicers.import_model("orca-slicer", "m.stl", out, {"machine": "m.json"}, run=ok) == out
    with pytest.raises(slicers.ImportFailed, match="finished without writing a project"):
        slicers.import_model("orca-slicer", "m.stl", out, {}, run=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "busy", ""))


# ---- Flight, Apply and library reuse ------------------------------------------------------------
def test_flight_apply_then_reuse_without_ai(env):
    c = config.load(env.cfg)
    before = sha(env.src)
    f = engine.analyze(env.src, c, cfg_path=env.cfg)
    assert len(env.calls) == 1 and env.calls[0][1] == KEY
    by = {r["key"]: r for r in f["result"]["rows"]}
    assert by["brim_width"]["status"] == "apply" and by["fuzzy_skin"]["status"] == "advice"
    assert f["flavor"] == "orca" and f["source_kind"] == "ai" and f["repeat"] is None
    saved = engine.apply(f, c)
    assert os.path.dirname(saved["path"]) == env.lib
    assert os.path.basename(saved["path"]) == "Ball - Snapmaker U1 (0.4 nozzle).3mf"
    assert sha(env.src) == before                                  # the original is never touched
    got = json.loads(members(saved["path"])["Metadata/project_settings.config"])
    assert got["brim_width"] == "8" and "brim_width" in got["different_settings_to_system"][0]
    rec = A.list_library(env.lib)[0]
    assert rec["made_by"] == "companion" and rec["fingerprint"] == f["fp"]["fp"] and rec["original"] == env.src
    assert {x["key"] for x in rec["changed"]} == {"brim_width", "outer_wall_speed", "nozzle_temperature"}
    # The same model again, even under another name and moved on the bed: no AI call.
    moved = [(x + 30, y - 10, z) for x, y, z in V]
    again = project(env.tmp / "models" / "Ball copy.3mf", verts=moved)
    f2 = engine.analyze(again, c, cfg_path=env.cfg)
    assert len(env.calls) == 1
    assert f2["source_kind"] == "library" and f2["repeat"]["file"] == rec["file"]
    # Asked for a fresh answer: the AI is called again.
    engine.analyze(again, c, fresh=True, cfg_path=env.cfg)
    assert len(env.calls) == 2


def test_same_file_twice_uses_the_answer_cache(env):
    c = config.load(env.cfg)
    engine.analyze(env.src, c, cfg_path=env.cfg)
    f = engine.analyze(env.src, c, cfg_path=env.cfg)
    assert len(env.calls) == 1 and f["source_kind"] == "cache"


def test_flying_a_library_copy_again_replaces_that_copy(env):
    c = config.load(env.cfg)
    saved = engine.apply(engine.analyze(env.src, c, cfg_path=env.cfg), c, ["brim_width"])
    f = engine.analyze(saved["path"], c, cfg_path=env.cfg)
    assert f["repeat"]["is_copy"]
    keys = [r["key"] for r in engine.applicable(f)]
    assert "brim_width" not in keys and "outer_wall_speed" in keys
    again = engine.apply(f, c)
    assert again["path"] == saved["path"]
    assert len([n for n in os.listdir(env.lib) if n.endswith(".3mf")]) == 1
    got = json.loads(members(saved["path"])["Metadata/project_settings.config"])
    assert got["brim_width"] == "8" and got["outer_wall_speed"] == ["120"]


def test_flavor_rules_block_rows_on_the_sheet(env):
    c = config.load(env.cfg)
    c["slicer"] = {"flavor": "bambu"}
    sug = json.loads(json.dumps(SUG))
    sug["settings"].append({"key": "sparse_infill_pattern", "value": "crosshatch", "set": "crosshatch", "why": "x"})
    A_ask = A.ask_for_suggestion
    try:
        A.ask_for_suggestion = lambda *a, **k: {"suggestion": sug, "model": "m", "cost": None}
        f = engine.analyze(env.src, c, fresh=True, cfg_path=env.cfg)
    finally:
        A.ask_for_suggestion = A_ask
    r = next(x for x in f["result"]["rows"] if x["key"] == "sparse_infill_pattern")
    assert r["status"] == "blocked" and "Bambu Studio" in r["reason"]


def test_errors_are_readable(env, tmp_path):
    c = config.load(env.cfg)
    with pytest.raises(engine.FlightError, match="API key"):
        engine.analyze(env.src, {"libraryDir": env.lib}, fresh=True, cfg_path=env.cfg, env={})
    stl = tmp_path / "m.stl"
    stl.write_text("solid x")
    with pytest.raises(engine.FlightError, match="presets"):
        engine.analyze(str(stl), c, cfg_path=env.cfg)
    bare = project(tmp_path / "bare.3mf", ps={})
    with pytest.raises(engine.FlightError, match="no slicer settings"):
        engine.analyze(bare, c, cfg_path=env.cfg)
    f = engine.analyze(env.src, c, cfg_path=env.cfg)
    with pytest.raises(engine.FlightError, match="Not on the sheet"):
        engine.apply(f, c, ["wall_loops"])


# ---- settings file ------------------------------------------------------------------------------
def test_config_paths_per_os():
    assert config.config_dir({"APPDATA": "C:\\Users\\Maker\\AppData\\Roaming"}, "win32", "C:\\Users\\Maker") == "C:\\Users\\Maker\\AppData\\Roaming\\Aviator"
    assert config.config_dir({}, "win32", "C:\\Users\\Maker") == "C:\\Users\\Maker\\AppData\\Roaming\\Aviator"
    assert config.config_path({}, "win32", "C:\\Users\\Maker") == "C:\\Users\\Maker\\AppData\\Roaming\\Aviator\\companion.json"
    assert config.config_path({}, "linux", "/home/d") == "/home/d/.config/aviator/companion.json"
    assert config.config_dir({}, "darwin", "/Users/maker") == "/Users/maker/Library/Application Support/Aviator"
    assert config.config_dir({}, "linux", "/home/d") == "/home/d/.config/aviator"
    assert config.config_path({"AVIATOR_COMPANION_CONFIG": "/x.json"}) == "/x.json"


def test_config_edits_share_the_plugins_checks(env):
    c = {}
    config.set_value(c, "provider", "gemini")
    config.set_value(c, "model", "gemini-3.5-flash-lite")
    assert A.model_for(c, "gemini") == "gemini-3.5-flash-lite"
    config.set_value(c, "preset", "farm")
    assert A.rules_for_config(c)["infill"] is not None and c["flexiDesigners"]
    config.set_value(c, "house.infill", "20")
    assert c["house"]["infill"] == "20"
    with pytest.raises(ValueError):
        config.set_value(c, "library", "relative/folder")
    with pytest.raises(ValueError):
        config.set_key(c, "anthropic", "not-a-key")
    config.set_key(c, "openai", "sk-" + "o" * 30)
    assert A.key_for(c, "openai", {})[1] == "saved"
    if os.name == "posix":
        p = config.save(c, os.path.join(str(env.tmp), "c.json"))
        assert oct(os.stat(p).st_mode & 0o777) == "0o600"


# ---- command line -------------------------------------------------------------------------------
def run(env, capsys, *argv, stdin=None, monkeypatch=None):
    code = cli.main(["--config", env.cfg, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_analyze_apply_library_open(env, capsys):
    code, out, _ = run(env, capsys, "analyze", env.src)
    assert code == 0 and "[brim_width] Brim width: 0 -> 8" in out and "Set by hand:" in out
    code, out, _ = run(env, capsys, "apply", env.src, "--only", "brim_width")
    assert code == 0 and "Saved 1 change(s)" in out and "original file was not changed" in out
    assert len(env.calls) == 1                                      # apply reused analyze's answer
    code, out, _ = run(env, capsys, "library")
    assert "Ball - Snapmaker U1 (0.4 nozzle).3mf" in out
    code, out, _ = run(env, capsys, "library", "--json")
    assert json.loads(out)[0]["changed"] == 1
    env.c["slicer"] = {"path": sys.executable, "flavor": "snapmaker"}
    config.save(env.c, env.cfg)
    code, out, _ = run(env, capsys, "open", "Ball")
    assert code == 0 and env.opened[-1] == (sys.executable, os.path.join(env.lib, "Ball - Snapmaker U1 (0.4 nozzle).3mf"))


def test_cli_fly_with_yes_applies_and_opens(env, capsys):
    env.c["slicer"] = {"path": sys.executable}
    config.save(env.c, env.cfg)
    code, out, _ = run(env, capsys, "fly", env.src, "--yes")
    assert code == 0 and "Saved 3 change(s)" in out and env.opened
    code, out, _ = run(env, capsys, "analyze", env.src, "--json")
    j = json.loads(out)
    assert j["source_kind"] == "library" and j["repeat"]["file"].startswith("Ball")


def test_cli_config_never_prints_a_key(env, capsys):
    code, out, _ = run(env, capsys, "config", "set-key", "openai", "sk-" + "s" * 30)
    assert code == 0 and "unencrypted" in out
    code, out, _ = run(env, capsys, "config", "show")
    assert KEY not in out and "s" * 30 not in out and "…kkkk" in out
    code, _, err = run(env, capsys, "config", "set", "provider", "nobody")
    assert code == 1 and "provider must be one of" in err


def test_cli_reports_errors_without_a_traceback(env, capsys):
    code, _, err = run(env, capsys, "analyze", str(env.tmp / "missing.3mf"))
    assert code == 1 and err.startswith("aviator-companion: ")


# ---- the package ---------------------------------------------------------------------------------
def test_build_makes_a_runnable_companion(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import build
    files = build.build(str(tmp_path), companion=True)
    pyz = files[-1]
    assert os.path.basename(pyz) == "aviator-companion.pyz"
    with zipfile.ZipFile(pyz) as z:
        names = set(z.namelist())
        assert z.read("aviator.py") == open(os.path.join(ROOT, "aviator.py"), "rb").read()   # the plugin file itself
    assert {"__main__.py", "aviator.py", "aviator_companion/cli.py", "aviator_companion/engine.py"} <= names
    r = subprocess.run([sys.executable, pyz, "--version"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == f"Aviator companion {A.PLUGIN_VERSION}"
    cfg = str(tmp_path / "c.json")
    r = subprocess.run([sys.executable, pyz, "--config", cfg, "library"], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "HOME": str(tmp_path)})
    assert r.returncode == 0 and "Library:" in r.stdout


def test_window_builds_and_shows_a_sheet(env):
    tk = pytest.importorskip("tkinter")
    from aviator_companion import gui
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        app = gui.App(root, env.cfg)
        app.show(engine.analyze(env.src, config.load(env.cfg), cfg_path=env.cfg))
        assert app.ticked == {"brim_width", "outer_wall_speed", "nozzle_temperature"}
        app.ticked.discard("nozzle_temperature")
        app.apply()
        assert "Saved 2 change(s)" in app.status.get()
        app.settings()
        app.library()
        root.update()
    finally:
        root.destroy()


# ---- the slicer's command line: crashes, logs, versions, fallback --------------------------------
from test_presets import slicer, U1  # noqa: E402,F401  (fixture: a Snapmaker Orca data folder)


@pytest.mark.parametrize("code,plat,want", [
    (-11, "linux", True), (139, "linux", True), (-6, "darwin", True), (1, "linux", False), (0, "linux", False),
    (0xC0000005, "win32", True), (-1073741819, "win32", True), (0xC0000409, "win32", True), (1, "win32", False), (255, "win32", False)])
def test_crash_is_told_apart_from_an_error(code, plat, want):
    assert slicers.is_crash(code, plat) is want


def fake_cli(code, log="", stdout="", stderr="", write=False, seen=None):
    def run(argv, **kw):
        cwd = kw["cwd"]
        if seen is not None:
            seen.append({"argv": argv, "cwd": cwd})
        if log:
            with open(os.path.join(cwd, "00000.log"), "w") as f:
                f.write(log)
        if write:
            project(argv[argv.index("--export-3mf") + 1])
        return subprocess.CompletedProcess(argv, code, stdout, stderr)
    return run


def test_the_slicer_runs_in_a_temporary_folder_and_its_log_reason_is_shown(tmp_path, monkeypatch):
    mine = tmp_path / "my folder"
    mine.mkdir()
    monkeypatch.chdir(mine)
    seen = []
    log = "run: process not compatible with printer.\nSlic3r::CLI::run found error, exit\n"
    with pytest.raises(slicers.ImportFailed) as e:
        slicers.import_model("C:\\OrcaSlicer\\orca-slicer.exe", "m.stl", str(tmp_path / "o.3mf"), {}, run=fake_cli(1, log, seen=seen))
    assert e.value.kind == "error"
    assert "orca-slicer.exe could not make a project" in str(e.value)
    assert "not made for this printer" in str(e.value) and "process not compatible with printer" in str(e.value)
    assert "found error, exit" not in str(e.value) and "close" not in str(e.value).lower()
    assert seen[0]["cwd"] != str(mine) and not os.path.exists(seen[0]["cwd"])   # its own folder, removed after
    assert os.listdir(mine) == []                                                 # no 00000.log left with the user


def test_unrecognized_failures_show_the_slicers_last_words(tmp_path):
    with pytest.raises(slicers.ImportFailed, match="exit code 3.*\nThe slicer said: something odd"):
        slicers.import_model("orca-slicer", "m.stl", str(tmp_path / "o.3mf"), {}, run=fake_cli(3, "something odd\nSlic3r::CLI::run found error, exit"))


def test_a_file_from_a_newer_slicer_is_explained(tmp_path):
    log = "Version Check: File Version 2.7.1.62 not supported by current cli version 2.4.2\n"
    with pytest.raises(slicers.ImportFailed) as e:
        slicers.import_model("orca-slicer", "m.3mf", str(tmp_path / "o.3mf"), {}, run=fake_cli(1, log))
    assert e.value.kind == "version"
    assert "newer slicer (file version 2.7.1.62)" in str(e.value) and "(2.4.2)" in str(e.value) and "Update the slicer" in str(e.value)
    kind, msg, _ = slicers.failure_reason(log)
    assert kind == "version"


def test_a_crash_never_says_close_the_slicer(tmp_path):
    out = str(tmp_path / "o.3mf")
    with pytest.raises(slicers.ImportFailed) as e:
        slicers.import_model("snapmaker-orca", "m.stl", out, {}, run=fake_cli(-11, write=True), platform="linux")
    assert e.value.kind == "crash" and "crashed" in str(e.value) and "close" not in str(e.value).lower()
    assert not os.path.exists(out)                      # a half-written project is removed
    with pytest.raises(slicers.ImportFailed) as e:
        slicers.import_model("snapmaker-orca.exe", "m.stl", out, {}, run=fake_cli(0xC0000005), platform="win32")
    assert e.value.kind == "crash" and "0xc0000005" in str(e.value)


def _stl(tmp_path):
    p = tmp_path / "part.stl"
    p.write_text("solid part\nendsolid part\n")
    return str(p)


def _snap(slicer):
    """The fixture's Snapmaker Orca program: its shipped profiles sit in resources/profiles beside it."""
    return os.path.join(os.path.dirname(os.path.dirname(slicer.res)), "snapmaker-orca")


def _stl_config(env, slicer):
    c = config.load(env.cfg)
    c["slicer"] = {"path": _snap(slicer), "flavor": "snapmaker"}
    c["presets"] = {"machine": slicer.machine, "process": "My fine", "filaments": ["My PLA"]}
    return c


def test_stl_import_hands_over_complete_presets(env, slicer, monkeypatch, tmp_path):
    seen = []

    def fake_import(exe, model, out, files, **kw):
        seen.append({k: (json.load(open(v)) if isinstance(v, str) else [json.load(open(x)) for x in v]) for k, v in files.items() if v})
        project(out)
        return out
    monkeypatch.setattr(slicers, "import_model", fake_import)
    f = engine.analyze(_stl(tmp_path), _stl_config(env, slicer), cfg_path=env.cfg)
    m, p, fil = seen[0]["machine"], seen[0]["process"], seen[0]["filaments"][0]
    assert m["type"] == "machine" and m["inherits"] == U1 and m["printable_height"] == "265" and m["gcode_flavor"] == "klipper"
    assert p["type"] == "process" and p["compatible_printers"] == [U1] and p["layer_height"] == "0.12"
    assert fil["type"] == "filament" and fil["nozzle_temperature"] == ["215"]
    assert f["flavor"] == "snapmaker" and f["name"] == "part"


def _crash_then(other_ps, env, slicer, monkeypatch, tmp_path):
    calls = []

    def fake_import(exe, model, out, files, **kw):
        calls.append(exe)
        if exe == _snap(slicer):
            raise slicers.ImportFailed("crash", "snapmaker-orca's command line crashed (exit code -0xb) while making a project from the model.")
        flat = {k: (json.load(open(v)) if isinstance(v, str) else [json.load(open(x)) for x in v]) for k, v in files.items() if v}
        project(out, ps=other_ps(flat))
        return out
    monkeypatch.setattr(slicers, "import_model", fake_import)
    monkeypatch.setattr(slicers, "detect", lambda *a, **k: [{"flavor": "snapmaker", "label": "Snapmaker Orca", "path": _snap(slicer)},
                                                            {"flavor": "orca", "label": "OrcaSlicer", "path": "/opt/orca-slicer"}])
    return calls


def _everything(flat):
    ps = {}
    for part in [flat["machine"], flat["process"]] + flat["filaments"]:
        for k, v in part.items():
            ps.setdefault(k, v)
    ps.update({"printer_settings_id": "My U1", "filament_settings_id": ["My PLA"], "filament_type": ["PLA"]})
    return ps


def test_crash_falls_back_to_another_slicer_only_when_nothing_is_lost(env, slicer, monkeypatch, tmp_path):
    calls = _crash_then(_everything, env, slicer, monkeypatch, tmp_path)
    f = engine.analyze(_stl(tmp_path), _stl_config(env, slicer), cfg_path=env.cfg)
    assert calls == [_snap(slicer), "/opt/orca-slicer"]
    assert "crashed, so OrcaSlicer made the project" in f["made"]["note"]
    assert f["flavor"] == "snapmaker" and f["origin"]["flavor"] == "snapmaker"   # still opens in Snapmaker Orca
    assert "OrcaSlicer made the project" in "\n".join(cli.sheet_lines(f))


def test_crash_with_a_lossy_fallback_says_save_a_project(env, slicer, monkeypatch, tmp_path):
    def drops(flat):
        ps = _everything(flat)
        del ps["gcode_flavor"]
        return ps
    _crash_then(drops, env, slicer, monkeypatch, tmp_path)
    with pytest.raises(engine.FlightError) as e:
        engine.analyze(_stl(tmp_path), _stl_config(env, slicer), cfg_path=env.cfg)
    msg = str(e.value)
    assert "crashed" in msg and "fault in the slicer" in msg and "would have dropped 1 of your settings" in msg
    assert "save it as a project" in msg and "Snapmaker Orca" in msg and "close" not in msg.lower()
    assert not [n for n in os.listdir(config.work_dir(env.cfg)) if n.endswith(".3mf")]   # the lossy project is not kept


def test_crash_with_no_other_slicer_says_save_a_project(env, slicer, monkeypatch, tmp_path):
    _crash_then(_everything, env, slicer, monkeypatch, tmp_path)
    monkeypatch.setattr(slicers, "detect", lambda *a, **k: [{"flavor": "snapmaker", "label": "Snapmaker Orca", "path": _snap(slicer)}])
    with pytest.raises(engine.FlightError, match="Open part.stl in Snapmaker Orca, save it as a project"):
        engine.analyze(_stl(tmp_path), _stl_config(env, slicer), cfg_path=env.cfg)


def test_a_normal_refusal_is_not_retried_elsewhere(env, slicer, monkeypatch, tmp_path):
    calls = _crash_then(_everything, env, slicer, monkeypatch, tmp_path)

    def refuse(exe, model, out, files, **kw):
        calls.append(exe)
        raise slicers.ImportFailed("error", "snapmaker-orca could not make a project from the model: The slicer could not read the model file.")
    monkeypatch.setattr(slicers, "import_model", refuse)
    with pytest.raises(engine.FlightError, match="could not read the model file"):
        engine.analyze(_stl(tmp_path), _stl_config(env, slicer), cfg_path=env.cfg)
    assert calls == [_snap(slicer)]


def test_preset_problems_reach_the_user_readably(env, slicer, tmp_path):
    c = _stl_config(env, slicer)
    c["presets"]["process"] = "No such process"
    with pytest.raises(engine.FlightError, match="No process preset named 'No such process'"):
        engine.analyze(_stl(tmp_path), c, cfg_path=env.cfg)


# ---- 0.6.2: Windows exit codes, same program, open slicers, isolation ---------------------------
@pytest.mark.parametrize("code,want", [
    (0xFFFFFFE8, False),   # -24: file version not supported (seen in testing)
    (0xFFFFFFEF, False),   # -17: process not compatible
    (-24, False), (-17, False), (1, False),
    (0xC0000005, True),    # access violation (Snapmaker Orca 2.4.2's import crash)
    (0xC0000409, True), (0x80000003, True), (-1073741819, True)])
def test_windows_exit_codes(code, want):
    assert slicers.is_crash(code, "win32") is want


def test_signed_exit_codes():
    assert slicers.signed_code(0xFFFFFFE8, "win32") == -24
    assert slicers.signed_code(0xFFFFFFEF, "win32") == -17
    assert slicers.signed_code(1, "win32") == 1
    assert slicers.signed_code(232, "linux") == -24      # exit(-24) on POSIX
    assert slicers.signed_code(139, "linux") == 139      # a crash stays what it is


def test_windows_version_refusal_is_explained_not_retried(tmp_path):
    out = str(tmp_path / "o.3mf")
    log = "Version Check: File Version 2.7.1.62 not supported by current cli version 2.4.2\n"
    with pytest.raises(slicers.ImportFailed) as e:   # with the log line
        slicers.import_model("C:\\OrcaSlicer\\orca-slicer.exe", "m.3mf", out, {}, run=fake_cli(0xFFFFFFE8, log), platform="win32")
    assert e.value.kind == "version" and "2.7.1.62" in str(e.value)
    with pytest.raises(slicers.ImportFailed) as e:   # with only the exit code
        slicers.import_model("C:\\OrcaSlicer\\orca-slicer.exe", "m.3mf", out, {}, run=fake_cli(0xFFFFFFE8), platform="win32")
    assert e.value.kind == "version" and "newer slicer" in str(e.value)
    with pytest.raises(slicers.ImportFailed) as e:
        slicers.import_model("C:\\OrcaSlicer\\orca-slicer.exe", "m.stl", out, {}, run=fake_cli(0xFFFFFFEF), platform="win32")
    assert e.value.kind == "error" and "not made for this printer" in str(e.value) and "crash" not in str(e.value)
    with pytest.raises(slicers.ImportFailed) as e:
        slicers.import_model("C:\\S\\snapmaker-orca.exe", "m.stl", out, {}, run=fake_cli(0xC0000005), platform="win32")
    assert e.value.kind == "crash" and "save your work" in str(e.value)


def test_same_program_ignores_case_and_slashes_on_windows(monkeypatch):
    monkeypatch.setattr(slicers, "SYSTEM_ROOTS", REAL_ROOTS)
    a = "C:/Program Files/Snapmaker_Orca/snapmaker-orca.exe"
    assert slicers.same_program(a, "C:\\Program Files\\Snapmaker_Orca\\snapmaker-orca.exe")
    assert slicers.same_program(a, "c:\\program files\\snapmaker_orca\\Snapmaker-Orca.exe")
    assert slicers.same_program(a, "C:\\Program Files\\Snapmaker_Orca\\..\\Snapmaker_Orca\\snapmaker-orca.exe")
    assert not slicers.same_program(a, "C:\\Program Files\\OrcaSlicer\\orca-slicer.exe")
    assert not slicers.same_program("/opt/Orca", "/opt/orca")              # POSIX names are case-sensitive
    assert slicers.same_program("/opt/orca/", "/opt/orca")
    assert slicers.same_program("flatpak:io.x", "flatpak:io.x") and not slicers.same_program("flatpak:io.x", "/io.x")
    found = slicers.detect(env={"ProgramFiles": "C:\\Program Files", "ProgramW6432": "c:\\program files"}, platform="win32",
                           exists=lambda p: p.lower().endswith("snapmaker-orca.exe"))
    assert len(found) == 1                                                  # listed once, not once per spelling


def _flat_stub(monkeypatch):
    from aviator_companion import presets as P
    monkeypatch.setattr(P, "flatten_set", lambda presets, index: {"machine": {"type": "machine", "name": "M", "from": "User", "gcode_flavor": "klipper"},
                                                                  "process": None, "filaments": [], "printer_system_name": "M"})


def test_fallback_never_retries_the_same_slicer_spelled_differently(env, monkeypatch, tmp_path):
    _flat_stub(monkeypatch)
    snap = "C:\\Program Files\\Snapmaker_Orca\\snapmaker-orca.exe"
    calls = []

    def fake_import(exe, model, out, files, **kw):
        calls.append(exe)
        if slicers.same_program(exe, snap):
            raise slicers.ImportFailed("crash", "snapmaker-orca.exe's command line crashed.")
        project(out, ps={"gcode_flavor": "klipper"})
        return out
    monkeypatch.setattr(slicers, "import_model", fake_import)
    monkeypatch.setattr(slicers, "detect", lambda *a, **k: [{"flavor": "snapmaker", "label": "Snapmaker Orca", "path": "C:/Program Files/Snapmaker_Orca/snapmaker-orca.exe"},
                                                            {"flavor": "orca", "label": "OrcaSlicer", "path": "C:/Program Files/OrcaSlicer/orca-slicer.exe"}])
    c = config.load(env.cfg)
    c["slicer"] = {"path": snap, "flavor": "snapmaker"}
    c["presets"] = {"machine": "M"}
    src, made = engine.prepare(_stl(tmp_path), c, env.cfg)
    assert calls == [snap, "C:/Program Files/OrcaSlicer/orca-slicer.exe"]
    assert "OrcaSlicer made the project" in made["note"]


def test_an_open_slicer_is_not_run_without_asking(env, monkeypatch, tmp_path):
    _flat_stub(monkeypatch)
    calls, asked = [], []

    def fake_import(exe, model, out, files, **kw):
        calls.append(exe)
        project(out)
        return out
    monkeypatch.setattr(slicers, "import_model", fake_import)
    monkeypatch.setattr(slicers, "running", lambda exe, *a, **k: "snap" in exe)
    c = config.load(env.cfg)
    c["slicer"] = {"path": "/opt/snapmaker-orca", "flavor": "snapmaker"}
    c["presets"] = {"machine": "M"}
    with pytest.raises(engine.FlightError, match="Snapmaker Orca is open.*Save your work in Snapmaker Orca first"):
        engine.prepare(_stl(tmp_path), c, env.cfg)                       # nobody to ask: stop
    assert calls == []
    with pytest.raises(engine.FlightError, match="is open"):
        engine.prepare(_stl(tmp_path), c, env.cfg, confirm=lambda m: asked.append(m) or False)
    assert calls == [] and "closed a few minutes after" in asked[0]
    engine.prepare(_stl(tmp_path), c, env.cfg, confirm=lambda m: True)
    assert calls == ["/opt/snapmaker-orca"]


def test_an_open_fallback_slicer_is_skipped_unless_allowed(env, monkeypatch, tmp_path):
    _flat_stub(monkeypatch)
    calls = []

    def fake_import(exe, model, out, files, **kw):
        calls.append(exe)
        if exe == "/opt/snapmaker-orca":
            raise slicers.ImportFailed("crash", "snapmaker-orca's command line crashed.")
        project(out, ps={"gcode_flavor": "klipper"})
        return out
    monkeypatch.setattr(slicers, "import_model", fake_import)
    monkeypatch.setattr(slicers, "running", lambda exe, *a, **k: exe == "/opt/orca-slicer")
    monkeypatch.setattr(slicers, "detect", lambda *a, **k: [{"flavor": "orca", "label": "OrcaSlicer", "path": "/opt/orca-slicer"}])
    c = config.load(env.cfg)
    c["slicer"] = {"path": "/opt/snapmaker-orca", "flavor": "snapmaker"}
    c["presets"] = {"machine": "M"}
    with pytest.raises(engine.FlightError, match=r"OrcaSlicer \(skipped: it is open\)"):
        engine.prepare(_stl(tmp_path), c, env.cfg, confirm=lambda m: False)
    assert calls == ["/opt/snapmaker-orca"]


def test_cli_stops_with_the_warning_when_the_slicer_is_open(env, capsys, monkeypatch, tmp_path):
    _flat_stub(monkeypatch)
    monkeypatch.setattr(slicers, "running", lambda *a, **k: True)
    monkeypatch.setattr(slicers, "import_model", lambda exe, model, out, files, **kw: project(out))
    env.c["slicer"] = {"path": "/opt/snapmaker-orca", "flavor": "snapmaker"}
    env.c["presets"] = {"machine": "M"}
    config.save(env.c, env.cfg)
    stl = _stl(tmp_path)
    code, out, err = run(env, capsys, "analyze", stl)
    assert code == 1 and "Snapmaker Orca is open" in err and "Save your work" in err
    code, out, err = run(env, capsys, "analyze", stl, "--yes")
    assert code == 0 and "Snapmaker Orca is open" in err                   # still shown, then it goes on


def test_running_on_each_platform(tmp_path):
    def tasklist(rows):
        return lambda argv, **kw: subprocess.CompletedProcess(argv, 0, rows, "")
    yes = '"snapmaker-orca.exe","4321","Console","1","312,000 K"\n'
    no = "INFO: No tasks are running which match the specified criteria.\n"
    exe = "C:\\Program Files\\Snapmaker_Orca\\snapmaker-orca.exe"
    assert REAL_RUNNING(exe, "win32", run=tasklist(yes)) is True
    assert REAL_RUNNING(exe, "win32", run=tasklist(no)) is False
    seen = []
    REAL_RUNNING(exe, "win32", run=lambda argv, **kw: seen.append(argv) or subprocess.CompletedProcess(argv, 0, no, ""))
    assert seen[0][:3] == ["tasklist", "/FI", "IMAGENAME eq snapmaker-orca.exe"]
    ps = "/sbin/launchd\n/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer\n"
    assert REAL_RUNNING("/Applications/OrcaSlicer.app", "darwin", run=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, ps, "")) is True
    assert REAL_RUNNING("/Applications/BambuStudio.app", "darwin", run=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, ps, "")) is False
    proc = tmp_path / "proc"
    (proc / "12").mkdir(parents=True)
    (proc / "12" / "cmdline").write_bytes(b"/usr/bin/orca-slicer\0--some\0")
    (proc / "self").mkdir()
    assert REAL_RUNNING("/usr/bin/orca-slicer", "linux", proc=str(proc)) is True
    assert REAL_RUNNING("/usr/bin/bambu-studio", "linux", proc=str(proc)) is False
    assert REAL_RUNNING("/usr/bin/orca-slicer", "linux", proc=str(tmp_path / "none")) is None
    assert REAL_RUNNING(exe, "win32", run=lambda *a, **k: (_ for _ in ()).throw(OSError("no tasklist"))) is None


def test_tests_never_see_this_computer(tmp_path):
    """conftest's isolation holds: no installed slicer, no real profile folder."""
    assert slicers.detect() == []
    assert slicers.running("/usr/bin/anything") is False
    for d in config.config_dir(), os.path.expanduser("~"), os.environ["APPDATA"]:
        assert "computer" in d                                             # conftest's temporary folder
    idx = engine.preset_index({"slicer": {"flavor": "snapmaker"}}, {"path": "/nowhere/snapmaker-orca", "flavor": "snapmaker"}, {})
    assert idx.roots == []                                                 # the real %APPDATA%\Snapmaker_Orca is never read

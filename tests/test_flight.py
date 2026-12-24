"""The Flight flow end to end against a fake orca module: library reuse without an AI call,
the optimized copy and its record after Apply, repeat detection on load, and the script action.

Nothing here runs inside OrcaSlicer; it pins the plugin's own wiring between the UI thread,
the worker and the library. Run with  python3 -m pytest tests
"""
import importlib.util, io, json, os, shutil, sys, types, zipfile
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_geometry import _object, _sphere

SRC = os.path.join(os.path.dirname(HERE), "aviator.py")
V, T = _sphere(0, 0, 20, 20, 24, 12)
PS = {"printer_settings_id": "Generic Tool Changer (0.4 nozzle)", "print_settings_id": "0.20mm Standard",
      "filament_settings_id": ["PLA A"], "filament_type": ["PLA"], "brim_width": "0", "brim_type": "no_brim"}
SUG = {"summary": "Tall ball", "settings": [{"key": "brim_width", "label": "Brim width", "value": "8 mm", "set": "8", "from": "0", "why": "small base"}],
       "structural": {"is": False, "why": None}, "watch": [], "orientation": None}


def project_bytes(ps=PS, verts=V):
    xml = ('<?xml version="1.0"?><model unit="millimeter"><resources>' + _object(1, verts, T) +
           '</resources><build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 100 100 0"/></build></model>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("3D/3dmodel.model", xml)
        z.writestr("Metadata/project_settings.config", json.dumps(ps))
        z.writestr("Metadata/model_settings.config", '<config><object id="1"><metadata key="name" value="Ball"/></object></config>')
    return buf.getvalue()


class FakeOrca:
    """Just enough of the orca module for the capability to run its handlers."""

    def __init__(self, storage):
        self.registered, self.permissions, self.exports, self.tx_log = [], {}, [], []
        self.project = {"bytes": project_bytes(), "path": "/models/Ball.3mf"}
        fake = self

        class Base:
            def __init__(self):
                self._fake_cfg = "{}"

            def get_config(self):
                return self._fake_cfg

            def save_config(self, s):
                self._fake_cfg = s
                return True

        class Result:
            @staticmethod
            def success(msg=""):
                return ("success", msg)

            @staticmethod
            def failure(kind, msg=""):
                return ("failure", msg)

        class Plater:
            def project_path(self):
                return fake.project["path"]

            def export_3mf_copy(self, path):
                fake.exports.append(path)
                with open(path, "wb") as f:
                    f.write(fake.project["bytes"])

        class Model:
            def object_count(self):
                return 1

            def current_plate_index(self):
                return 0

        class Tx:
            def __init__(self, target):
                self.target, self.staged = target, []

            def set(self, k, v):
                self.staged.append((k, v))

            def commit(self):
                fake.tx_log.append((self.target, list(self.staged)))

        class Bundle:
            class printers:
                @staticmethod
                def preset_names():
                    return ["Generic Tool Changer (0.4 nozzle)"]

                @staticmethod
                def selected_preset_name():
                    return "Generic Tool Changer (0.4 nozzle)"

            class prints:
                @staticmethod
                def preset_names():
                    return ["0.20mm Standard"]

            @staticmethod
            def current_filament_presets():
                return []

        ev = types.SimpleNamespace(**{n: n for n in ("ProjectOpened", "ObjectAdded", "ObjectChanged", "PlateSelected", "NewProject", "ProjectClosed")})
        self.module = types.SimpleNamespace(
            script=types.SimpleNamespace(ScriptPluginCapabilityBase=Base),
            base=object, plugin=lambda cls: cls,
            register_capability=lambda cls: fake.registered.append(cls),
            request_permissions=lambda **kw: fake.permissions.update(kw),
            ExecutionResult=Result, PluginResult=types.SimpleNamespace(RecoverableError="recoverable"),
            LifecycleEvent=ev,
            host=types.SimpleNamespace(
                plater=lambda: Plater(), model=lambda: Model(), preset_bundle=lambda: Bundle,
                plugin=types.SimpleNamespace(storage=lambda: storage),
                preset=types.SimpleNamespace(process=types.SimpleNamespace(begin_update=lambda name="": Tx("process")),
                                             filament=types.SimpleNamespace(begin_update=lambda slot, name="": Tx(f"filament{slot}")))))


class Panel:
    def __init__(self):
        self.sent = []

    def is_open(self):
        return True

    def show(self):
        pass

    def post(self, data):
        self.sent.append(data)


@pytest.fixture
def env(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    storage.mkdir()
    fake = FakeOrca(str(storage))
    monkeypatch.setitem(sys.modules, "orca", fake.module)
    spec = importlib.util.spec_from_file_location("aviator_under_test", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.AviatorPlugin().register_capabilities()
    adv = mod.Aviator()
    adv.on_load()
    lib = str(tmp_path / "Library")
    adv.save_config(json.dumps({"provider": "anthropic", "keys": {"anthropic": "sk-ant-" + "x" * 30}, "libraryDir": lib}))
    import queue
    q = queue.Queue()
    adv._setup(q)
    adv.panel = Panel()
    calls = []

    def fake_ask(prov, key, model, req, base=None):
        calls.append(model)
        return {"suggestion": json.loads(json.dumps(SUG)), "model": model, "cost": 0.012}

    monkeypatch.setattr(mod, "ask_for_suggestion", fake_ask)
    return types.SimpleNamespace(mod=mod, adv=adv, fake=fake, q=q, lib=lib, calls=calls, panel=adv.panel)


def drain(e):
    """Run what the UI thread queued for the worker, as the worker loop would."""
    while not e.q.empty():
        e.adv._handle(e.q.get())


def page(e, cmd, **extra):
    """The page sends a command: UI-thread handler, then the worker."""
    e.adv._on_message({"cmd": cmd, **extra})
    drain(e)


def answer_posts(e):
    """The page answers the plugin's posts the way PAGE's script does."""
    while True:
        todo = [m for m in e.panel.sent if m.get("type") in ("save_library", "flight") and not m.get("_done")]
        if not todo:
            return
        for m in todo:
            m["_done"] = True
            page(e, "save_library" if m["type"] == "save_library" else "analyze", force=False)


def state(e):
    return [m for m in e.panel.sent if m.get("type") == "state"][-1]


def test_registers_flight_action_and_library_permissions(env):
    names = [c().get_name() for c in env.fake.registered]
    assert names == ["Aviator", "Flight"]
    p = env.fake.permissions
    assert p["network"] == ["https://api.anthropic.com"]
    lib = env.mod.library_dir({})
    assert p["fs_read"] == [lib + "/*"] and p["fs_readwrite"] == [lib + "/*"]
    assert set(p) <= {"network", "fs_read", "fs_readwrite", "threading"}   # OrcaSlicer 2.5.4's keywords
    assert p["threading"] is True        # "Open Aviator when Orca starts" is on by default


def test_flight_asks_then_apply_saves_an_optimized_copy(env):
    page(env, "analyze", force=False)
    assert env.calls == ["claude-sonnet-5-5"]
    s = state(env)
    assert s["result"]["rows"][0]["key"] == "brim_width" and s["result"]["rows"][0]["status"] == "apply"
    assert not s["busy"] and s["stage"] is None
    stages = [m.get("stage") for m in env.panel.sent if m.get("type") == "state"]
    for st in ("read", "measure", "library", "ask", "rules"):
        assert st in stages
    assert not os.path.exists(env.lib)   # nothing saved before Apply

    page(env, "apply", keys=["brim_width"])
    assert env.fake.tx_log == [("process", [("brim_width", "8")])]
    answer_posts(env)
    files = sorted(os.listdir(env.lib))
    assert files == ["Ball - Generic Tool Changer (0.4 nozzle).3mf", "Ball - Generic Tool Changer (0.4 nozzle).aviator.json"]
    rec = json.loads(open(os.path.join(env.lib, files[1]), encoding="utf-8").read())
    assert rec["changed"] == [{"key": "brim_width", "label": "Brim width", "from": "0", "to": "8", "why": "small base"}]
    assert rec["model"] == "claude-sonnet-5-5" and rec["provider"] == "anthropic" and rec["source"] == "ai"
    assert rec["original"] == "/models/Ball.3mf" and rec["fingerprint"]
    s = state(env)
    assert s["saved"]["file"] == files[0] and not s["busy"]
    assert [i["file"] for i in s["library"]["items"]] == [files[0]]
    # the user's own file was never written: every export went to storage or the library
    assert all(p.startswith(env.adv._work) or p.startswith(env.lib) for p in env.fake.exports)


def test_second_flight_reuses_the_library_without_an_ai_call(env):
    page(env, "analyze", force=False)
    page(env, "apply", keys=["brim_width"])
    answer_posts(env)
    env.adv._save_cache([])            # forget the answer cache: only the library can answer now
    env.calls.clear()
    env.fake.project["bytes"] = project_bytes()   # the same model opened again, brim back to 0
    env.fake.project["path"] = "/downloads/ball-again.3mf"
    page(env, "analyze", force=False)
    s = state(env)
    assert env.calls == []
    assert s["result"]["library"]["file"] == "Ball - Generic Tool Changer (0.4 nozzle).3mf"
    assert s["result"]["rows"][0]["status"] == "apply"   # checked against today's project and rules
    # Fly again forces a fresh answer
    page(env, "analyze", force=True)
    assert env.calls == ["claude-sonnet-5-5"]


def test_probe_recognizes_a_repeat_and_the_saved_copy(env):
    page(env, "probe")
    assert state(env)["repeat"] is None
    page(env, "analyze", force=False)
    page(env, "apply", keys=["brim_width"])
    answer_posts(env)
    page(env, "dismiss")
    env.fake.project["path"] = "/downloads/other-name.3mf"
    page(env, "probe")
    r = state(env)["repeat"]
    assert r and not r["is_copy"] and r["same_printer"] and r["reusable"] and r["changed"] == 1
    # opening the saved copy itself
    env.fake.project["path"] = os.path.join(env.lib, "Ball - Generic Tool Changer (0.4 nozzle).3mf")
    page(env, "probe")
    assert state(env)["repeat"]["is_copy"]
    # a different model is not a repeat
    env.fake.project["bytes"] = project_bytes(verts=[(x * 2, y, z) for x, y, z in V])
    env.fake.project["path"] = "/downloads/stretched.3mf"
    page(env, "probe")
    assert state(env)["repeat"] is None


def test_reuse_button_takes_that_copys_answer(env):
    page(env, "analyze", force=False)
    page(env, "apply", keys=["brim_width"])
    answer_posts(env)
    env.calls.clear()
    page(env, "analyze", reuse="Ball - Generic Tool Changer (0.4 nozzle).3mf")
    assert env.calls == [] and state(env)["result"]["library"]


def test_auto_save_off_keeps_the_library_empty(env):
    c = json.loads(env.adv.get_config())
    c["autoSave"] = False
    env.adv.save_config(json.dumps(c))
    page(env, "analyze", force=False)
    page(env, "apply", keys=["brim_width"])
    answer_posts(env)
    assert not os.path.exists(env.lib)
    assert not state(env)["busy"]


def test_save_settings_checks_the_library_folder(env):
    base = {"provider": "anthropic", "key": "", "model": "claude-sonnet-5-5", "house": {}, "flexi": []}
    page(env, "save_settings", **base, libraryDir="not/absolute")
    assert any(m.get("type") == "cfg" and "full path" in (m.get("error") or "") for m in env.panel.sent)
    new = os.path.join(os.path.dirname(env.lib), "Elsewhere")
    page(env, "save_settings", **base, libraryDir=new, autoSave=True)
    assert json.loads(env.adv.get_config())["libraryDir"] == new
    assert any(m.get("type") == "cfg" and "new library folder" in (m.get("message") or "") for m in env.panel.sent)
    assert state(env)["library"]["dir"] == new


def test_permission_refused_once_then_granted_is_retried(env, monkeypatch):
    monkeypatch.setattr(env.mod, "PERM_RETRY_S", 0)
    real = env.mod.list_library
    tries = []

    def flaky(lib):
        tries.append(lib)
        if len(tries) == 1:
            raise PermissionError("blocked until the user answers")
        return real(lib)

    monkeypatch.setattr(env.mod, "list_library", flaky)
    env.adv._refresh_library()
    assert len(tries) == 2 and state(env)["library"]["error"] is None


def test_export_refused_reports_instead_of_crashing(env, monkeypatch):
    page(env, "analyze", force=False)

    def refuse(self_, path):
        raise PermissionError(path)

    page(env, "apply", keys=["brim_width"])
    plater_cls = type(env.fake.module.host.plater())
    monkeypatch.setattr(plater_cls, "export_3mf_copy", refuse)
    answer_posts(env)
    s = state(env)
    assert "Not saved to the library" in s["saved"]["error"] and not s["busy"]


def test_flight_script_action_flies_the_open_panel(env):
    flight = [c for c in env.fake.registered if c.__name__ == "FlightAction"][0]()
    res = flight.execute()
    assert res[0] == "success" and any(m.get("type") == "flight" for m in env.panel.sent)
    answer_posts(env)
    assert env.calls == ["claude-sonnet-5-5"] and state(env)["result"]


# ---- open with Orca -------------------------------------------------------------------------
class DockPanel(Panel):
    def __init__(self, on_message, on_close):
        super().__init__()
        self.on_message, self.on_close, self.open = on_message, on_close, True

    def is_open(self):
        return self.open

    def close(self):
        self.open = False
        self.on_close()


def _with_ui(e):
    made = []

    def create_dock_panel(html, title, width, height, on_message, on_close, dock):
        made.append(DockPanel(on_message, on_close))
        return made[-1]
    e.fake.module.host.ui = types.SimpleNamespace(create_dock_panel=create_dock_panel)
    return made


def _fresh(e):
    """A capability as Orca makes it, with the saved settings of env's."""
    adv = e.mod.Aviator()
    adv.save_config(e.adv.get_config())
    return adv


def test_on_load_docks_the_panel_and_serves_it_from_a_thread(env):
    made = _with_ui(env)
    adv = _fresh(env)
    adv.on_load()
    assert len(made) == 1 and adv.panel is made[0]
    t = adv._thread
    assert t.is_alive() and t.daemon
    made[0].on_message({"cmd": "hello"})                     # the page loads: the worker reads the library
    assert any(m.get("type") == "state" for m in made[0].sent)
    assert env.mod.FlightAction().execute() == ("success", "Flight started in the panel.")
    assert adv.execute() == ("success", "Aviator is already open.")    # the run arrow just shows it
    made[0].close()                                          # closing the pane ends the thread
    t.join(5)
    assert not t.is_alive() and adv.panel is None and adv._q is None


def test_unload_ends_the_startup_thread(env):
    _with_ui(env)
    adv = _fresh(env)
    adv.on_load()
    t = adv._thread
    adv.on_unload()
    t.join(5)
    assert not t.is_alive()


def test_open_at_start_off_leaves_it_to_the_plugins_dialog(env):
    made = _with_ui(env)
    adv = _fresh(env)
    c = json.loads(adv.get_config())
    c["openAtStart"] = False
    adv.save_config(json.dumps(c))
    adv.on_load()
    assert made == [] and adv.panel is None


def test_refused_thread_closes_the_panel_again(env, monkeypatch):
    made = _with_ui(env)
    import threading

    def refuse(self):
        raise RuntimeError("audit permission required")
    monkeypatch.setattr(threading.Thread, "start", refuse)
    adv = _fresh(env)
    assert adv._open_at_start() is False
    assert len(made) == 1 and not made[0].open and adv.panel is None and adv._q is None


def test_no_dock_panel_api_is_not_an_error(env):
    adv = _fresh(env)                     # the fake orca without host.ui, like an older Orca
    adv.on_load()
    assert adv.panel is None


def test_save_settings_stores_open_at_start(env):
    base = {"provider": "anthropic", "key": "", "model": "claude-sonnet-5-5", "house": {}, "flexi": []}
    page(env, "save_settings", **base, openAtStart=False)
    assert json.loads(env.adv.get_config())["openAtStart"] is False
    assert state(env)["settings"]["openAtStart"] is False
    page(env, "save_settings", **base, openAtStart=True)
    assert json.loads(env.adv.get_config())["openAtStart"] is True
    assert any("next time Orca starts" in (m.get("message") or "") for m in env.panel.sent if m.get("type") == "cfg")


def test_threading_is_asked_for_only_with_open_at_start(env, monkeypatch):
    monkeypatch.setattr(env.mod, "saved_open_at_start", lambda f, root=None: False)
    env.fake.permissions.clear()
    env.mod.AviatorPlugin().register_capabilities()
    assert "threading" not in env.fake.permissions
    assert env.mod.open_at_start({}) and not env.mod.open_at_start({"openAtStart": False})


def test_header_names_the_open_project_before_any_flight(env):
    """The header said "Open a project, then press Flight." while a model sat on the plate,
    because the name was only filled in by a Flight."""
    page(env, "probe")
    assert state(env)["project"]["name"] == "Ball"
    env.fake.project["path"] = ""            # a model on a plate that was never saved
    page(env, "probe")
    assert state(env)["project"]["name"] == "Untitled project"


def test_project_view_keeps_measured_plate_numbers():
    spec = importlib.util.spec_from_file_location("aviator_pv", SRC)
    A = importlib.util.module_from_spec(spec)
    sys.modules["orca"] = None
    try:
        spec.loader.exec_module(A)
    finally:
        sys.modules.pop("orca", None)
    known = {"name": "Ball", "plate": 2, "of": 3}
    assert A.project_view("/m/Ball.3mf", known) is known
    assert A.project_view("/m/Cube.3mf", known) == {"name": "Cube", "plate": None, "of": None}
    assert A.project_view(None)["name"] == "Untitled project"

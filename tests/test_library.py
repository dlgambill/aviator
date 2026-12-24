"""Geometry fingerprint, library records and repeat detection (offline, standard library only)."""
import io, json, os, random, sys, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aviator as A
from test_geometry import _object, _sphere, CUBE_V, CUBE_T


def _zip(objects_xml, items_xml, model_settings=None):
    xml = ('<?xml version="1.0"?><model unit="millimeter">'
           f'<resources>{objects_xml}</resources><build>{items_xml}</build></model>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("3D/3dmodel.model", xml)
        if model_settings:
            z.writestr("Metadata/model_settings.config", model_settings)
    buf.seek(0)
    return buf


def _fp(buf, plate_index=0):
    with zipfile.ZipFile(buf) as zf:
        return A.fingerprint_3mf(zf, only=A.plate_objects(zf, plate_index))


SPHERE = _sphere(0, 0, 20, 20, 24, 12)


# ---- fingerprint ------------------------------------------------------------
def test_signature_ignores_vertex_order_and_placement():
    V, T = SPHERE
    a = A.mesh_signature(V, len(T))
    shuffled = V[:]
    random.Random(4).shuffle(shuffled)
    moved = [(x + 37.5, y - 12.25, z + 3) for x, y, z in shuffled]
    assert A.mesh_signature(shuffled, len(T)) == a
    assert A.mesh_signature(moved, len(T)) == a
    assert a.endswith("-40.00x40.00x40.00")


def test_signature_sees_real_changes():
    V, T = SPHERE
    a = A.mesh_signature(V, len(T))
    scaled = [(x * 1.01, y, z) for x, y, z in V]
    assert A.mesh_signature(scaled, len(T)) != a
    nudged = V[:]
    nudged[5] = (nudged[5][0] + 0.01, nudged[5][1], nudged[5][2])
    assert A.mesh_signature(nudged, len(T)) != a
    assert A.mesh_signature(V, len(T) + 1) != a
    assert A.mesh_signature([], 0) is None


def test_signature_survives_float_noise_below_a_micron():
    V, T = SPHERE
    noisy = [(x + 1e-7, y - 1e-7, z + 2e-7) for x, y, z in V]
    assert A.mesh_signature(noisy, len(T)) == A.mesh_signature(V, len(T))


def test_plate_fingerprint_ignores_object_order_copies_and_transforms():
    V, T = SPHERE
    one = _zip(_object(1, V, T) + _object(2, CUBE_V[:8], CUBE_T[:12]),
               '<item objectid="1"/><item objectid="2" transform="1 0 0 0 1 0 0 0 1 50 0 0"/>')
    swapped = _zip(_object(7, CUBE_V[:8], CUBE_T[:12]) + _object(3, V, T),
                   '<item objectid="7" transform="0 1 0 -1 0 0 0 0 1 9 9 0"/><item objectid="3" transform="1 0 0 0 1 0 0 0 1 100 100 0"/>'
                   '<item objectid="3" transform="1 0 0 0 1 0 0 0 1 10 100 0"/>')
    a, b = _fp(one), _fp(swapped)
    assert a and a["fp"] == b["fp"] and a["meshes"] == 2
    only_sphere = _zip(_object(1, V, T), '<item objectid="1"/>')
    assert _fp(only_sphere)["fp"] != a["fp"]


def test_plate_fingerprint_follows_components_and_skips_unprintable():
    V, T = SPHERE
    comp = _zip(_object(2, V, T) + '<object id="5" type="model"><components><component objectid="2" transform="1 0 0 0 1 0 0 0 1 30 0 0"/></components></object>',
                '<item objectid="5"/>')
    plain = _zip(_object(2, V, T), '<item objectid="2"/>')
    assert _fp(comp)["fp"] == _fp(plain)["fp"]
    hidden = _zip(_object(2, V, T) + _object(4, CUBE_V[:8], CUBE_T[:12]), '<item objectid="2"/><item objectid="4" printable="0"/>')
    assert _fp(hidden)["fp"] == _fp(plain)["fp"]
    empty = _zip("", "")
    assert _fp(empty) is None


def test_plate_fingerprint_uses_the_current_plate():
    V, T = SPHERE
    ms = ('<config><object id="1"><metadata key="name" value="Ball"/></object><object id="2"><metadata key="name" value="Cube"/></object>'
          '<plate><metadata key="plater_id" value="1"/><model_instance><metadata key="object_id" value="1"/></model_instance></plate>'
          '<plate><metadata key="plater_id" value="2"/><model_instance><metadata key="object_id" value="2"/></model_instance></plate></config>')
    two = _zip(_object(1, V, T) + _object(2, CUBE_V[:8], CUBE_T[:12]), '<item objectid="1"/><item objectid="2"/>', ms)
    p1, p2 = _fp(two, 0), _fp(io.BytesIO(two.getvalue()), 1)
    assert p1["fp"] == _fp(_zip(_object(1, V, T), '<item objectid="1"/>'))["fp"]
    assert p2["fp"] == _fp(_zip(_object(9, CUBE_V[:8], CUBE_T[:12]), '<item objectid="9"/>'))["fp"]


def test_fingerprint_file(tmp_path):
    V, T = SPHERE
    p = tmp_path / "ball.3mf"
    p.write_bytes(_zip(_object(1, V, T), '<item objectid="1"/>').getvalue())
    assert A.fingerprint_file(str(p))["fp"] == _fp(_zip(_object(1, V, T), '<item objectid="1"/>'))["fp"]


# ---- library folder and names --------------------------------------------------
def test_default_library_dir(tmp_path):
    home = str(tmp_path)
    assert A.default_library_dir(home) == os.path.join(home, "Aviator Library")
    os.mkdir(os.path.join(home, "Documents"))
    assert A.default_library_dir(home) == os.path.join(home, "Documents", "Aviator Library")
    assert A.library_dir({"libraryDir": "  "}, home) == os.path.join(home, "Documents", "Aviator Library")
    assert A.library_dir({"libraryDir": str(tmp_path / "mine")}, home) == str(tmp_path / "mine")


def test_check_library_dir():
    assert A.check_library_dir("") is None
    assert A.check_library_dir(os.path.abspath("/tmp/Aviator Library")) is None
    assert "full path" in A.check_library_dir("relative/folder")
    assert "config" in A.check_library_dir(os.path.abspath("/home/me/config/models"))
    assert "file name" in A.check_library_dir(os.path.abspath("/home/me/models/ball.3mf"))


def test_library_permissions_ask_for_the_folder_only(tmp_path):
    lib = str(tmp_path / "lib")
    p = A.library_permissions(lib)
    assert p == {"fs_read": [lib + "/*"], "fs_readwrite": [lib + "/*"]}   # Orca 2.5 tree grant
    os.mkdir(lib)
    assert A.library_permissions(lib + os.sep) == p


def _orca_grant_covers(grant, target):
    """OrcaSlicer 2.5.4's fs_grant_covers (PluginAuditManager.cpp), for absolute paths without
    symlinks: "<dir>/*" (the only wildcard, final component only) covers the folder and every path
    below it; any other grant covers that one path."""
    if grant.endswith("/*") and grant.count("*") == 1:
        root = os.path.normpath(grant[:-2])
        if not os.path.isabs(root):
            return False
        t = os.path.normpath(target)
        return t == root or t.startswith(root.rstrip(os.sep) + os.sep)
    return os.path.normpath(grant) == os.path.normpath(target)


def test_orca_matcher_port_agrees_with_orca_docs(tmp_path):
    lib = str(tmp_path / "lib")
    assert _orca_grant_covers(lib + "/*", os.path.join(lib, "a", "b.3mf"))
    assert _orca_grant_covers(lib + "/*", lib)
    assert not _orca_grant_covers(lib + "/*", lib + "-other")
    assert not _orca_grant_covers(lib, os.path.join(lib, "a.3mf"))        # the 0.6.3-0.7.0 bug
    assert not _orca_grant_covers("lib/*", "lib/a")                        # relative roots never match


def test_library_permissions_cover_every_library_read_and_write(tmp_path):
    """The reads Orca blocked on 0.7.0: listing the folder, opening each record and each copy."""
    lib = str(tmp_path / "Aviator Library")
    os.mkdir(lib)
    p = A.library_permissions(lib)
    fp = "f" * 40
    target = A.library_file_for(lib, "Dumpling Dragon", "Snapmaker U1", fp, [])
    record = A.record_path(target)
    for path in (lib, target, record):
        assert any(_orca_grant_covers(g, path) for g in p["fs_read"]), path
        assert any(_orca_grant_covers(g, path) for g in p["fs_readwrite"]), path
    outside = str(tmp_path / "elsewhere.3mf")
    assert not any(_orca_grant_covers(g, outside) for g in p["fs_read"] + p["fs_readwrite"])


def test_library_permissions_on_a_windows_path():
    """A Windows library folder: Orca on Windows takes either separator, so "C:\\...\\Aviator Library/*"
    is a tree grant there (its filename is "*" and its parent is absolute)."""
    import ntpath
    lib = r"C:\Users\Maker\Documents\Aviator Library"
    real_abspath = A.os.path.abspath
    try:
        A.os.path.abspath = ntpath.abspath
        p = A.library_permissions(lib + "\\")
    finally:
        A.os.path.abspath = real_abspath
    assert p == {"fs_read": [lib + "/*"], "fs_readwrite": [lib + "/*"]}
    g = p["fs_read"][0]
    assert ntpath.basename(g) == "*" and ntpath.isabs(ntpath.dirname(g))


def _orca_254(fs_read=(), fs_readwrite=(), network_http=(), network_socket=(), process=(), threading=False, network=()):
    """OrcaSlicer 2.5.4's request_permissions: a keyword it does not know is a TypeError."""
    _orca_254.got = dict(fs_read=list(fs_read), fs_readwrite=list(fs_readwrite), network=list(network))


def test_permissions_match_orca_254_signature(tmp_path):
    kw = dict(network=["https://api.anthropic.com"], **A.library_permissions(str(tmp_path / "lib")))
    assert A.request_permissions(_orca_254, **kw) == kw
    assert _orca_254.got["network"] == ["https://api.anthropic.com"]


def test_unknown_permission_keyword_never_stops_loading():
    calls = []

    def strict(network=()):
        calls.append(list(network))
    assert A.request_permissions(strict, network=["h"], fs_create=["x"]) == {"network": ["h"]}
    assert calls == [["h"]]


def test_safe_name():
    assert A.safe_name('Dragon: "v2" <final>?') == "Dragon v2 final"
    assert A.safe_name("  ..  ") == "Untitled"
    assert A.safe_name("CON") == "CON model"
    assert A.safe_name("a/b\\c|d*e") == "a b c d e"
    assert len(A.safe_name("x" * 300)) == 80


def test_library_file_for_names_and_reuse(tmp_path):
    lib = str(tmp_path)
    p = A.library_file_for(lib, "Ball", "Generic Tool Changer (0.4 nozzle)", "fp1", [], [])
    assert os.path.basename(p) == "Ball - Generic Tool Changer (0.4 nozzle).3mf"
    taken = ["Ball - Generic Tool Changer (0.4 nozzle).3mf", "Ball - Generic Tool Changer (0.4 nozzle).aviator.json"]
    recs = [{"file": taken[0], "fingerprint": "fp1", "printer": "Generic Tool Changer (0.4 nozzle)"}]
    # same model, same printer: the same copy is refreshed
    assert A.library_file_for(lib, "Ball renamed", "Generic Tool Changer (0.4 nozzle)", "fp1", recs, taken) == os.path.join(lib, taken[0])
    # another model with the same name: a new file, never over someone else's copy
    q = A.library_file_for(lib, "Ball", "Generic Tool Changer (0.4 nozzle)", "fp2", recs, taken)
    assert os.path.basename(q) == "Ball - Generic Tool Changer (0.4 nozzle) (2).3mf"
    # a file the user put there by hand is not overwritten either
    r = A.library_file_for(lib, "Cube", "", "fp3", [], ["cube.3mf"])
    assert os.path.basename(r) == "Cube (2).3mf"


# ---- records ---------------------------------------------------------------------------
SUG = {"summary": "Tall part on a small base", "settings": [{"key": "brim_width", "label": "Brim width", "value": "8 mm", "set": "8", "from": "0", "why": "tall"}],
       "structural": {"is": False, "why": None}, "watch": ["watch the tip"], "orientation": None}
PS = {"printer_settings_id": "Generic Tool Changer (0.4 nozzle)", "print_settings_id": "0.20mm Standard", "filament_settings_id": ["PLA A", "PLA B"],
      "brim_width": "0", "filament_type": ["PLA", "PLA"]}


def _record(path, fp="abc", when=1766500000, **kw):
    applied = [{"key": "brim_width", "label": "Brim width", "current": "0", "set": "8", "why": "tall"}]
    return A.build_record(path, kw.get("name", "Ball"), kw.get("ps", PS), {"fp": fp, "meshes": 1}, SUG, applied,
                          "anthropic", "claude-sonnet-5-5", "ai", "/models/ball.3mf", now=when)


def test_build_record_says_what_was_decided(tmp_path):
    r = _record(str(tmp_path / "Ball - Y2.3mf"))
    assert r["file"] == "Ball - Y2.3mf" and r["name"] == "Ball"
    assert r["printer"] == "Generic Tool Changer (0.4 nozzle)" and r["process"] == "0.20mm Standard" and r["filaments"] == ["PLA A", "PLA B"]
    assert r["fingerprint"] == "abc" and r["saved_at"] == "2025-12-23T14:26:40Z"
    assert r["provider"] == "anthropic" and r["provider_label"] == "Claude (Anthropic)" and r["model"] == "claude-sonnet-5-5"
    assert r["changed"] == [{"key": "brim_width", "label": "Brim width", "from": "0", "to": "8", "why": "tall"}]
    assert r["summary"] == SUG["summary"] and r["watch"] == ["watch the tip"]
    assert r["suggestion"]["settings"] == SUG["settings"] and r["original"] == "/models/ball.3mf"
    assert r["aviator"] == A.LIBRARY_VERSION
    json.dumps(r)  # plain JSON all the way down


def test_write_and_list_library(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    old = str(lib / "Ball.3mf")
    new = str(lib / "Cube.3mf")
    for p, when, fp in ((old, 1000, "a"), (new, 2000, "b")):
        open(p, "wb").write(b"PK")
        A.write_record(p, _record(p, fp=fp, when=when))
    orphan = str(lib / "Gone.3mf")          # record whose 3MF the user deleted: not listed
    A.write_record(orphan, _record(orphan, fp="c"))
    (lib / "junk.aviator.json").write_text("{not json")
    (lib / "other.aviator.json").write_text(json.dumps({"hello": 1}))
    (lib / "escape.aviator.json").write_text(json.dumps({"aviator": 1, "fingerprint": "x", "file": "../x.3mf"}))
    recs = A.list_library(str(lib))
    assert [r["file"] for r in recs] == ["Cube.3mf", "Ball.3mf"]
    assert recs[0]["_dir"] == str(lib)
    assert not any(n.endswith(".tmp") for n in os.listdir(lib))
    body = json.loads(open(A.record_path(new), encoding="utf-8").read())
    assert "_dir" not in body and body["fingerprint"] == "b"
    assert A.list_library(str(tmp_path / "missing")) == []
    v = A.record_view(recs[0])
    assert v == {"file": "Cube.3mf", "name": "Ball", "printer": "Generic Tool Changer (0.4 nozzle)", "saved_at": recs[0]["saved_at"],
                 "model": "Claude Sonnet 5.5", "provider": "Claude (Anthropic)", "changed": 1, "summary": SUG["summary"], "reusable": True}


def test_find_repeats_prefers_this_printer_then_newest():
    recs = [{"file": "a", "fingerprint": "f", "printer": "X1", "saved_at": "2026-01-03T00:00:00Z"},
            {"file": "b", "fingerprint": "f", "printer": "Y2", "saved_at": "2026-01-01T00:00:00Z"},
            {"file": "c", "fingerprint": "f", "printer": "Y2", "saved_at": "2026-01-02T00:00:00Z"},
            {"file": "d", "fingerprint": "g", "printer": "Y2", "saved_at": "2026-01-04T00:00:00Z"}]
    assert [r["file"] for r in A.find_repeats(recs, "f", "Y2")] == ["c", "b", "a"]
    assert [r["file"] for r in A.find_repeats(recs, "f", "P1S")] == ["a", "c", "b"]
    assert A.find_repeats(recs, None) == [] and A.find_repeats(recs, "zzz") == []


def test_in_library(tmp_path):
    lib = str(tmp_path / "lib")
    assert A.in_library(os.path.join(lib, "Ball.3mf"), lib)
    assert A.in_library(os.path.join(lib, "Ball.3mf"), lib + os.sep)
    assert not A.in_library(os.path.join(lib, "sub", "Ball.3mf"), lib)
    assert not A.in_library(str(tmp_path / "Ball.3mf"), lib)
    assert not A.in_library("", lib) and not A.in_library(None, lib)


def test_reused_answer_goes_through_the_rules_again(tmp_path):
    p = str(tmp_path / "Ball.3mf")
    rec = A.parse_record(json.dumps(_record(p)), p)
    sug = A.reuse_suggestion(rec)
    assert sug["summary"] == SUG["summary"] and sug["settings"] == SUG["settings"]
    rows = A.plan_rows(PS, sug["settings"], {"rules": A.rules_for_config({}), "flexi": False, "supportPaint": 0, "structural": sug["structural"]})
    assert [(r["key"], r["status"], r.get("set")) for r in rows] == [("brim_width", "apply", "8")]
    # today's project already has the brim: nothing to apply
    rows = A.plan_rows({**PS, "brim_width": "8"}, sug["settings"], {"rules": A.rules_for_config({}), "flexi": False, "supportPaint": 0, "structural": sug["structural"]})
    assert rows[0]["status"] == "same"
    assert A.reuse_suggestion({"suggestion": None}) is None and A.reuse_suggestion(None) is None


def test_saved_library_dir_reads_orca_plugin_config(tmp_path):
    plugins = tmp_path / "orca_plugins"
    (plugins / "ai_settings_advisor").mkdir(parents=True)
    plugin_file = str(plugins / "ai_settings_advisor" / "ai_settings_advisor.py")
    mine = str(tmp_path / "My Library")
    (plugins / "config.json").write_text(json.dumps({"plugins": {"ai_settings_advisor": {"AI Settings Advisor": json.dumps(
        {"provider": "gemini", "house": {}, "libraryDir": mine})}}}))
    assert A.saved_library_dir(plugin_file) == mine
    assert A.saved_provider(plugin_file) == "gemini"
    (plugins / "config.json").write_text("{broken")
    assert A.saved_library_dir(plugin_file) == A.library_dir({})

"""Offline tests: run with  python3 -m pytest tests  (no Orca needed)."""
import json, os, re, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aviator as A

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("AVIATOR_TESTDATA") or os.path.join(os.path.dirname(HERE), "testdata")


def need(*names):
    """Skip (visibly, with the missing file named) when a real sample project is not present."""
    import pytest
    missing = [n for n in names if not os.path.exists(os.path.join(DATA, n))]
    if missing:
        pytest.skip(f"real-file test: {', '.join(missing)} not in {DATA} (set AVIATOR_TESTDATA)")
PS = {"enable_support": "0", "enable_prime_tower": "1", "layer_height": "0.2", "brim_type": "auto_brim",
      "sparse_infill_density": "15%", "sparse_infill_pattern": "grid", "nozzle_temperature": ["220", "220"],
      "filament_type": ["PLA", "PLA"], "filament_settings_id": ["Generic PLA", "Generic PLA"], "support_type": "tree(auto)"}


def test_normalize_guardrail():
    assert A.normalize("layer_height", "0.12 mm") == {"value": "0.12"}
    assert A.normalize("sparse_infill_density", "15") == {"value": "15%"}
    assert A.normalize("brim_type", "Mouse ears") == {"value": "brim_ears"}
    assert A.normalize("support_type", "Tree (auto)") == {"value": "tree(auto)"}
    assert A.normalize("enable_support", "on") == {"value": "1"}
    assert "error" in A.normalize("layer_height", "0.1-0.2")
    assert "error" in A.normalize("nozzle_temperature", "400")      # out of range: refused, never clamped
    assert "error" in A.normalize("wall_loops", "2.5")
    assert "error" in A.normalize("not_a_key", "1")


def test_house_rules_infill_and_floor():
    rows = [{"key": "layer_height", "value": "0.12", "set": "0.12"}, {"key": "sparse_infill_density", "value": "20%", "set": "20%"},
            {"key": "brim_width", "value": "8", "set": "8"}]
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({}, A.PREFS_LEGACY), "flexi": {"flexi": False}, "supportPaint": 0, "structural": {"is": False}})
    by = {(r["key"], r["status"]) for r in plan}
    assert ("layer_height", "blocked") in by                   # 0.12 < 0.16 floor
    assert ("brim_width", "apply") in by
    infill = [r for r in plan if r["key"] == "sparse_infill_density" and r["status"] == "apply"][0]
    assert infill["set"] == "12%"                               # house infill replaces the AI's 20%
    pat = [r for r in plan if r["key"] == "sparse_infill_pattern" and r["status"] == "apply"][0]
    assert pat["set"] == "gyroid"


def test_structural_and_rule_off():
    rows = [{"key": "sparse_infill_density", "value": "25%", "set": "25%"}]
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({}, A.PREFS_LEGACY), "structural": {"is": True, "why": "hook"}})
    assert [r for r in plan if r["key"] == "sparse_infill_density" and r["status"] == "apply"][0]["set"] == "25%"
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({"infill": ""}, A.PREFS_LEGACY)})   # rule off: AI's value stands
    assert [r["set"] for r in plan if r["key"] == "sparse_infill_density"] == ["25%"]


def test_flexi_keeps_supports():
    rows = [{"key": "enable_support", "value": "on", "set": "1"}, {"key": "support_type", "value": "tree", "set": "tree(auto)"}]
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({}, A.PREFS_LEGACY), "flexi": {"flexi": True, "why": "Flexi in title"}})
    assert all(r["status"] == "blocked" for r in plan if r["key"] in A.SUPPORT_KEYS)


def test_painted_supports_stay_on():
    ps = dict(PS, enable_support="1")
    plan = A.plan_rows(ps, [{"key": "enable_support", "value": "off", "set": "0"}], {"rules": A.house_conf({}, A.PREFS_LEGACY), "supportPaint": 120})
    assert [r["status"] for r in plan if r["key"] == "enable_support"] == ["blocked"]


def test_same_value_and_advice_and_mixed_material():
    rows = [{"key": "support_type", "value": "tree", "set": "tree(auto)"}, {"key": "wall_generator", "value": "arachne", "set": "arachne"},
            {"key": "nozzle_temperature", "value": "215", "set": "215"}]
    plan = {r["key"]: r for r in A.plan_rows(PS, rows, {"rules": A.house_conf({"infill": ""}, A.PREFS_LEGACY)})}
    assert plan["support_type"]["status"] == "same"
    assert plan["wall_generator"]["status"] == "advice"
    assert plan["nozzle_temperature"]["status"] == "apply" and plan["nozzle_temperature"]["filament"]
    mixed = dict(PS, filament_type=["PLA", "PETG"])
    plan = {r["key"]: r for r in A.plan_rows(mixed, rows, {"rules": A.house_conf({"infill": ""}, A.PREFS_LEGACY)})}
    assert plan["nozzle_temperature"]["status"] == "blocked"


def test_prime_tower_house_size():
    plan = A.plan_rows(PS, [], {"rules": A.house_conf({"infill": "", "primeVolume": "15", "towerBrim": "2"}, A.PREFS_LEGACY)})
    keys = {r["key"]: r["set"] for r in plan if r["status"] == "apply"}
    assert keys.get("prime_volume") == "15" and keys.get("prime_tower_brim_width") == "2"


def test_parse_suggestion_tolerates_wrapping():
    txt = 'Here you go:\n```json\n{"summary":"needs a brim","settings":[{"key":"brim_width","value":"8 mm","set":"8"}],"structural":{"is":false},"watch":["x"],"orientation":null}\n```'
    s = A.parse_suggestion(txt)
    assert s["summary"] == "needs a brim" and s["settings"][0]["key"] == "brim_width" and s["structural"]["is"] is False
    assert A.parse_suggestion("no json here") is None


def test_brief_on_real_files():
    need("dumpling.3mf", "scorpion.3mf")
    for f in ("dumpling", "scorpion"):
        p = os.path.join(DATA, f + ".3mf")
        g = A.gather(p, 0, f)
        assert g["facts"]["ok"] and g["thumb"]
        req = A.build_request(g, A.house_conf({}, A.PREFS_LEGACY), A.flexi_for(g, [], f), "claude-sonnet-5-5")
        assert req["content"][0]["type"] == "image" and "GEOMETRY" in req["content"][1]["text"]
        assert len(req["content"][1]["text"]) < 12000           # a brief, never the mesh
    g = A.gather(os.path.join(DATA, "scorpion.3mf"), 0, "scorpion")
    assert A.flexi_for(g, [], "scorpion")["flexi"]


def test_apply_with_fake_presets():
    log = []

    class Tx:
        def __init__(self, target): self.target, self.staged = target, []
        def set(self, k, v): self.staged.append((k, v))
        def commit(self):
            for k, v in self.staged:
                if k == "brim_width" and v == "99":
                    raise ValueError("brim_width out of range")
            log.append((self.target, list(self.staged)))

    fake = types.SimpleNamespace(host=types.SimpleNamespace(preset=types.SimpleNamespace(
        process=types.SimpleNamespace(begin_update=lambda name="": Tx("process")),
        filament=types.SimpleNamespace(begin_update=lambda slot, name="": Tx(f"filament{slot}")))))
    A.orca = fake
    try:
        rows = [{"key": "brim_width", "set": "8"}, {"key": "brim_type", "set": "outer_only"},
                {"key": "nozzle_temperature", "set": "215", "filament": True}]
        rep = A.apply_to_presets(rows, PS)
        assert [a["key"] for a in rep["applied"]] == ["brim_width", "brim_type", "nozzle_temperature"] and not rep["failed"]
        assert ("filament1", [("nozzle_temperature", "215")]) in log and not any(t == "filament2" for t, _ in log)  # shared preset edited once
        rep = A.apply_to_presets([{"key": "brim_width", "set": "99"}, {"key": "brim_type", "set": "outer_only"}], PS)
        assert [a["key"] for a in rep["applied"]] == ["brim_type"] and rep["failed"][0]["key"] == "brim_width"
    finally:
        A.orca = None


def test_house_value_from_ai_is_not_a_blocked_row():
    rows = [{"key": "sparse_infill_density", "value": "12%", "set": "12%"}, {"key": "sparse_infill_pattern", "value": "Gyroid", "set": "gyroid"}]
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({}, A.PREFS_LEGACY)})
    assert not [r for r in plan if r["status"] == "blocked"]


def _set(plan, key):
    return next((r.get("set") for r in plan if r["key"] == key and r["status"] in ("apply", "same")), None)


def test_brim_outer_only_with_gap():
    R = A.house_conf({}, A.PREFS_LEGACY)                                        # the 0.3 preset: on, 0.2 mm
    assert R["brimGap"] == 0.2 and A.house_conf({"brimGap": ""}, A.PREFS_LEGACY)["brimGap"] is None and A.house_conf({"brimGap": "5"}, A.PREFS_LEGACY)["brimGap"] == 0.2
    ps = dict(PS, brim_type="no_brim")
    rows = [{"key": "brim_type", "value": "Mouse ears", "set": "brim_ears"}, {"key": "brim_width", "value": "6", "set": "6"},
            {"key": "brim_object_gap", "value": "0.1", "set": "0.1"}]
    plan = A.plan_rows(ps, rows, {"rules": R})
    assert _set(plan, "brim_type") == "outer_only" and _set(plan, "brim_object_gap") == "0.2" and _set(plan, "brim_width") == "6"
    assert any(r["key"] == "brim_type" and r["status"] == "blocked" and "outer only" in r["reason"] for r in plan)
    plan = A.plan_rows(dict(PS, brim_type="auto_brim"), [], {"rules": R})          # the project's own auto brim
    assert _set(plan, "brim_type") == "outer_only" and _set(plan, "brim_object_gap") == "0.2"
    plan = A.plan_rows(dict(PS, brim_type="auto_brim"), [{"key": "brim_type", "value": "none", "set": "no_brim"}], {"rules": R})
    assert _set(plan, "brim_type") == "no_brim" and _set(plan, "brim_object_gap") is None
    plan = A.plan_rows(dict(PS, brim_type="no_brim"), [], {"rules": R})
    assert not [r for r in plan if "brim" in r["key"]]
    assert "outer only" in A.model_system(R) and "mm gap" not in A.model_system(A.house_conf({"brimGap": ""}, A.PREFS_LEGACY))


def test_prompt_demands_speed_review():
    sysp = A.model_system(A.house_conf({}, A.PREFS_LEGACY))
    assert "SPEEDS:" in sysp and "filament_max_volumetric_speed" in sysp
    assert "top_surface_speed" in A.TUNE and "filament_max_volumetric_speed" in A.PROJECT_KEYS


def test_resolve_target_printer():
    names = ["Generic Bed Slinger 0.4 nozzle", "Generic Tool Changer 0.2 nozzle", "Generic Tool Changer 0.4 nozzle"]
    assert A.resolve_target(None, names) == ""                            # not set: keep the project's printer
    assert A.resolve_target("", names) == ""                              # cleared: same
    assert A.resolve_target("Generic Tool Changer 0.2 nozzle", names) == "Generic Tool Changer 0.2 nozzle"
    assert A.resolve_target("Gone printer", names) == ""
    # A 0.3 config that never saved a target keeps 0.3's default (its one printer-specific rule).
    assert A.legacy_target({"api_key": "k"}) and not A.legacy_target({}) and not A.legacy_target({"api_key": "k", "targetPrinter": ""})
    assert A.resolve_target(None, names + ["Snapmaker U1 (0.4 nozzle)"], legacy=True) == "Snapmaker U1 (0.4 nozzle)"
    assert A.resolve_target(None, names, legacy=True) == ""


def test_brim_gap_matching_house_rule_is_quiet():
    plan = A.plan_rows(dict(PS, brim_type="auto_brim"), [{"key": "brim_object_gap", "value": "0.2 mm", "set": "0.2"}], {"rules": A.house_conf({}, A.PREFS_LEGACY)})
    assert not [r for r in plan if r["key"] == "brim_object_gap" and r["status"] == "blocked"]


def _fake_template(tmp_path):
    """A tool changer 'template' made from the dumpling copy: four heads, four PLA slots, green colors."""
    import zipfile as Z
    src = os.path.join(DATA, "dumpling.3mf")
    tpl = tmp_path / A.template_name("Generic Tool Changer (0.4 nozzle)")
    with Z.ZipFile(src) as zin, Z.ZipFile(tpl, "w", Z.ZIP_DEFLATED) as zout:
        for i in zin.infolist():
            data = zin.read(i)
            if i.filename == "Metadata/project_settings.config":
                ps = json.loads(data)
                ps.update(printer_model="Generic Tool Changer", printer_settings_id="Generic Tool Changer (0.4 nozzle)",
                          print_settings_id="0.20 Standard @Generic Tool Changer (0.4 nozzle)",
                          nozzle_diameter=["0.4"] * 4, filament_settings_id=["Generic PLA @TC"] * 4,
                          filament_type=["PLA"] * 4, filament_colour=["#00AE42"] * 4,
                          outer_wall_speed="150", wall_loops="2", enable_prime_tower="1", prime_tower_width="40")
                data = json.dumps(ps).encode()
            zout.writestr(i, data)
    return str(tpl)


def test_convert_keeps_colors(tmp_path):
    need("dumpling.3mf")
    src = os.path.join(DATA, "dumpling.3mf")
    tpl = _fake_template(tmp_path)
    out = str(tmp_path / A.converted_name("Generic Tool Changer"))
    assert out.endswith("Converted to Generic Tool Changer.3mf")
    names = ["0.20mm Standard @Generic Tool Changer (0.4 nozzle)", "0.16mm Optimal @Generic Tool Changer (0.4 nozzle)"]
    rep = A.convert_project(src, tpl, out, names)
    assert rep["printer"]["to"] == "Generic Tool Changer" and rep["printer"]["from"] != "Generic Tool Changer" and not rep["already"]
    assert rep["process"] == {"id": "0.20mm Standard @Generic Tool Changer (0.4 nozzle)", "how": "mm inserted"}
    import zipfile as Z
    with Z.ZipFile(src) as a, Z.ZipFile(out) as b:
        sp = json.loads(a.read("Metadata/project_settings.config"))
        op = json.loads(b.read("Metadata/project_settings.config"))
        assert op["printer_model"] == "Generic Tool Changer" and op["filament_settings_id"] == ["Generic PLA @TC"] * 4
        assert op["filament_colour"] == [c for c in sp["filament_colour"]][:4]            # the designer's colors
        assert op["filament_colour"] != ["#00AE42"] * 4
        assert op["outer_wall_speed"] == "150"                                             # tuning stays the template's
        assert op["prime_tower_width"] == sp["prime_tower_width"] and "prime_tower_width" in rep["carried"]  # geometry crosses
        assert op["wall_loops"] == sp["wall_loops"]
        # geometry and paint untouched, byte for byte
        for n in a.namelist():
            if n.startswith("3D/"):
                assert a.read(n) == b.read(n)
        si = b.read("Metadata/slice_info.config").decode() if "Metadata/slice_info.config" in b.namelist() else ""
        assert rep["printer"]["from"] not in si or 'printer_model_id" value="Generic Tool Changer' in si
    g = A.gather(out, 0, "dumpling (tool changer)")
    assert g["facts"]["ok"] and g["ps"]["printer_model"] == "Generic Tool Changer"
    assert g["machine"]["heads"] == 4 and g["machine"]["mode"] == "multi-head"
    assert A.convert_project(out, tpl, str(tmp_path / "again.3mf"))["already"]


def test_resolve_process_and_names():
    assert A.resolve_process("0.20mm X", ["0.20mm X"], "")["how"] == "exact"
    assert A.resolve_process("Odd", ["0.20mm Standard @Generic CoreXY (0.6 nozzle)"], "Generic CoreXY (0.6 nozzle)")["id"].startswith("0.20mm Standard")
    assert A.template_name("Generic CoreXY (0.6 nozzle)") == "printer-template-generic-corexy-0-6-nozzle.3mf"
    assert not any(w in A.template_name("Generic CoreXY (0.6 nozzle)") for w in ("conf", "cert", "secret"))
    assert A.converted_name("Generic Bed Slinger") == "Converted to Generic Bed Slinger.3mf"


def _seven_color_source(tmp_path):
    """The dumpling as a 7-color project (one object moved to slot 7)."""
    import zipfile as Z
    src = os.path.join(DATA, "dumpling.3mf")
    out = tmp_path / "seven.3mf"
    cols = ["#B06A00", "#000000", "#FFFFFF", "#D3C5A3", "#FF0000", "#00FF00", "#0000FF"]
    with Z.ZipFile(src) as zin, Z.ZipFile(out, "w", Z.ZIP_DEFLATED) as zout:
        for i in zin.infolist():
            data = zin.read(i)
            if i.filename == "Metadata/project_settings.config":
                ps = json.loads(data)
                ps.update(filament_colour=cols, filament_type=["PLA"] * 6 + ["PETG"], filament_settings_id=["Generic PLA @BBL P2S"] * 7)
                data = json.dumps(ps).encode()
            if i.filename == "Metadata/model_settings.config":
                data = re.sub(rb'(<metadata key="extruder" value=")\d+(")', rb"\g<1>7\2", data, count=1)
            zout.writestr(i, data)
    return str(out), cols


def test_convert_keeps_every_color_past_the_heads(tmp_path):
    import re as _re  # noqa
    tpl = os.path.join(DATA, "u1-template-orca25.3mf")
    need("u1-template-orca25.3mf", "dumpling.3mf")
    src, cols = _seven_color_source(tmp_path)
    out = str(tmp_path / "conv.3mf")
    rep = A.convert_project(src, tpl, out)
    assert rep["over"] == 7 and rep["heads"] == 4 and rep["slots"] == 7 and rep["remapped"] == 0
    assert rep["mismatched"] == [{"slot": 7, "was": "PETG", "now": "PLA"}]
    import zipfile as Z
    tp = json.loads(Z.ZipFile(tpl).read("Metadata/project_settings.config"))
    op = json.loads(Z.ZipFile(out).read("Metadata/project_settings.config"))
    assert op["filament_colour"] == cols                                         # all seven, in order
    assert len(op["filament_settings_id"]) == 7 and len(op["filament_type"]) == 7
    assert op["nozzle_temperature"][:8] == tp["nozzle_temperature"] and len(op["nozzle_temperature"]) == 14  # filament x variant
    assert op["filament_self_index"] == [str(i) for i in range(1, 8) for _ in range(2)]
    assert op["nozzle_diameter"] == tp["nozzle_diameter"] and op["extruder_colour"] == tp["extruder_colour"]  # head arrays untouched
    assert "flush_volumes_matrix" not in op
    assert len(op["different_settings_to_system"]) == 9                          # process + 7 slots + printer
    ms = Z.ZipFile(out).read("Metadata/model_settings.config").decode()
    assert 'key="extruder" value="7"' in ms                                      # the part on slot 7 stays there
    lines = "\n".join(A.model_brief_lines("conv", {"ok": False}, [], op, {"n": 1, "of": 1}))
    assert "7 filament slots on a 4-head printer" in lines

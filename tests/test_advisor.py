"""Offline tests: run with  python3 -m pytest tests  (no Orca needed)."""
import json, os, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ai_settings_advisor as A

DATA = os.environ.get("ADVISOR_TESTDATA", "/mnt/user-data/uploads/orca-ai-advisor/testdata")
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
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({}), "flexi": {"flexi": False}, "supportPaint": 0, "structural": {"is": False}})
    by = {(r["key"], r["status"]) for r in plan}
    assert ("layer_height", "blocked") in by                   # 0.12 < 0.16 floor
    assert ("brim_width", "apply") in by
    infill = [r for r in plan if r["key"] == "sparse_infill_density" and r["status"] == "apply"][0]
    assert infill["set"] == "12%"                               # house infill replaces the AI's 20%
    pat = [r for r in plan if r["key"] == "sparse_infill_pattern" and r["status"] == "apply"][0]
    assert pat["set"] == "gyroid"


def test_structural_and_rule_off():
    rows = [{"key": "sparse_infill_density", "value": "25%", "set": "25%"}]
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({}), "structural": {"is": True, "why": "hook"}})
    assert [r for r in plan if r["key"] == "sparse_infill_density" and r["status"] == "apply"][0]["set"] == "25%"
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({"infill": ""})})   # rule off: AI's value stands
    assert [r["set"] for r in plan if r["key"] == "sparse_infill_density"] == ["25%"]


def test_flexi_keeps_supports():
    rows = [{"key": "enable_support", "value": "on", "set": "1"}, {"key": "support_type", "value": "tree", "set": "tree(auto)"}]
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({}), "flexi": {"flexi": True, "why": "Flexi in title"}})
    assert all(r["status"] == "blocked" for r in plan if r["key"] in A.SUPPORT_KEYS)


def test_painted_supports_stay_on():
    ps = dict(PS, enable_support="1")
    plan = A.plan_rows(ps, [{"key": "enable_support", "value": "off", "set": "0"}], {"rules": A.house_conf({}), "supportPaint": 120})
    assert [r["status"] for r in plan if r["key"] == "enable_support"] == ["blocked"]


def test_same_value_and_advice_and_mixed_material():
    rows = [{"key": "support_type", "value": "tree", "set": "tree(auto)"}, {"key": "wall_generator", "value": "arachne", "set": "arachne"},
            {"key": "nozzle_temperature", "value": "215", "set": "215"}]
    plan = {r["key"]: r for r in A.plan_rows(PS, rows, {"rules": A.house_conf({"infill": ""})})}
    assert plan["support_type"]["status"] == "same"
    assert plan["wall_generator"]["status"] == "advice"
    assert plan["nozzle_temperature"]["status"] == "apply" and plan["nozzle_temperature"]["filament"]
    mixed = dict(PS, filament_type=["PLA", "PETG"])
    plan = {r["key"]: r for r in A.plan_rows(mixed, rows, {"rules": A.house_conf({"infill": ""})})}
    assert plan["nozzle_temperature"]["status"] == "blocked"


def test_prime_tower_house_size():
    plan = A.plan_rows(PS, [], {"rules": A.house_conf({"infill": "", "primeVolume": "15", "towerBrim": "2"})})
    keys = {r["key"]: r["set"] for r in plan if r["status"] == "apply"}
    assert keys.get("prime_volume") == "15" and keys.get("prime_tower_brim_width") == "2"


def test_parse_suggestion_tolerates_wrapping():
    txt = 'Here you go:\n```json\n{"summary":"needs a brim","settings":[{"key":"brim_width","value":"8 mm","set":"8"}],"structural":{"is":false},"watch":["x"],"orientation":null}\n```'
    s = A.parse_suggestion(txt)
    assert s["summary"] == "needs a brim" and s["settings"][0]["key"] == "brim_width" and s["structural"]["is"] is False
    assert A.parse_suggestion("no json here") is None


def test_brief_on_real_files():
    for f in ("dumpling", "scorpion"):
        p = os.path.join(DATA, f + ".3mf")
        if not os.path.exists(p):
            continue
        g = A.gather(p, 0, f)
        assert g["facts"]["ok"] and g["thumb"]
        req = A.build_request(g, A.house_conf({}), A.flexi_for(g, [], f), "claude-sonnet-5-5")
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
    plan = A.plan_rows(PS, rows, {"rules": A.house_conf({})})
    assert not [r for r in plan if r["status"] == "blocked"]


def _set(plan, key):
    return next((r.get("set") for r in plan if r["key"] == key and r["status"] in ("apply", "same")), None)


def test_brim_outer_only_with_gap():
    R = A.house_conf({})                                        # plugin default: on, 0.2 mm
    assert R["brimGap"] == 0.2 and A.house_conf({"brimGap": ""})["brimGap"] is None and A.house_conf({"brimGap": "5"})["brimGap"] == 0.2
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
    assert "outer only" in A.model_system(R) and "mm gap" not in A.model_system(A.house_conf({"brimGap": ""}))


def test_prompt_demands_speed_review():
    sysp = A.model_system(A.house_conf({}))
    assert "SPEEDS are part of every answer" in sysp and "filament_max_volumetric_speed" in sysp
    assert "top_surface_speed" in A.TUNE and "filament_max_volumetric_speed" in A.PROJECT_KEYS


def test_resolve_target_printer():
    names = ["Bambu Lab P2S 0.4 nozzle", "Snapmaker U1 (0.2 nozzle)", "Snapmaker U1 (0.4 nozzle)"]
    assert A.resolve_target(None, names) == "Snapmaker U1 (0.4 nozzle)"   # not set yet: the U1 0.4
    assert A.resolve_target("", names) == ""                              # cleared: keep the project's printer
    assert A.resolve_target("Snapmaker U1 (0.2 nozzle)", names) == "Snapmaker U1 (0.2 nozzle)"
    assert A.resolve_target("Gone printer", names) == ""
    assert A.resolve_target(None, ["Bambu Lab P2S 0.4 nozzle"]) == ""


def test_brim_gap_matching_shop_is_quiet():
    plan = A.plan_rows(dict(PS, brim_type="auto_brim"), [{"key": "brim_object_gap", "value": "0.2 mm", "set": "0.2"}], {"rules": A.house_conf({})})
    assert not [r for r in plan if r["key"] == "brim_object_gap" and r["status"] == "blocked"]

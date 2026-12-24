"""0.7: the AI analyzes the file and decides every area; house rules only when the person sets them."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aviator as A
from test_geometry import sample_3mf

PS = {"enable_support": "0", "layer_height": "0.2", "sparse_infill_density": "15%", "sparse_infill_pattern": "grid",
      "filament_type": ["PLA"], "filament_settings_id": ["Generic PLA"], "nozzle_temperature": ["220"]}


def test_new_install_and_old_config_have_no_fixed_rules():
    for c in ({}, {"api_key": "sk-ant-x", "model": "m"}, {"provider": "gemini", "keys": {}}):
        R = A.rules_for_config(c)
        assert all(R[k] is None for k in ("infillPct", "pattern", "minLayer", "brimGap", "primeTower", "idleTemp", "supports"))
        assert R["force"] == {}
    # The AI's own infill and layer height stand untouched.
    rows = A.plan_rows(PS, [{"key": "sparse_infill_density", "value": "35%", "set": "35%"},
                            {"key": "layer_height", "value": "0.12", "set": "0.12"}], {"rules": A.rules_for_config({})})
    got = {r["key"]: (r["status"], r.get("set")) for r in rows}
    assert got == {"sparse_infill_density": ("apply", "35%"), "layer_height": ("apply", "0.12")}


def test_prompt_asks_for_analysis_and_a_full_plan_not_the_profile():
    sysp = A.model_system(A.rules_for_config({}))
    assert "STEP 1 - ANALYZE" in sysp and "STEP 2 - DECIDE" in sysp
    assert "USER PREFERENCES: none" in sysp and "HOUSE RULES" not in sysp
    assert "Anchor on the current settings" not in sysp and "do not list a setting whose value the project already has" not in sysp
    for area, _ in A.DECISION_AREAS:
        assert f"  - {area}:" in sysp
    assert f"at most {A.MAX_SETTINGS} entries" in sysp and '"analysis":{' in sysp
    # Safety stays in every prompt.
    assert "SAFETY (always enforced" in sysp and "flexi" in sysp


def test_preferences_are_stated_only_when_set():
    sysp = A.model_system(A.house_conf(A.PRESETS["farm"]["house"], A.PREFS_OFF))
    assert "USER PREFERENCES (the person chose these" in sysp and "infill is 12% gyroid" in sysp
    assert "USER PREFERENCES: none" not in sysp


def test_analysis_is_parsed_and_capped():
    ans = {"analysis": {"object": "articulated dragon", "use": "toy", "priorities": ["joints move", "a", "b", "c", "d"],
                        "risks": ["fused joints", ""]},
           "summary": "s", "settings": [{"key": f"k{i}", "value": "1"} for i in range(50)],
           "structural": {"is": False, "why": None}, "watch": [], "orientation": None}
    s = A.parse_suggestion(json.dumps(ans))
    assert s["analysis"] == {"object": "articulated dragon", "use": "toy", "priorities": ["joints move", "a", "b", "c"], "risks": ["fused joints"]}
    assert len(s["settings"]) == A.MAX_SETTINGS
    # Older answers without one still parse.
    assert A.parse_suggestion(json.dumps({"summary": "x", "settings": []}))["analysis"] is None
    assert A.parse_analysis("nope") is None and A.parse_analysis({}) is None


def test_schema_requires_analysis():
    sch = A.RESPONSE_SCHEMA
    assert "analysis" in sch["required"]
    an = sch["properties"]["analysis"]
    assert an["additionalProperties"] is False and set(an["required"]) == set(an["properties"])


def test_record_and_reuse_keep_the_analysis():
    an = {"object": "vase", "use": "display", "priorities": ["smooth walls"], "risks": []}
    sug = {"analysis": an, "summary": "s", "settings": [], "structural": {"is": False, "why": None}, "watch": [], "orientation": None}
    rec = A.build_record("/x/a.3mf", "a", {}, {"fp": "f", "meshes": 1}, sug, [], "anthropic", "m", "ai")
    assert rec["analysis"] == an and rec["suggestion"]["analysis"] == an
    assert A.reuse_suggestion(rec)["analysis"] == an


def test_brief_carries_the_new_measurements():
    f = A.facts_3mf(sample_3mf())
    lines = A.model_brief_lines("p", f, [], PS, None)
    text = "\n".join(lines)
    assert "SURFACES:" in text and "gently sloped upward" in text
    assert "DETAIL:" in text and "triangles per cm2" in text and "smallest part dimension 10.0 mm" in text


def test_shallow_slope_is_measured():
    # One triangle tilted 30 degrees from flat, facing up.
    import math
    t = math.tan(math.radians(30))
    s = A.measure({"verts": [(0, 0, 0), (10, 0, 0), (0, 10, 10 * t)], "tris": [(0, 1, 2)]}, A.IDENTITY)
    assert s["shallow"] > 0 and s["upFlat"] == 0
    flat = A.measure({"verts": [(0, 0, 0), (10, 0, 0), (0, 10, 0)], "tris": [(0, 1, 2)]}, A.IDENTITY)
    assert flat["upFlat"] > 0 and flat["shallow"] == 0

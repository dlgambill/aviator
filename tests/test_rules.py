"""House rules and preferences: one test per rule."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aviator as A

PS = {"enable_support": "0", "enable_prime_tower": "1", "layer_height": "0.2", "brim_type": "auto_brim",
      "sparse_infill_density": "15%", "sparse_infill_pattern": "grid", "nozzle_temperature": ["220", "220"],
      "filament_type": ["PLA", "PLA"], "filament_settings_id": ["Generic PLA", "Generic PLA"], "support_type": "tree(auto)"}
OFF = A.PREFS_OFF


def R(**h):
    """Rules from preferences given on top of 'everything off'."""
    return A.house_conf(h, OFF)


def plan(ps, rows, rules, **h):
    return A.plan_rows(ps, rows, {"rules": rules, **h})


def applied(p, key):
    return next((r.get("set") for r in p if r["key"] == key and r["status"] in ("apply", "same")), None)


def blocked(p, key):
    return [r["reason"] for r in p if r["key"] == key and r["status"] == "blocked"]


def row(key, v):
    return {"key": key, "value": v, "set": v}


# ---- which preferences an install starts with ---------------------------------------------
def test_new_install_has_no_preferences():
    rules = A.rules_for_config({})
    assert all(rules[k] is None for k in ("infillPct", "pattern", "minLayer", "brimGap", "primeTower", "idleTemp", "supports"))
    assert rules["force"] == {}
    p = plan(PS, [row("sparse_infill_density", "20%"), row("layer_height", "0.12")], rules)
    assert applied(p, "sparse_infill_density") == "20%" and applied(p, "layer_height") == "0.12"   # the AI's word stands


def test_existing_03_install_gets_no_fixed_rules():
    # Saved by 0.3 without house rules: since 0.7 nothing is fixed - the AI decides from its analysis.
    rules = A.rules_for_config({"api_key": "sk-ant-x", "model": "claude-sonnet-5-5"})
    assert (rules["infill"], rules["pattern"], rules["minLayer"], rules["brimGap"]) == (None, None, None, None)
    # Saved by 0.3 with house rules: exactly what was saved; the new preferences are off.
    saved = {"house": {"infill": "15", "pattern": "grid", "minLayer": "", "primeVolume": "", "ribLength": "", "towerBrim": "", "brimGap": "0.3"}}
    rules = A.rules_for_config(saved)
    assert (rules["infill"], rules["pattern"], rules["minLayer"], rules["brimGap"]) == ("15%", "grid", None, 0.3)
    assert rules["primeTower"] is None and rules["idleTemp"] is None and rules["supports"] is None and rules["force"] == {}


def test_farm_preset_fits_together():
    p = A.PRESETS["farm"]
    rules = A.house_conf(p["house"], OFF)
    assert rules["infill"] == "12%" and rules["primeTower"] == "1" and rules["idleTemp"] == 220 and rules["supports"] == "ai"
    assert rules["force"]["support_top_z_distance"] == "0.25" and rules["force"]["brim_type"] == "no_brim"
    assert A.house_conflict(rules) is None
    house, flexi, err = A.house_from_message({"house": p["house"], "flexi": p["flexi"]})
    assert err is None and "IXPatch" in flexi


def test_bad_preference_falls_back_or_turns_off():
    assert A.house_conf({"infill": "250"}, A.PREFS_LEGACY)["infillPct"] == 12   # out of range: the base value
    assert A.house_conf({"infill": "250"})["infillPct"] is None        # default base is off: off
    assert R(infill="250")["infillPct"] is None                        # base is off: off
    assert R(pattern="wiggly")["pattern"] is None
    assert R(idleTemp="999")["idleTemp"] is None and R(idleTemp="220")["idleTemp"] == 220
    assert R(primeTower="yes")["primeTower"] == "1" and R(primeTower="off")["primeTower"] == "0"
    assert R(supports="maybe")["supports"] is None
    assert R(force={"seam_position": "Back", "nozzle_temperature": "220", "wall_loops": "2.5"})["force"] == {"seam_position": "back"}


# ---- safety rules (always on) ---------------------------------------------------------------
def test_new_whitelist_keys_are_checked():
    assert A.normalize("idle_temperature", "220") == {"value": "220"} and "error" in A.normalize("idle_temperature", "400")
    assert A.normalize("resolution", "0.02") == {"value": "0.02"} and "error" in A.normalize("resolution", "0.5")
    assert A.normalize("enable_arc_fitting", "off") == {"value": "disabled"}   # an enum since Orca 2.5
    assert A.normalize("support_top_z_distance", "0.25 mm") == {"value": "0.25"} and "error" in A.normalize("support_top_z_distance", "3")
    assert A.normalize("support_material_interface_fan_speed", "-1") == {"value": "-1"}
    assert A.TUNE["idle_temperature"]["filament"] and A.TUNE["support_material_interface_fan_speed"]["filament"]
    for k in ("support_interface_spacing", "tree_support_branch_distance_organic", "support_top_z_distance"):
        assert k in A.SUPPORT_KEYS


def test_flexi_keeps_the_new_support_keys_too():
    p = plan(PS, [row("support_top_z_distance", "0.3"), row("tree_support_branch_distance_organic", "3")], R(),
             flexi={"flexi": True, "why": "Flexi in title"})
    assert blocked(p, "support_top_z_distance") and blocked(p, "tree_support_branch_distance_organic")


def test_mixed_materials_block_one_temperature_but_not_an_all_heads_preference():
    mixed = dict(PS, filament_type=["PLA", "PETG"], filament_settings_id=["PLA", "PETG"])
    p = plan(mixed, [row("nozzle_temperature", "230")], R(idleTemp="220"))
    assert blocked(p, "nozzle_temperature")
    idle = next(r for r in p if r["key"] == "idle_temperature")
    assert idle["status"] == "apply" and idle["set"] == "220" and idle["allSlots"] and idle["filament"]


def test_conflicting_preferences_are_refused_on_save():
    assert "minimum layer" in A.house_conflict(R(minLayer="0.16", force={"layer_height": "0.12"}))
    assert "outer only" in A.house_conflict(R(brimGap="0.2", force={"brim_type": "brim_ears"}))
    assert A.house_conflict(R(brimGap="0.2", force={"brim_type": "no_brim"})) is None
    assert "Supports" in A.house_conflict(R(supports="ai", force={"enable_support": "1"}))
    _, _, err = A.house_from_message({"house": {"minLayer": "0.2", "force": {"layer_height": "0.12"}}})
    assert err and "minimum layer" in err
    _, _, err = A.house_from_message({"house": {"force": {"wall_loops": "2.5"}}})
    assert err and "Walls" in err


# ---- preferences -----------------------------------------------------------------------------
def test_pattern_is_its_own_preference():
    p = plan(PS, [row("sparse_infill_density", "20%"), row("sparse_infill_pattern", "grid")], R(pattern="gyroid"))
    assert applied(p, "sparse_infill_density") == "20%"              # infill off: the AI's density
    assert applied(p, "sparse_infill_pattern") == "gyroid" and blocked(p, "sparse_infill_pattern")
    assert "pattern is always gyroid" in A.model_system(R(pattern="gyroid"))


def test_forced_settings_replace_the_ai():
    rules = R(force={"seam_position": "back", "wall_loops": "3"})
    p = plan(PS, [row("seam_position", "aligned"), row("wall_loops", "3")], rules)
    assert applied(p, "seam_position") == "back" and blocked(p, "seam_position")
    assert applied(p, "wall_loops") == "3" and not blocked(p, "wall_loops")   # the AI agreed: quiet
    assert "seam_position back" in A.model_system(rules)


def test_forced_settings_never_override_the_safety_rules():
    flexi = {"flexi": True, "why": "Flexi in title"}
    p = plan(PS, [], R(force={"support_type": "normal(auto)", "support_on_build_plate_only": "1"}), flexi=flexi)
    assert applied(p, "support_type") is None and blocked(p, "support_type")
    ps = dict(PS, enable_support="1")
    p = plan(ps, [], R(force={"enable_support": "0"}), supportPaint=40)
    assert applied(p, "enable_support") is None and "painted" in blocked(p, "enable_support")[0]
    p = plan(ps, [], R(force={"enable_support": "0"}), supportPaint=0)
    assert applied(p, "enable_support") == "0"


def test_forced_brim_type_still_meets_the_brim_rule():
    p = plan(PS, [], R(brimGap="0.2", force={"brim_type": "no_brim"}))
    assert applied(p, "brim_type") == "no_brim" and applied(p, "brim_object_gap") is None


def test_prime_tower_always_off_drops_the_size_rows():
    p = plan(PS, [row("enable_prime_tower", "1"), row("prime_volume", "45")], R(primeTower="0", primeVolume="20"))
    assert applied(p, "enable_prime_tower") == "0" and blocked(p, "enable_prime_tower")
    assert applied(p, "prime_volume") is None and blocked(p, "prime_volume")
    assert "always off" in A.model_system(R(primeTower="0"))


def test_prime_tower_always_on_with_its_size():
    ps = dict(PS, enable_prime_tower="0")
    p = plan(ps, [row("enable_prime_tower", "0")], R(primeTower="1", primeVolume="20", ribLength="4", towerBrim="3"))
    assert applied(p, "enable_prime_tower") == "1"
    assert (applied(p, "prime_volume"), applied(p, "wipe_tower_extra_rib_length"), applied(p, "prime_tower_brim_width")) == ("20", "4", "3")
    p = plan(dict(ps, wipe_tower_wall_type="rectangle"), [], R(primeTower="1", ribLength="4"))
    assert applied(p, "wipe_tower_extra_rib_length") is None          # rib length only for rib walls


def test_idle_temperature_replaces_the_ai():
    p = plan(PS, [row("idle_temperature", "180")], R(idleTemp="220"))
    assert applied(p, "idle_temperature") == "220" and blocked(p, "idle_temperature")
    assert "idle_temperature 220" in A.model_system(R(idleTemp="220"))


def test_supports_follow_the_ai():
    rules = R(supports="ai")
    flexi = {"flexi": True, "why": "IXPatch is on the flexi designer list"}
    # flexi: off, whatever the AI or the project says
    p = plan(dict(PS, enable_support="1"), [row("enable_support", "1")], rules, flexi=flexi, supportPaint=0)
    assert applied(p, "enable_support") == "0"
    # AI says on, project has none: on, with the AI's own support settings
    p = plan(PS, [row("enable_support", "1"), row("support_threshold_angle", "40")], rules)
    assert applied(p, "enable_support") == "1" and applied(p, "support_threshold_angle") == "40"
    # AI says on, project has supports: the project's own support settings
    p = plan(dict(PS, enable_support="1"), [row("enable_support", "1"), row("support_threshold_angle", "40")], rules)
    assert applied(p, "support_threshold_angle") is None and "own support settings" in blocked(p, "support_threshold_angle")[0]
    # AI says off: off, unless the designer painted supports
    p = plan(dict(PS, enable_support="1"), [row("enable_support", "0")], rules, supportPaint=0)
    assert applied(p, "enable_support") == "0"
    p = plan(dict(PS, enable_support="1"), [row("enable_support", "0")], rules, supportPaint=12)
    assert applied(p, "enable_support") is None and blocked(p, "enable_support")
    # fixed support settings still apply when the project has supports
    p = plan(dict(PS, enable_support="1"), [row("enable_support", "1")], R(supports="ai", force={"support_top_z_distance": "0.25"}))
    assert applied(p, "support_top_z_distance") == "0.25"
    assert "YOU decide whether supports are needed" in A.model_system(rules)


def test_flexi_marked_no_supports_turns_painted_supports_off():
    p = plan(dict(PS, enable_support="1"), [], R(), flexi={"flexi": True, "why": "marked", "noSupports": True}, supportPaint=50)
    assert applied(p, "enable_support") == "0"


def test_prompt_states_only_the_preferences_that_are_on():
    sysp = A.model_system(R())
    assert "USER PREFERENCES: none" in sysp and "never below" not in sysp and "prime tower" not in sysp.lower().split("these keys")[0]
    assert "fixed for every file" not in sysp and "Parked heads" not in sysp

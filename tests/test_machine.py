"""Printer and filament context: any machine, from the active presets, with safe fallbacks."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_settings_advisor as A
from machines import BED_SLINGER, COREXY_ENCLOSED, TOOL_CHANGER, MACHINES

OFF = A.PREFS_OFF


def row(key, v):
    return {"key": key, "value": v, "set": v}


def plan(ps, rows, **h):
    return {r["key"]: r for r in A.plan_rows(ps, rows, {"rules": A.house_conf(h, OFF)})}


FACTS = {"ok": True, "size_mm": [120.0, 80.0], "height_mm": 60.0, "instances": 1, "meshes": 1, "triangles": 1000,
         "volume_cm3": 10, "solid_g_pla": 12, "area_cm2": 100, "paint": {"colors": 0}, "support_paint": {"painted_tris": 0},
         "overhang": {"steep_pct": 1, "flat_unsupported_pct": 0, "floating_instances": 0, "bed_contact_cm2": 50, "bed_contact_pct_of_footprint": 60}}


# ---- the context itself ---------------------------------------------------------------------
def test_context_for_each_machine_shape():
    b, c, t = (A.machine_context(m) for m in (BED_SLINGER, COREXY_ENCLOSED, TOOL_CHANGER))
    assert (b["heads"], b["mode"], b["nozzle"], b["bed"], b["height"]) == (1, "single material", 0.4, (220.0, 220.0), 250.0)
    assert b["max_speed"] == 200 and b["layer"] == (0.08, 0.28) and b["structure"] == "i3"
    assert (c["heads"], c["mode"], c["nozzle"], c["max_speed"]) == (1, "one nozzle, filament changer", 0.6, 600)
    assert c["accel"]["extruding"] == 20000 and c["layer"] == (0.12, 0.42)
    assert (t["heads"], t["mode"], t["filament_count"], t["bed"]) == (4, "multi-head", 4, (270.0, 270.0))
    assert [f["temp"] for f in c["filaments"]] == [(240, 280), (240, 280), (240, 275), (240, 275)]
    assert all(not x["assumed"] for x in (b, c, t)) and all(x["source"] == "project copy" for x in (b, c, t))


def test_single_nozzle_without_changer_means_manual_swaps():
    ps = dict(BED_SLINGER, filament_settings_id=["Generic PLA"] * 2, filament_type=["PLA"] * 2)
    ctx = A.machine_context(ps)
    assert ctx["mode"] == "one nozzle, manual filament swaps"
    assert any("swaps filament by hand" in l for l in A.printer_lines(ps, ctx))


def test_missing_values_fall_back_conservatively_and_say_so():
    ctx = A.machine_context({"filament_type": ["PLA"], "filament_settings_id": ["x"]})
    assert ctx["nozzle"] == 0.4 and ctx["max_speed"] == A.FALLBACK_SPEED and ctx["layer"] == (None, 0.3)
    assert ctx["filaments"][0]["temp"] == (190, 230) and ctx["filaments"][0]["temp_from"] == "type"
    text = " ".join(ctx["assumed"])
    for bit in ("nozzle diameter", "bed size", "max speed", "max layer height", "PLA"):
        assert bit in text
    unknown = A.machine_context({"filament_type": ["WOOD-MIX?"]})
    assert unknown["filaments"][0]["temp"] is None and "unknown material" in " ".join(unknown["assumed"])


def test_live_presets_win_over_the_copy():
    class P:
        def __init__(self, name, vals):
            self.name, self._v = name, vals

        def config_value(self, k):
            return self._v.get(k)

    class Bundle:
        def current_printer_preset(self):
            return P("Live Printer 0.8", {"nozzle_diameter": "0.8", "printable_area": "0x0,350x0,350x350,0x350",
                                          "printable_height": "400", "machine_max_speed_x": "300,200", "machine_max_speed_y": "280,200",
                                          "max_layer_height": "0.6", "min_layer_height": "0.2", "printer_model": "Live, Printer"})

        def current_filament_presets(self):
            return [P("Brand PETG", {"filament_type": "PETG", "nozzle_temperature_range_low": "230",
                                     "nozzle_temperature_range_high": "255", "filament_max_volumetric_speed": "18",
                                     "filament_vendor": '"Brand; Inc"'})]

    live = A.live_config(Bundle())
    ctx = A.machine_context(BED_SLINGER, live)
    assert ctx["source"] == "active presets" and ctx["printer"] == "Live Printer 0.8" and ctx["model"] == "Live, Printer"
    assert (ctx["nozzle"], ctx["bed"], ctx["max_speed"], ctx["layer"]) == (0.8, (350.0, 350.0), 280, (0.2, 0.6))
    f = ctx["filaments"][0]
    assert (f["name"], f["type"], f["temp"], f["mvs"], f["vendor"]) == ("Brand PETG", "PETG", (230, 255), 18.0, "Brand; Inc")
    # a broken bundle: the copy alone
    assert A.machine_context(BED_SLINGER, None)["source"] == "project copy"


def test_split_serialized():
    assert A.split_serialized("nozzle_diameter", "0.4,0.4") == ["0.4", "0.4"]
    assert A.split_serialized("filament_type", "PLA;PETG") == ["PLA", "PETG"]
    assert A.split_serialized("filament_settings_id", '"a;b";c') == ["a;b", "c"]
    assert A.split_serialized("printer_model", "A, B") == "A, B"
    assert A.split_serialized("nozzle_diameter", None) is None


# ---- values capped to the machine and the filament ------------------------------------------
def test_speeds_are_capped_to_the_printer():
    rows = [row("outer_wall_speed", "300"), row("travel_speed", "500")]
    b = plan(BED_SLINGER, rows)
    assert b["outer_wall_speed"]["set"] == "200" and "capped at 200" in b["outer_wall_speed"]["why"]
    assert b["travel_speed"]["set"] == "200" and b["outer_wall_speed"]["status"] == "apply"
    c = plan(COREXY_ENCLOSED, rows)
    assert c["outer_wall_speed"]["set"] == "300" and "capped" not in c["outer_wall_speed"]["why"]
    assert c["travel_speed"]["set"] == "500"


def test_layer_height_follows_the_nozzle():
    rows = [row("layer_height", "0.4")]
    assert plan(COREXY_ENCLOSED, rows)["layer_height"]["set"] == "0.4"            # 0.6 nozzle: fine
    b = plan(BED_SLINGER, rows)["layer_height"]
    assert b["set"] == "0.28" and "layer range" in b["why"]                           # 0.4 nozzle: capped
    assert plan(COREXY_ENCLOSED, [row("layer_height", "0.08")])["layer_height"]["set"] == "0.12"   # raised to the min
    assert plan(TOOL_CHANGER, [row("layer_height", "0.24")])["layer_height"]["set"] == "0.24"


def test_temperatures_stay_inside_the_filament_range():
    p = plan(BED_SLINGER, [row("nozzle_temperature", "250")])["nozzle_temperature"]
    assert p["status"] == "apply" and p["set"] == "230"
    same = plan(BED_SLINGER, [row("nozzle_temperature", "210")])["nozzle_temperature"]
    assert same["status"] == "same"
    # one material across slots: the tighter range wins
    abs_only = dict(COREXY_ENCLOSED, filament_type=["ABS"] * 4)
    assert plan(abs_only, [row("nozzle_temperature", "279")])["nozzle_temperature"]["set"] == "275"
    # unknown material and range: temperatures are not touched
    odd = {"filament_type": ["MYSTERY"], "filament_settings_id": ["x"]}
    assert plan(odd, [row("nozzle_temperature", "220")])["nozzle_temperature"]["status"] == "blocked"


def test_house_fixed_values_are_capped_too():
    p = plan(BED_SLINGER, [], force={"outer_wall_speed": "300"})
    assert p["outer_wall_speed"]["set"] == "200"


def test_idle_temperature_only_on_printers_with_several_heads():
    one = A.plan_rows(BED_SLINGER, [], {"rules": A.house_conf({"idleTemp": "200"}, OFF)})
    assert not [r for r in one if r["key"] == "idle_temperature"]
    many = A.plan_rows(TOOL_CHANGER, [], {"rules": A.house_conf({"idleTemp": "200"}, OFF)})
    assert [r["set"] for r in many if r["key"] == "idle_temperature"] == ["200"]
    assert "Parked heads" not in A.model_system(A.house_conf({"idleTemp": "200"}, OFF), A.machine_context(BED_SLINGER))
    assert "Parked heads" in A.model_system(A.house_conf({"idleTemp": "200"}, OFF), A.machine_context(TOOL_CHANGER))


# ---- the brief ---------------------------------------------------------------------------------
def test_brief_describes_each_machine():
    for name, ps in MACHINES.items():
        lines = A.model_brief_lines("part.3mf", FACTS, [], ps, {"n": 1, "of": 1})
        text = "\n".join(lines)
        assert "PRINTER (project copy): " + ps["printer_settings_id"] in text, name
        assert "MACHINE LIMITS: max speed" in text and "LIMITS (enforced after you answer" in text
        assert "MATERIAL HANDLING" in text and "max flow" in text and "range " in text
        assert "ASSUMED" not in text and "FIT:" not in text
    t = "\n".join(A.model_brief_lines("p", FACTS, [], TOOL_CHANGER, {"n": 1, "of": 1}))
    assert "4 extruders / tool heads, nozzle 0.4 mm" in t and "tool changes are automatic" in t
    c = "\n".join(A.model_brief_lines("p", FACTS, [], COREXY_ENCLOSED, {"n": 1, "of": 1}))
    assert "filament changer" in c and "max acceleration print 20000" in c and "nozzle_temperature 240-275 C" in c


def test_brief_flags_a_plate_that_does_not_fit():
    big = dict(FACTS, size_mm=[240.0, 100.0], height_mm=260.0)
    text = "\n".join(A.model_brief_lines("p", big, [], BED_SLINGER, {"n": 1, "of": 1}))
    assert "larger than the bed" in text and "above the printer's max height" in text
    assert "larger than the bed" not in "\n".join(A.model_brief_lines("p", big, [], COREXY_ENCLOSED, {"n": 1, "of": 1}))


def test_brief_states_assumptions():
    text = "\n".join(A.model_brief_lines("p", FACTS, [], {"filament_type": ["PLA"]}, {"n": 1, "of": 1}))
    assert "ASSUMED (missing from the presets)" in text and "nozzle 0.4 mm (assumed)" in text


def test_request_and_cache_key_follow_the_machine():
    g = {"name": "p", "facts": FACTS, "objects": [], "plate": {"n": 1, "of": 1}, "thumb": None, "thumb_name": None}
    keys = set()
    for ps in MACHINES.values():
        req = A.build_request(dict(g, ps=ps, machine=A.machine_context(ps)), A.house_conf({}, OFF), {"flexi": False}, "m")
        assert "MACHINE LIMITS" in req["text"] and "whatever printer" in req["system"]
        keys.add(req["key"])
    assert len(keys) == 3


def test_summary_is_json_safe():
    import json
    for ps in MACHINES.values():
        json.dumps(A.machine_summary(A.machine_context(ps)))


def test_gather_and_plan_end_to_end_on_each_machine(tmp_path):
    """A real (tiny) project copy per machine: gather -> brief -> plan, no Orca needed."""
    import json, zipfile
    from test_geometry import _object, CUBE_V, CUBE_T
    xml = ('<?xml version="1.0"?><model unit="millimeter"><resources>' + _object(1, CUBE_V, CUBE_T) +
           '</resources><build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 100 100 0"/></build></model>')
    for name, ps in MACHINES.items():
        p = tmp_path / (name + ".3mf")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("3D/3dmodel.model", xml)
            z.writestr("Metadata/project_settings.config", json.dumps(ps))
        g = A.gather(str(p), 0, name)
        assert g["facts"]["ok"] and g["machine"]["printer"] == ps["printer_settings_id"]
        req = A.build_request(g, A.rules_for_config({}), A.flexi_for(g, [], name), "m")
        assert "PRINTER (project copy)" in req["text"]
        rows = A.plan_rows(g["ps"], [row("outer_wall_speed", "400")], {"rules": A.rules_for_config({}), "machine": g["machine"]})
        want = str(int(min(400, g["machine"]["max_speed"])))
        assert [r["set"] for r in rows if r["key"] == "outer_wall_speed"] == [want], name

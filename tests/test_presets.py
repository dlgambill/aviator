"""Complete presets for the slicer's command line: following a saved preset's inherits chain
through the slicer's user, system and shipped profile folders. Fixture chains, no slicer needed.
Run with  python3 -m pytest tests
"""
import json, os, sys
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from aviator_companion import presets as P  # noqa: E402

U1 = "Snapmaker U1 (0.4 nozzle)"
STD = "0.20mm Standard @Snapmaker U1 (0.4 nozzle)"


def put(root, rel, j):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(j, f)
    return p


@pytest.fixture
def slicer(tmp_path):
    """A data folder like Snapmaker Orca's (%APPDATA%\\Snapmaker_Orca) and its shipped profiles."""
    data, res = str(tmp_path / "Snapmaker_Orca"), str(tmp_path / "install" / "resources" / "profiles")
    # The vendor's base files: one only in the shipped profiles, to resolve across folders.
    put(res, "Snapmaker/machine/fdm_common.json", {"type": "machine", "name": "fdm_common", "from": "system", "instantiation": "false",
                                                    "printable_height": "250", "nozzle_diameter": ["0.4"], "gcode_flavor": "klipper"})
    put(data, "system/Snapmaker/machine/fdm_U1.json", {"type": "machine", "name": "fdm_U1", "inherits": "fdm_common", "from": "system",
                                                        "instantiation": "false", "printable_height": "270", "printer_model": "Snapmaker U1"})
    put(data, f"system/Snapmaker/machine/{U1}.json", {"type": "machine", "name": U1, "inherits": "fdm_U1", "from": "system",
                                                       "instantiation": "true", "printable_area": ["0x0", "270x0", "270x270", "0x270"]})
    put(data, "system/Snapmaker/process/fdm_process_common.json", {"type": "process", "name": "fdm_process_common", "from": "system",
                                                                    "instantiation": "false", "layer_height": "0.2", "wall_loops": "2"})
    put(data, f"system/Snapmaker/process/{STD}.json", {"type": "process", "name": STD, "inherits": "fdm_process_common", "from": "system",
                                                        "instantiation": "true", "compatible_printers": [U1], "sparse_infill_density": "15%"})
    put(data, "system/Snapmaker/filament/Snapmaker PLA @U1 base.json", {"type": "filament", "name": "Snapmaker PLA @U1 base", "from": "system",
                                                                         "instantiation": "false", "filament_type": ["PLA"], "nozzle_temperature": ["210"]})
    put(data, "system/Snapmaker/filament/Snapmaker PLA @U1.json", {"type": "filament", "name": "Snapmaker PLA @U1", "inherits": "Snapmaker PLA @U1 base",
                                                                    "from": "system", "instantiation": "true", "compatible_printers": [U1]})
    # The user's own presets, as the slicer saves them: no "type", only what changed.
    user = os.path.join(data, "user", "default")
    m = put(user, "machine/My U1.json", {"name": "My U1", "inherits": U1, "from": "User", "printable_height": "265"})
    p = put(user, "process/My fine.json", {"name": "My fine", "inherits": STD, "from": "User", "layer_height": "0.12"})
    p2 = put(user, "process/My finer.json", {"name": "My finer", "inherits": "My fine", "from": "User", "wall_loops": "4",
                                             "compatible_printers": []})
    f = put(user, "filament/My PLA.json", {"name": "My PLA", "inherits": "Snapmaker PLA @U1", "from": "User", "nozzle_temperature": ["215"]})
    idx = P.Index([data, res])
    return type("S", (), {"data": data, "res": res, "index": idx, "machine": m, "process": p, "finer": p2, "filament": f})


def test_flatten_a_user_printer_through_three_folders(slicer):
    flat, sys_name = P.flatten(slicer.machine, "machine", slicer.index)
    assert flat["type"] == "machine" and flat["from"] == "User" and flat["name"] == "My U1"
    assert flat["inherits"] == U1 and sys_name == U1          # the command line compares this name
    assert flat["printable_height"] == "265"                   # the user's own value wins
    assert flat["printer_model"] == "Snapmaker U1"             # from fdm_U1 (system copy)
    assert flat["gcode_flavor"] == "klipper"                   # from fdm_common (shipped profiles)
    assert flat["printable_area"][1] == "270x0"


def test_flatten_a_system_preset_by_name(slicer):
    flat, sys_name = P.flatten(STD, "process", slicer.index)
    assert flat["from"] == "system" and flat["inherits"] == "" and sys_name == STD
    assert flat["layer_height"] == "0.2" and flat["compatible_printers"] == [U1]


def test_a_user_chain_names_the_nearest_system_preset(slicer):
    flat, sys_name = P.flatten(slicer.finer, "process", slicer.index)
    assert sys_name == STD and flat["inherits"] == STD
    assert flat["wall_loops"] == "4" and flat["layer_height"] == "0.12" and flat["sparse_infill_density"] == "15%"


def test_flatten_set_is_what_the_command_line_accepts(slicer, tmp_path):
    flat = P.flatten_set({"machine": "My U1", "process": "My finer", "filaments": ["My PLA", "My PLA"]}, slicer.index)
    assert flat["printer_system_name"] == U1
    assert flat["process"]["compatible_printers"] == [U1]      # empty in the user's file means "every printer"
    assert [f["nozzle_temperature"] for f in flat["filaments"]] == [["215"], ["215"]]
    files = P.write_set(flat, str(tmp_path / "out"))
    for p in [files["machine"], files["process"]] + files["filaments"]:
        j = json.load(open(p, encoding="utf-8"))
        assert j["type"] in P.TYPES and j["from"] in ("system", "User") and "name" in j


def test_a_process_for_another_printer_is_refused(slicer):
    put(slicer.data, "system/Snapmaker/process/0.20mm @Other.json", {"type": "process", "name": "0.20mm @Other", "from": "system",
                                                                    "compatible_printers": ["Other printer"]})
    idx = P.Index([slicer.data, slicer.res])
    with pytest.raises(P.PresetError, match="not made for the printer"):
        P.flatten_set({"machine": slicer.machine, "process": "0.20mm @Other"}, idx)


def test_missing_parent_and_loops_are_reported(slicer):
    put(slicer.data, "user/default/machine/Orphan.json", {"name": "Orphan", "inherits": "Gone printer", "from": "User"})
    put(slicer.data, "user/default/machine/A.json", {"name": "A", "inherits": "B", "from": "User"})
    put(slicer.data, "user/default/machine/B.json", {"name": "B", "inherits": "A", "from": "User"})
    idx = P.Index([slicer.data])
    with pytest.raises(P.PresetError, match="builds on 'Gone printer'"):
        P.flatten("Orphan", "machine", idx)
    with pytest.raises(P.PresetError, match="inherits from itself"):
        P.flatten("A", "machine", idx)
    with pytest.raises(P.PresetError, match="No machine preset named"):
        P.flatten("Nobody", "machine", idx)


def test_data_dir_of_a_preset_file(slicer):
    assert P.data_dir_of(slicer.machine) == os.path.abspath(slicer.data)
    assert P.data_dir_of(os.path.join(slicer.data, "system", "Snapmaker", "process", "x.json")) == os.path.abspath(slicer.data)
    assert P.data_dir_of(os.path.join(slicer.res, "x.json")) is None


def test_data_and_resource_folders_per_os():
    assert P.data_dirs(["Snapmaker_Orca"], {"APPDATA": "C:\\Users\\D\\AppData\\Roaming"}, "win32", "C:\\Users\\D") == ["C:\\Users\\D\\AppData\\Roaming\\Snapmaker_Orca"]
    assert P.data_dirs(["OrcaSlicer"], {}, "darwin", "/Users/d") == ["/Users/d/Library/Application Support/OrcaSlicer"]
    assert P.data_dirs(["OrcaSlicer"], {}, "linux", "/home/d") == ["/home/d/.config/OrcaSlicer"]
    assert P.resource_dirs("C:\\Program Files\\Snapmaker_Orca\\snapmaker-orca.exe", "win32")[0] == "C:\\Program Files\\Snapmaker_Orca\\resources\\profiles"
    assert P.resource_dirs("/Applications/OrcaSlicer.app", "darwin") == ["/Applications/OrcaSlicer.app/Contents/Resources/profiles"]
    assert P.resource_dirs("flatpak:io.x") == []


def test_lost_settings_compares_what_another_slicer_kept(slicer):
    flat = P.flatten_set({"machine": "My U1", "process": "My fine", "filaments": ["My PLA"]}, slicer.index)
    ps = {}
    for part in [flat["machine"], flat["process"]]:
        ps.update({k: v for k, v in part.items()})
    ps.update({k: v for k, v in flat["filaments"][0].items() if k not in ps})
    assert P.lost_settings(flat, ps) == ([], [])
    ps2 = dict(ps)
    del ps2["gcode_flavor"]
    ps2["layer_height"] = "0.2"
    ps2["nozzle_temperature"] = ["210"]
    assert P.lost_settings(flat, ps2) == (["gcode_flavor"], ["layer_height", "nozzle_temperature"])
    ps3 = dict(ps, layer_height="0.120")                        # the same number, written another way
    assert P.lost_settings(flat, ps3) == ([], [])

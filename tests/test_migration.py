"""Settings saved under the plugin's old name ("AI Settings Advisor") carry over to Aviator.

Orca keys capability settings by plugin file and capability name, so the renamed plugin starts
with an empty config; on its first load it copies the old entry from orca_plugins/config.json.
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aviator as A
from test_flight import FakeOrca

OLD = {"api_key": "sk-ant-" + "o" * 30, "model": "claude-sonnet-5-5", "flexiDesigners": ["Some Designer"]}


def orca25(*entries):
    """config.json the way OrcaSlicer 2.5 writes it."""
    return {"config": [{"plugin_key": k, "capability": n, "capability_type": "script", "plugin_version": v, "cap_config": c}
                       for k, n, v, c in entries]}


def test_plugin_key_is_the_file_stem():
    assert A.plugin_key_for("/x/orca_plugins/aviator/aviator.py") == "aviator"
    assert A.plugin_key_for("C:/p/ai_settings_advisor.py") == "ai_settings_advisor"
    assert A.plugin_key_for("/p/my plugin (1).py") == "myplugin1"


def test_old_entry_is_found_until_aviator_has_its_own():
    root = orca25(("ai_settings_advisor", "AI Settings Advisor", "0.3.1", OLD),
                  ("other", "Something else", "1.0", {"provider": "openai", "keys": {}}))
    assert A.stored_settings(root) == ("AI Settings Advisor", OLD)
    assert A.legacy_settings(root, "aviator") == OLD
    mine = {"provider": "gemini", "keys": {"gemini": "k"}, "house": {}}
    root["config"].append({"plugin_key": "aviator", "capability": "Aviator", "capability_type": "script", "cap_config": mine})
    assert A.stored_settings(root, plugin_key="aviator") == ("Aviator", mine)
    assert A.legacy_settings(root, "aviator") is None                       # Aviator's own wins: nothing to migrate
    assert A.stored_settings({"config": []}) == (None, None)
    assert A.legacy_settings(None) is None


def test_own_plugin_key_is_preferred():
    a = {"provider": "openai", "keys": {"openai": "x"}, "house": {}}
    b = {"provider": "gemini", "keys": {"gemini": "y"}, "house": {}}
    root = orca25(("aviator-copy", "Aviator", "0.5.0", a), ("aviator", "Aviator", "0.5.0", b))
    assert A.stored_settings(root, plugin_key="aviator")[1] == b


def test_load_time_reads_follow_the_old_settings(tmp_path):
    plugins = tmp_path / "orca_plugins"
    (plugins / "aviator").mkdir(parents=True)
    f = str(plugins / "aviator" / "aviator.py")
    lib = str(tmp_path / "Old Library")
    (plugins / "config.json").write_text(json.dumps(orca25(
        ("ai_settings_advisor", "AI Settings Advisor", "0.4.0", {"provider": "openai", "keys": {"openai": "sk-x"}, "house": {}, "libraryDir": lib}))))
    assert A.saved_provider(f) == "openai"
    assert A.saved_library_dir(f) == lib
    (plugins / "config.json").write_text(json.dumps(orca25(("ai_settings_advisor", "AI Settings Advisor", "0.3.1", OLD))))
    assert A.saved_provider(f) == "anthropic"                               # 0.3.x had Claude only
    assert A.saved_library_dir(f) == A.library_dir({})


def test_migrate_config_runs_once():
    c, moved = A.migrate_config({}, OLD, "")
    assert moved and c["migratedFrom"] == "AI Settings Advisor" and c["api_key"] == OLD["api_key"]
    assert A.key_for(c, "anthropic", {}) == (OLD["api_key"], "saved")
    assert A.model_for(c, "anthropic") == "claude-sonnet-5-5"
    assert A.prefs_base(c) is A.PREFS_OFF                                  # 0.7: no fixed rules carried over
    assert A.migrate_config({"provider": "gemini"}, OLD, "0.5.0") == ({"provider": "gemini"}, False)
    assert A.migrate_config({}, OLD, "0.5.0") == ({}, False)               # reset to defaults later: not refilled
    assert A.migrate_config({}, None, "") == ({}, False)
    c["keys"] = {"x": 1}
    assert "keys" not in OLD                                                # a copy, not the old dict


def test_first_load_copies_the_old_settings(tmp_path, monkeypatch):
    import importlib.util
    fake = FakeOrca(str(tmp_path))
    monkeypatch.setitem(sys.modules, "orca", fake.module)
    spec = importlib.util.spec_from_file_location("aviator_migrate", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "aviator.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    lib = str(tmp_path / "Lib")
    old = {"provider": "gemini", "keys": {"gemini": "AIza" + "g" * 35}, "house": {"infill": "15"}, "libraryDir": lib}
    monkeypatch.setattr(mod, "read_plugin_config", lambda f: orca25(("ai_settings_advisor", "AI Settings Advisor", "0.4.0", old)))
    mod.AviatorPlugin().register_capabilities()
    assert fake.permissions["network"] == ["https://generativelanguage.googleapis.com"]
    assert fake.permissions["fs_readwrite"] == [lib + "/*"]
    cap = mod.Aviator()
    cap.on_load()
    c = json.loads(cap.get_config())
    assert c["keys"] == old["keys"] and c["house"] == old["house"] and c["libraryDir"] == lib
    assert c["migratedFrom"] == "AI Settings Advisor"
    c["house"] = {"infill": "20"}
    cap.save_config(json.dumps(c))
    cap2 = mod.Aviator()                                                    # a later load: own settings stay
    cap2._fake_cfg = cap.get_config()
    cap2.on_load()
    assert json.loads(cap2.get_config())["house"] == {"infill": "20"}

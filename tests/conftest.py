"""Every test runs away from the real computer: no real user profile, settings folder, installed
slicer or running program is seen. A test that wants one of those passes its own fakes.

What is redirected into the test's temporary folder: the home folder (HOME, USERPROFILE), the
Windows profile and program folders (APPDATA, LOCALAPPDATA, ProgramFiles...), XDG_CONFIG_HOME, the
companion's settings file, the fixed system folders slicer detection searches, the PATH lookup
for slicer programs, and the "is that slicer open?" check. AI keys in the environment are removed.
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


@pytest.fixture(autouse=True)
def away_from_this_computer(tmp_path_factory, monkeypatch):
    base = tmp_path_factory.mktemp("computer")
    home = base / "home"
    for d in ("home", "home/AppData/Roaming", "home/AppData/Local", "home/.config", "Program Files", "Program Files (x86)",
              "Applications", "flatpak"):
        (base / d).mkdir(parents=True, exist_ok=True)
    env = {"HOME": str(home), "USERPROFILE": str(home), "APPDATA": str(home / "AppData" / "Roaming"),
           "LOCALAPPDATA": str(home / "AppData" / "Local"), "XDG_CONFIG_HOME": str(home / ".config"),
           "ProgramFiles": str(base / "Program Files"), "ProgramW6432": str(base / "Program Files"),
           "ProgramFiles(x86)": str(base / "Program Files (x86)"),
           "AVIATOR_COMPANION_CONFIG": str(base / "profile" / "companion.json")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    try:
        from aviator_companion import slicers
    except ImportError:
        return base
    monkeypatch.setattr(slicers, "SYSTEM_ROOTS", {"win": [str(base / "Program Files")], "mac": [str(base / "Applications")],
                                                  "flatpak": [str(base / "flatpak")]})
    monkeypatch.setattr(slicers, "_which", lambda name: None)
    monkeypatch.setattr(slicers, "running", lambda *a, **k: False)
    return base

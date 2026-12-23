"""Aviator companion: Flight for slicers without OrcaSlicer's plugin system.

Snapmaker Orca, Flash Studio (Orca-Flashforge), Bambu Studio and OrcaSlicer before 2.5 cannot
load the Aviator plugin. The companion runs beside them as its own small program: point it at a
3MF project, press Flight, review the settings sheet, and it writes an optimized copy into the
Aviator library with the settings embedded as edits, then opens that copy in your slicer.

Everything that decides what to change (measurement, brief, providers, safety and house rules,
validation, library records, geometry fingerprint) comes from aviator.py, the same file the
plugin installs. This package adds only what a standalone program needs: a settings file,
slicer detection and launch, writing the 3MF copy, a command line and a small window.
"""
import os
import sys

# The companion runs outside Orca: make sure aviator.py never picks up some other package that
# happens to be called "orca" (a None entry makes "import orca" fail, so the core sees orca = None).
if "orca" not in sys.modules:
    sys.modules["orca"] = None

try:
    import aviator as core  # noqa: F401  (aviator.py beside this package, or inside the .pyz)
except ImportError:  # running from a checkout with another working directory
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import aviator as core  # noqa: F401

COMPANION_VERSION = core.PLUGIN_VERSION  # one version for the plugin and the companion

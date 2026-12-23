"""The companion's settings file, in the user's profile.

Same layout as the plugin's saved settings (provider, keys, models, house, flexiDesigners,
libraryDir, autoSave), so every core helper that reads plugin settings reads these unchanged,
plus companion-only entries:

    "slicer":  {"flavor": "snapmaker", "path": "C:\\Program Files\\Snapmaker_Orca\\snapmaker-orca.exe"}
    "presets": {"machine": "...json", "process": "...json", "filaments": ["...json"]}   (STL/STEP import)

API keys are stored in this file in plain text, not encrypted. On macOS and Linux the file is
created readable by the owner only; on Windows it inherits the profile folder's permissions.
"""
import json
import ntpath
import os
import posixpath
import sys

from . import core

FILE_NAME = "companion.json"


def config_dir(env=None, platform=None, home=None):
    """The settings folder for that OS. Paths are built with that OS's own separators, so the
    answer for macOS or Linux is the same whichever computer asks (the tests run on all three)."""
    env = os.environ if env is None else env
    platform = platform or sys.platform
    home = home or os.path.expanduser("~")
    if platform.startswith("win"):
        base = env.get("APPDATA") or ntpath.join(home, "AppData", "Roaming")
        return ntpath.join(base, "Aviator")
    if platform == "darwin":
        return posixpath.join(home, "Library", "Application Support", "Aviator")
    return posixpath.join(env.get("XDG_CONFIG_HOME") or posixpath.join(home, ".config"), "aviator")


def config_path(env=None, platform=None, home=None):
    env = os.environ if env is None else env
    d = config_dir(env, platform, home)
    pm = ntpath if (platform or sys.platform).startswith("win") else posixpath
    return env.get("AVIATOR_COMPANION_CONFIG") or pm.join(d, FILE_NAME)


def load(path=None):
    path = path or config_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            c = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f"Could not read the settings file {path}: {e}") from None
    return c if isinstance(c, dict) else {}


def save(c, path=None):
    path = path or config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(c, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    return path


def work_dir(path=None):
    """Scratch folder beside the settings file (imported STL/STEP projects)."""
    d = os.path.join(os.path.dirname(path or config_path()), "work")
    os.makedirs(d, exist_ok=True)
    return d


def cache_file(path=None):
    return os.path.join(os.path.dirname(path or config_path()), "answers.json")


def load_cache(path=None):
    try:
        with open(cache_file(path), "r", encoding="utf-8") as f:
            j = json.load(f)
        return j if isinstance(j, list) else []
    except (OSError, ValueError):
        return []


def save_cache(items, path=None):
    p = cache_file(path)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(items[-core.CACHE_MAX:], f)
    except OSError:
        pass


# ---- edits (shared by the command line and the window) ------------------------------------
SIMPLE = {
    "provider": "AI provider: anthropic, gemini or openai",
    "model": "model for the current provider (any name the provider lists)",
    "library": "library folder for optimized copies",
    "slicer": "path of your slicer's program file",
    "flavor": "slicer flavor: orca, snapmaker, flashforge or bambu",
    "flexi": "comma-separated designers whose models keep their own supports",
    "preset": "a ready-made set of house rules to load: " + ", ".join(core.PRESETS),
    "house.<rule>": "one house rule (" + ", ".join(core.PREF_KEYS) + "); blank turns it off",
    "force.<key>": "a setting fixed for every file (" + ", ".join(core.FORCE_BY_KEY) + ")",
}


def set_value(c, name, value):
    """Apply one 'config set NAME VALUE'. Returns c, or raises ValueError with a readable reason."""
    from . import slicers
    v = str(value or "").strip()
    if name == "provider":
        if v not in core.PROVIDERS:
            raise ValueError(f"provider must be one of {', '.join(core.PROVIDERS)}")
        c["provider"] = v
    elif name == "model":
        if not core.MODEL_RE.match(v):
            raise ValueError("that is not a model name")
        prov = core.provider_of(c.get("provider"))
        c.setdefault("models", {})[prov] = v
    elif name == "library":
        err = core.check_library_dir(v)
        if err:
            raise ValueError(err)
        c["libraryDir"] = v
    elif name == "slicer":
        if v and not os.path.exists(v):
            raise ValueError(f"{v} does not exist")
        s = c.setdefault("slicer", {})
        s["path"] = v
        if v and not s.get("flavor"):
            s["flavor"] = slicers.flavor_of_path(v) or "orca"
    elif name == "flavor":
        if v not in slicers.FLAVORS:
            raise ValueError(f"flavor must be one of {', '.join(slicers.FLAVORS)}")
        c.setdefault("slicer", {})["flavor"] = v
    elif name == "flexi":
        c["flexiDesigners"] = [x.strip() for x in v.split(",") if x.strip()]
    elif name == "preset":
        if v not in core.PRESETS:
            raise ValueError(f"preset must be one of {', '.join(core.PRESETS)}")
        p = core.PRESETS[v]
        _save_house(c, p["house"], p["flexi"] or c.get("flexiDesigners") or [])
    elif name.startswith("house."):
        k = name[6:]
        if k not in core.PREF_KEYS:
            raise ValueError(f"house rules are: {', '.join(core.PREF_KEYS)}")
        h = core.house_view(c)["house"]
        h[k] = v
        _save_house(c, h, c.get("flexiDesigners") or [])
    elif name.startswith("force."):
        k = name[6:]
        if k not in core.FORCE_BY_KEY:
            raise ValueError(f"fixed settings are: {', '.join(core.FORCE_BY_KEY)}")
        h = core.house_view(c)["house"]
        h["force"] = {**h["force"], k: v}
        _save_house(c, h, c.get("flexiDesigners") or [])
    else:
        raise ValueError(f"unknown setting {name!r}; one of: {', '.join(SIMPLE)}")
    return c


def _save_house(c, house, flexi):
    """Check house rules the same way the plugin's Settings page does, then keep them."""
    h, fl, err = core.house_from_message({"house": house, "flexi": flexi})
    if err:
        raise ValueError(err)
    c["house"], c["flexiDesigners"] = h, fl


def set_key(c, provider, key):
    prov = core.provider_of(provider)
    if provider not in core.PROVIDERS:
        raise ValueError(f"provider must be one of {', '.join(core.PROVIDERS)}")
    key = str(key or "").strip()
    keys = c.setdefault("keys", {})
    if key:
        pat = core.KEY_RES.get(prov)
        if pat is not None and not pat.match(key):
            raise ValueError(f"that does not look like a {core.PROVIDERS[prov]['label']} key")
        keys[prov] = key
    else:
        keys.pop(prov, None)
    return c


def view(c, env=None):
    """What 'config show' prints: never a key, only whether one is set and its last four characters."""
    prov = core.provider_of(c.get("provider"))
    s = c.get("slicer") or {}
    return {
        "provider": prov,
        "providers": [{"id": p["id"], "key": (f"set (…{p['key_tail']}, {p['key_source']})" if p["key_set"] else "not set"), "model": p["model"]}
                      for p in core.provider_views(c, env)],
        "library": core.library_dir(c),
        "slicer": s.get("path") or "(detected automatically)",
        "flavor": s.get("flavor") or "(from the file)",
        "house": core.house_view(c),
        "flexiDesigners": c.get("flexiDesigners") or [],
    }

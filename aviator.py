# /// script
# requires-python = ">=3.12"
# dependencies = []
#
# [tool.orcaslicer.plugin]
# name = "Aviator"
# description = "Press Flight to measure the plate, ask Claude, Gemini or OpenAI which settings it needs, apply the ones you tick, and keep an optimized copy in your library."
# author = "Danny Gambill"
# version = "0.8.3"
# ///
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Danny Gambill. See LICENSE.
"""Aviator - an OrcaSlicer 2.5 plugin.

One file, Python standard library only, nothing else to install or run:

  1. "Flight" writes a copy of the open project (unsaved edits included)
     to this plugin's own folder. The original project is never touched.
  2. The copy is measured: plate size, tallest part against its base, how much
     surface overhangs, floating undersides, bed contact, painted colors,
     painted supports, solid volume. The plate render Orca saves in the copy is
     sent too, so the model can see the shape.
  3. That brief, plus the settings Orca would slice with right now and the
     filament in each slot, goes to the chosen AI (Claude, Gemini or OpenAI)
     with your own API key. Nothing is
     sent until you press the button, and never the mesh itself.
     The printer and filament context (bed, nozzle, tool heads, speed and layer
     limits, each filament's temperature range and flow) is read from the active
     Orca presets, so it works on any printer.
  4. The AI first analyzes the model (what it is, its use, what matters, what
     could fail), then decides every area from that analysis: layers, walls,
     infill, supports, adhesion, surface, speeds, material. The answer comes
     back as a settings sheet. Safety rules (flexi and painted supports) and
     any house rules the person set are enforced here in code, and every value is checked against a whitelist of keys and
     ranges, then capped to the printer's and the filament's limits, before it
     can be applied.
  5. "Apply" writes the ticked rows into the active process / filament presets
     through Orca's normal setting-change path. They stay unsaved edits until
     you save the preset, so every change is visible and revertible in Orca.
  6. After Apply, a 3MF copy of the project with those settings embedded goes
     into the optimized library folder (Settings), beside a JSON record of what
     changed, why, which AI decided it, when, and the model's geometry
     fingerprint. The user's own file is never written.
  7. The fingerprint (vertex sets, order and placement independent) spots a
     model that is already in the library: the panel offers the saved copy or
     its settings, and Flight reuses them without a new AI call.

"Flight" in the panel runs steps 1 to 4; the "Flight" script action does the
same from the Plugins dialog or the Speed Dial.

Threading: one worker owns the panel, the HTTP call and the preset edits.
When Orca starts, on_load docks the panel and starts that worker as a thread of
the plugin's own (Settings > "Open Aviator when Orca starts", on by default;
Orca asks once to let the plugin start threads). Pressed from the Plugins
dialog, the Script worker (execute) is that worker instead. on_message runs on
the UI thread and only does what must happen there (export the project copy,
read the project path) before handing work to the worker through a queue.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import queue
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

try:
    import orca
except ImportError:  # imported by the offline tests
    orca = None

PLUGIN_VERSION = "0.8.3"
PROMPT_VERSION = "aviator 0.4"  # 0.4: analysis first, a full plan across every area, preferences only when set

API_DEFAULT = "https://api.anthropic.com"
API_VERSION = "2023-06-01"
TIMEOUT_S = 150
CACHE_MAX = 60
MAX_SETTINGS = 36  # rows one answer may hold: a full plan across every decision area
MAX_OUTPUT_TOKENS = 16000  # room for the model's own reasoning; only what is used is billed

# Provider menus. Prices are USD per million tokens (input, output), standard paid tier, as each
# provider's own pricing page listed them on 2026-12-24; only used for the cost line, shown as an
# estimate. None = the provider lists no price, so no estimate is shown rather than a guess.
# "later": [(first day "YYYY-MM-DD", in, out), ...] - a price change the provider has announced.
PROVIDERS = {
    "anthropic": {
        "label": "Claude (Anthropic)", "short": "Anthropic", "host": "https://api.anthropic.com",
        "env": ("ANTHROPIC_API_KEY",), "placeholder": "sk-ant-...",
        "default": "claude-sonnet-5-5",
        "models": {
            "claude-sonnet-5-5": {"label": "Claude Sonnet 5.5 (recommended)", "in": 2, "out": 10},
            "claude-sonnet-5-6": {"label": "Claude Sonnet 5.6", "in": 2, "out": 10},
            "claude-haiku-5-5": {"label": "Claude Haiku 5.5 (cheapest)", "in": 0.1, "out": 0.5},
            "claude-opus-5-6": {"label": "Claude Opus 5.6 (most thorough)", "in": 4, "out": 20},
        },
    },
    "gemini": {
        "label": "Gemini (Google)", "short": "Gemini", "host": "https://generativelanguage.googleapis.com",
        "env": ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "placeholder": "AIza...",
        "default": "gemini-3.8-flash",
        "models": {
            "gemini-3.8-flash": {"label": "Gemini 3.8 Flash (recommended)", "in": 0.75, "out": 3.75,
                                 "later": [("2027-01-01", 1.5, 7.5)]},
            "gemini-3.5-flash-lite": {"label": "Gemini 3.5 Flash-Lite (cheapest)", "in": 0.3, "out": 2.5},
            "gemini-4-argon": {"label": "Gemini 4 Argon (most thorough)", "in": None, "out": None},
        },
    },
    "openai": {
        "label": "OpenAI", "short": "OpenAI", "host": "https://api.openai.com",
        "env": ("OPENAI_API_KEY",), "placeholder": "sk-...",
        "default": "gpt-6.2-sol",
        "models": {
            "gpt-6.2-sol": {"label": "GPT-6.2 Sol (recommended)", "in": 2, "out": 10},
            "gpt-6.1-terra": {"label": "GPT-6.1 Terra (faster)", "in": 1, "out": 5},
            "gpt-6-luna": {"label": "GPT-6 Luna (cheapest)", "in": 0.1, "out": 0.5},
            "gpt-6.3-astra": {"label": "GPT-6.3 Astra (most thorough)", "in": 8, "out": 40},
        },
    },
}
PROVIDER_DEFAULT = "anthropic"
MODELS = PROVIDERS["anthropic"]["models"]   # kept for older callers
MODEL_DEFAULT = PROVIDERS["anthropic"]["default"]
KEY_RE = re.compile(r"^sk-ant-[A-Za-z0-9_-]{20,}$")
KEY_RES = {
    "anthropic": KEY_RE,
    "openai": re.compile(r"^sk-[A-Za-z0-9_-]{20,}$"),
    "gemini": re.compile(r"^[A-Za-z0-9_.-]{20,}$"),   # Google keys are usually AIza..., but do not insist
}
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,99}$")


# =============================================================================
# 3MF geometry
# =============================================================================
MAX_BYTES = 160 * 1024 * 1024  # uncompressed XML across all mesh files
STEEP_DEG = 60   # normal angle from straight down; < 60 = leans more than 30 deg past vertical (Orca's default support threshold)
FLAT_DEG = 10    # faces this close to horizontal, pointing down, are undersides
SHALLOW_DEG = 45 # upward faces flatter than this (but not flat) show layer steps most
BED_EPS = 0.3    # mm above the lowest point still counts as touching the bed
IDENTITY = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0, 0, 0, 0]

_OBJECT_RE = re.compile(rb"<object\b([^>]*)>(.*?)</object>", re.S)
_VERT_FAST = re.compile(rb'<vertex x="([^"]*)" y="([^"]*)" z="([^"]*)"')
_TRI_FAST = re.compile(rb'<triangle v1="(\d+)" v2="(\d+)" v3="(\d+)"([^>]*)>')
_VERT_TAG = re.compile(rb"<vertex\s([^>]*)>")
_TRI_TAG = re.compile(rb"<triangle\s([^>]*)>")
_COMPONENT_RE = re.compile(rb"<component\s([^>]*)>")
_ITEM_RE = re.compile(rb"<item\s([^>]*)>")
_META_RE = re.compile(r'<metadata name="([^"]+)">([^<]*)</metadata>')


def _attr(tag: bytes, name: str):
    m = re.search(rb"(?:^|\s)" + re.escape(name.encode()) + rb"=(\"([^\"]*)\"|'([^']*)')", tag)
    if not m:
        return None
    v = m.group(2) if m.group(2) is not None else m.group(3)
    return v.decode("utf-8", "replace")


def parse_transform(s):
    if not s:
        return None
    try:
        n = [float(x) for x in str(s).split()]
    except ValueError:
        return None
    return n if len(n) == 12 else None


def compose(P, C):
    """child C then parent P: p'' = (p*C + tc)*P + tp (3x4 row-major lists)."""
    a00, a01, a02, a10, a11, a12, a20, a21, a22, ax, ay, az = C
    b00, b01, b02, b10, b11, b12, b20, b21, b22, bx, by, bz = P
    return [
        a00 * b00 + a01 * b10 + a02 * b20, a00 * b01 + a01 * b11 + a02 * b21, a00 * b02 + a01 * b12 + a02 * b22,
        a10 * b00 + a11 * b10 + a12 * b20, a10 * b01 + a11 * b11 + a12 * b21, a10 * b02 + a11 * b12 + a12 * b22,
        a20 * b00 + a21 * b10 + a22 * b20, a20 * b01 + a21 * b11 + a22 * b21, a20 * b02 + a21 * b12 + a22 * b22,
        ax * b00 + ay * b10 + az * b20 + bx, ax * b01 + ay * b11 + az * b21 + by, ax * b02 + ay * b12 + az * b22 + bz,
    ]


def parse_model(data: bytes) -> dict:
    """One .model document -> {metadata, objects: {id: {mesh, components}}, build: [...]}."""
    out = {"metadata": {}, "objects": {}, "build": []}
    rpos = data.find(b"<resources")
    head = data[: rpos if rpos > 0 else 4000].decode("utf-8", "replace")
    for m in _META_RE.finditer(head):
        out["metadata"][m.group(1)] = m.group(2)
    for om in _OBJECT_RE.finditer(data):
        oid = _attr(om.group(1), "id")
        body = om.group(2)
        obj = {"id": oid, "mesh": None, "components": []}
        if b"<vertex" in body:
            # Plain lists, standard library only (Orca's plugin installer has no package index).
            verts = _VERT_FAST.findall(body)
            if verts:
                V = [(float(x), float(y), float(z)) for x, y, z in verts]
            else:  # attributes in another order: slower generic path
                V = [tuple(float(_attr(t, k) or 0) for k in ("x", "y", "z")) for t in _VERT_TAG.findall(body)]
            tris = _TRI_FAST.findall(body)
            painted, sup, paint = 0, 0, {}
            if tris:
                T = [(int(a), int(b), int(c)) for a, b, c, _ in tris]
                rests = (t[3] for t in tris)
            else:
                tags = _TRI_TAG.findall(body)
                T = [tuple(int(_attr(t, k) or 0) for k in ("v1", "v2", "v3")) for t in tags]
                rests = tags
            for rest in rests:
                if not rest or rest.strip() in (b"/", b""):
                    continue
                # Bambu/Orca paint faces with paint_color, Prusa with slic3rpe:mmu_segmentation;
                # supports with paint_supports / slic3rpe:custom_supports.
                pc = _attr(rest, "paint_color") or _attr(rest, "slic3rpe:mmu_segmentation")
                if pc:
                    painted += 1
                    paint[pc] = paint.get(pc, 0) + 1
                if _attr(rest, "paint_supports") or _attr(rest, "slic3rpe:custom_supports"):
                    sup += 1
            if T and V:
                obj["mesh"] = {"verts": V, "tris": T, "paint": paint, "painted": painted, "supPainted": sup}
        for c in _COMPONENT_RE.findall(body):
            obj["components"].append({
                "objectid": _attr(c, "objectid"),
                "path": _attr(c, "p:path"),
                "transform": parse_transform(_attr(c, "transform")) or IDENTITY,
            })
        out["objects"][oid] = obj
    for it in _ITEM_RE.findall(data):
        out["build"].append({
            "objectid": _attr(it, "objectid"),
            "path": _attr(it, "p:path"),
            "transform": parse_transform(_attr(it, "transform")) or IDENTITY,
            "printable": _attr(it, "printable"),
        })
    return out


_COS_STEEP = math.cos(math.radians(STEEP_DEG))
_COS_FLAT = math.cos(math.radians(FLAT_DEG))
_COS_SHALLOW = math.cos(math.radians(SHALLOW_DEG))


def measure(mesh: dict, M) -> dict:
    """Measure one mesh placed by a 3x4 transform. Port of mesh3mf.js measure(), standard library only.

    verts: [(x, y, z)], tris: [(v1, v2, v3)]. The transform is row-vector style,
    p' = p @ R + t, with R the first nine numbers row-major and t the last three.
    """
    V, T = mesh["verts"], mesh["tris"]
    r00, r01, r02, r10, r11, r12, r20, r21, r22, tx, ty, tz = (float(v) for v in M[:12])
    X = [x * r00 + y * r10 + z * r20 + tx for x, y, z in V]
    Y = [x * r01 + y * r11 + z * r21 + ty for x, y, z in V]
    Z = [x * r02 + y * r12 + z * r22 + tz for x, y, z in V]
    mnx, mny, mnz = min(X), min(Y), min(Z)
    mxx, mxy, mxz = max(X), max(Y), max(Z)
    nv = len(V)
    cos_steep, cos_flat = _COS_STEEP, _COS_FLAT
    bed_z = mnz + BED_EPS
    sqrt = math.sqrt
    area = vol6 = steep = flat = flat_bed = mild = up_flat = shallow = 0.0
    cos_shallow = _COS_SHALLOW
    ntri = 0
    for a, b, c in T:
        if a >= nv or b >= nv or c >= nv or a < 0 or b < 0 or c < 0:
            continue
        ntri += 1
        ax, ay, az = X[a], Y[a], Z[a]
        ux, uy, uz = X[b] - ax, Y[b] - ay, Z[b] - az
        vx, vy, vz = X[c] - ax, Y[c] - ay, Z[c] - az
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        ln = sqrt(nx * nx + ny * ny + nz * nz)
        if ln <= 1e-9:
            continue
        ar = ln / 2
        area += ar
        vol6 += ax * nx + ay * ny + az * nz
        dz = nz / ln
        if dz < 0:
            if -dz >= cos_flat:
                if az <= bed_z and Z[b] <= bed_z and Z[c] <= bed_z:
                    flat_bed += ar
                else:
                    flat += ar
            elif -dz > cos_steep:
                steep += ar
            else:
                mild += ar
        elif dz >= cos_flat:
            up_flat += ar
        elif dz >= cos_shallow:
            shallow += ar
    return {
        "minx": mnx, "miny": mny, "minz": mnz,
        "maxx": mxx, "maxy": mxy, "maxz": mxz,
        "area": area, "volume": abs(vol6 / 6),
        "steep": steep, "flat": flat, "flatBed": flat_bed, "mild": mild,
        "upFlat": up_flat, "shallow": shallow, "tris": ntri,
    }


def plates_from_model_settings(xml: str) -> dict:
    """Metadata/model_settings.config -> {plates: [{id, objects}], names: {id: name}, extruders: {id: n}}."""
    t = str(xml or "")
    names, extruders = {}, {}
    for m in re.finditer(r'<object\s+id="(\d+)"[^>]*>(.*?)</object>', t, re.S):
        nm = re.search(r'<metadata key="name" value="([^"]*)"', m.group(2))
        if nm:
            names[m.group(1)] = nm.group(1)
        ex = re.search(r'<metadata key="extruder" value="(\d+)"', m.group(2))
        if ex:
            extruders[m.group(1)] = int(ex.group(1))
    plates = []
    for m in re.finditer(r"<plate>(.*?)</plate>", t, re.S):
        pid = re.search(r'<metadata key="plater_id" value="(\d+)"', m.group(1))
        objs = re.findall(r'<metadata key="object_id" value="(\d+)"', m.group(1))
        plates.append({"id": int(pid.group(1)) if pid else len(plates) + 1, "objects": objs})
    return {"plates": plates, "names": names, "extruders": extruders}


def _r1(x):
    return round(x * 10) / 10


def _r2(x):
    return round(x * 100) / 100


def _pct(a, b):
    return round(a / b * 1000) / 10 if b > 0 else 0


def facts_3mf(zf: zipfile.ZipFile, only=None, names=None, max_bytes=MAX_BYTES) -> dict:
    """What the meshes say about how the plate will print. only: set of root object ids (one plate)."""
    t0 = time.time()
    infos = {i.filename.lstrip("/"): i for i in zf.infolist()}
    lower = {k.lower(): k for k in infos}
    if "3d/3dmodel.model" not in lower:
        return {"ok": False, "reason": "no 3D/3dmodel.model in the file"}
    state = {"bytes": 0, "truncated": False}
    docs = {}

    def load(path_key):
        key = str(path_key or "3D/3dmodel.model").lstrip("/")
        if key in docs:
            return docs[key]
        real = infos.get(key) or infos.get(lower.get(key.lower(), ""))
        if real is None:
            docs[key] = None
            return None
        if state["bytes"] + real.file_size > max_bytes:
            state["truncated"] = True
            docs[key] = None
            return None
        state["bytes"] += real.file_size
        docs[key] = parse_model(zf.read(real))
        return docs[key]

    root = load("3D/3dmodel.model")
    if not root:
        return {"ok": False, "reason": "could not read 3D/3dmodel.model"}
    leaves = []

    def walk(path_key, objectid, M, depth, root_id):
        if depth > 8:
            return
        doc = load(path_key)
        obj = doc and doc["objects"].get(str(objectid))
        if not obj:
            return
        if obj["mesh"]:
            leaves.append({"key": f"{path_key or 'root'}#{objectid}", "mesh": obj["mesh"], "M": M, "rootId": root_id})
            return
        for c in obj["components"]:
            walk(c["path"] or path_key, c["objectid"], compose(M, c["transform"]), depth + 1, root_id)

    for it in root["build"]:
        if it["printable"] == "0" or (only and str(it["objectid"]) not in only):
            continue
        walk(it["path"], it["objectid"], it["transform"], 0, str(it["objectid"]))

    inst = []
    for lf in leaves:
        s = measure(lf["mesh"], lf["M"])
        s.update(key=lf["key"], rootId=lf["rootId"], painted=lf["mesh"]["painted"], paint=lf["mesh"]["paint"], supPainted=lf["mesh"]["supPainted"])
        inst.append(s)
    if not inst:
        return {"ok": False, "reason": "mesh data past the size budget" if state["truncated"] else "no printable mesh found", "truncated": state["truncated"]}

    g = {k: 0.0 for k in ("area", "volume", "steep", "flat", "bed", "mild", "upFlat", "shallow")}
    g.update(minx=min(s["minx"] for s in inst), miny=min(s["miny"] for s in inst), minz=min(s["minz"] for s in inst),
             maxx=max(s["maxx"] for s in inst), maxy=max(s["maxy"] for s in inst), maxz=max(s["maxz"] for s in inst))
    tris = 0
    for s in inst:
        for k in ("area", "volume", "steep", "mild", "upFlat", "shallow"):
            g[k] += s.get(k, 0.0)
        tris += s["tris"]
    floating = 0
    for s in inst:
        if s["minz"] > g["minz"] + 0.5:
            g["flat"] += s["flat"] + s["flatBed"]
            floating += 1
        else:
            g["flat"] += s["flat"]
            g["bed"] += s["flatBed"]
    w, d, h = g["maxx"] - g["minx"], g["maxy"] - g["miny"], g["maxz"] - g["minz"]
    footprint = max(w * d, 1e-9)
    tallest = None
    for s in inst:
        ih, iw, idd = s["maxz"] - s["minz"], s["maxx"] - s["minx"], s["maxy"] - s["miny"]
        aspect = ih / max(min(iw, idd), 0.01)
        if not tallest or ih > tallest["height_mm"]:
            tallest = {"height_mm": _r1(ih), "base_mm": [_r1(iw), _r1(idd)], "aspect": _r1(aspect), "rootId": s["rootId"]}
    paint, painted_tris = {}, 0
    for s in inst:
        if s["painted"]:
            painted_tris += s["painted"]
            for k, v in s["paint"].items():
                paint[k] = paint.get(k, 0) + v
    sup_tris = sum(s["supPainted"] for s in inst)
    groups = {}
    for s in inst:
        gg = groups.setdefault(s["key"], {"copies": 0, "volume": 0.0, "rootIds": set(), "size": [0, 0, 0]})
        gg["copies"] += 1
        gg["volume"] += s["volume"]
        gg["rootIds"].add(s["rootId"])
        gg["size"] = [_r1(s["maxx"] - s["minx"]), _r1(s["maxy"] - s["miny"]), _r1(s["maxz"] - s["minz"])]
    names = names or {}
    parts = [{
        "name": next((names[i] for i in sorted(gg["rootIds"]) if names.get(i)), None),
        "copies": gg["copies"], "size_mm": gg["size"], "volume_cm3": _r2(gg["volume"] / 1000),
    } for gg in sorted(groups.values(), key=lambda x: -x["volume"])[:12]]
    return {
        "ok": True, "truncated": state["truncated"], "bytes": state["bytes"], "ms": int((time.time() - t0) * 1000),
        "instances": len(inst), "meshes": len(groups), "triangles": tris,
        "size_mm": [_r1(w), _r1(d), _r1(h)], "height_mm": _r1(h), "footprint_cm2": _r1(footprint / 100),
        "volume_cm3": _r2(g["volume"] / 1000), "area_cm2": _r1(g["area"] / 100), "solid_g_pla": _r1(g["volume"] / 1000 * 1.24),
        "overhang": {
            "steep_pct": _pct(g["steep"], g["area"]),
            "flat_unsupported_pct": _pct(g["flat"], g["area"]),
            "mild_pct": _pct(g["mild"], g["area"]),
            "bed_contact_cm2": _r1(g["bed"] / 100),
            "bed_contact_pct_of_footprint": _pct(g["bed"], footprint),
            "floating_instances": floating,
        },
        "surface": {
            # Flat tops (ironing, top layers) and gentle up-facing slopes (where layer steps show,
            # so layer height matters most), as shares of the whole surface.
            "top_flat_pct": _pct(g["upFlat"], g["area"]),
            "shallow_slope_pct": _pct(g["shallow"], g["area"]),
        },
        "detail": {
            "tris_per_cm2": _r1(tris / max(g["area"] / 100, 1e-9)),
            # mm2 of surface per mm3 of volume: high = thin, detailed or hollow-looking; low = chunky.
            "surface_to_volume": _r2(g["area"] / max(g["volume"], 1e-9)),
            # What share of the solid a 1.2 mm skin (3 walls of a 0.4 nozzle) would fill: near 100 =
            # infill barely matters, low = infill decides strength, weight and time.
            "skin_share_pct": min(100.0, _pct(g["area"] * 1.2, g["volume"])),
            "smallest_part_mm": _r1(min((min(s["maxx"] - s["minx"], s["maxy"] - s["miny"], s["maxz"] - s["minz"]) for s in inst), default=0)),
        },
        "tallest": tallest,
        "paint": {"colors": len(paint), "painted_tris": painted_tris, "painted_pct": _pct(painted_tris, tris)},
        "support_paint": {"painted_tris": sup_tris},
        "parts": parts,
        "metadata": {k: root["metadata"][k] for k in ("Title", "Designer", "ProfileTitle", "Application", "License") if root["metadata"].get(k)},
    }


def pick_vision_thumb(names_sizes, plate_id=1):
    """The plate render Orca saved in the copy: this plate's mid-size render first."""
    order = [rf"^Metadata/plate_{plate_id}\.png$", r"^Metadata/plate_1\.png$", r"^Metadata/plate_\d+\.png$",
             rf"^Metadata/plate_{plate_id}_small\.png$", r"^Metadata/plate_\d+_small\.png$",
             r"^Metadata/thumbnail.*\.png$", r"^Thumbnails/.*\.png$"]
    for pat in order:
        rx = re.compile(pat, re.I)
        for name, size in names_sizes:
            if rx.match(name) and size <= 900 * 1024:
                return name
    return None


# =============================================================================
# Settings the project carries (Metadata/project_settings.config in the copy)
# =============================================================================
# Keys worth carrying into the brief. The copy holds Orca's full effective
# config (active presets + project overrides), so these are what Orca would
# slice with right now.
PROJECT_KEYS = [
    "printer_model", "printer_settings_id", "print_settings_id", "nozzle_diameter",
    "layer_height", "initial_layer_print_height", "wall_loops", "top_shell_layers", "bottom_shell_layers",
    "sparse_infill_density", "sparse_infill_pattern",
    "enable_support", "support_type", "support_style", "support_threshold_angle", "support_on_build_plate_only", "support_interface_top_layers",
    "enable_prime_tower", "prime_tower_width", "prime_volume", "flush_multiplier",
    "brim_type", "brim_width", "skirt_loops", "curr_bed_type",
    "nozzle_temperature", "nozzle_temperature_initial_layer", "hot_plate_temp", "textured_plate_temp", "cool_plate_temp",
    "fan_min_speed", "fan_max_speed", "slow_down_layer_time", "overhang_fan_speed",
    "outer_wall_speed", "inner_wall_speed", "sparse_infill_speed", "internal_solid_infill_speed", "top_surface_speed",
    "gap_infill_speed", "bridge_speed", "overhang_2_4_speed", "overhang_3_4_speed", "overhang_4_4_speed",
    "initial_layer_speed", "initial_layer_infill_speed", "travel_speed",
    "default_acceleration", "outer_wall_acceleration", "inner_wall_acceleration", "top_surface_acceleration",
    "line_width", "outer_wall_line_width", "inner_wall_line_width", "sparse_infill_line_width", "top_surface_line_width",
    "filament_max_volumetric_speed", "machine_max_speed_x", "machine_max_speed_y", "machine_max_acceleration_x",
    "brim_object_gap",
    "seam_position", "ironing_type", "detect_thin_wall", "only_one_wall_top", "xy_hole_compensation", "elefant_foot_compensation",
    "filament_type", "filament_settings_id", "filament_vendor",
]


def as_list(v):
    if isinstance(v, list):
        return [str(x) for x in v]
    if v is None:
        return []
    return str(v).split(";")


def project_lines(ps: dict) -> list:
    lines = []
    for k in PROJECT_KEYS:
        if k not in ps:
            continue
        v = ";".join(as_list(ps[k])) if isinstance(ps[k], list) else str(ps[k])
        if len(v) > 120:
            v = v[:117] + "..."
        lines.append(f"  {k} = {v}")
    return lines


# =============================================================================
# The machine and the material: printer and filament context
# =============================================================================
# Read from the active Orca presets through the plugin API when the panel can
# (live_config()), otherwise from the full config Orca writes into the project
# copy. The same context feeds the brief (so the AI knows the machine) and the
# range checks in plan_rows() (so a value is capped to the machine and the
# filament, whatever the AI said). Anything missing falls back to a
# conservative value, and the fallback is reported to the user.
CTX_PRINTER_KEYS = (
    "printer_model", "nozzle_diameter", "printable_area", "printable_height", "printer_structure",
    "single_extruder_multi_material", "extruder_type", "nozzle_type",
    "machine_max_speed_x", "machine_max_speed_y", "machine_max_speed_z",
    "machine_max_acceleration_x", "machine_max_acceleration_y",
    "machine_max_acceleration_extruding", "machine_max_acceleration_travel",
    "max_layer_height", "min_layer_height",
)
CTX_FILAMENT_KEYS = (
    "filament_type", "filament_vendor", "nozzle_temperature_range_low", "nozzle_temperature_range_high",
    "filament_max_volumetric_speed", "filament_soluble", "filament_is_support",
)
_CTX_SCALAR = {"printer_model", "printer_settings_id", "printable_height", "printer_structure", "single_extruder_multi_material"}
_CTX_STRINGS = {"filament_type", "filament_vendor", "filament_settings_id"}

# Used only when a printer preset leaves a value out (old project, odd preset).
FALLBACK_NOZZLE = 0.4
FALLBACK_SPEED = 200        # mm/s: a speed most printers, bed slingers included, can do
FALLBACK_LAYER_OF_NOZZLE = 0.75
# A filament preset without its own temperature range: a conservative range by type.
# Longest prefix wins, so "PLA-CF" and "PETG-HF" find their base material.
FALLBACK_TEMPS = {
    "PLA": (190, 230), "PETG": (220, 260), "PET": (220, 260), "PCTG": (230, 260), "ABS": (230, 270),
    "ASA": (235, 270), "HIPS": (220, 250), "TPU": (200, 235), "TPE": (200, 235), "FLEX": (200, 235),
    "PVA": (185, 215), "BVOH": (190, 220), "PP": (210, 240), "PA": (250, 290), "NYLON": (250, 290),
    "PC": (250, 290),
}
SPEED_KEYS = ("outer_wall_speed", "inner_wall_speed", "sparse_infill_speed", "initial_layer_speed",
              "internal_solid_infill_speed", "top_surface_speed", "gap_infill_speed", "bridge_speed",
              "overhang_3_4_speed", "overhang_4_4_speed", "travel_speed")
TEMP_KEYS = ("nozzle_temperature", "nozzle_temperature_initial_layer")


def split_serialized(key, s):
    """One value as Orca's plugin API serializes it (Preset.config_value, full_config_value) ->
    the shape the project config uses: a str for scalars, a list of str for vectors. Number and
    enum vectors are comma-separated; string lists are ';'-separated and quoted where needed."""
    if s is None:
        return None
    s = str(s)
    if key in _CTX_SCALAR:
        return s
    if key not in _CTX_STRINGS:
        return [x.strip() for x in s.split(",")] if s != "" else []
    out, cur, q, i = [], "", False, 0
    while i < len(s):
        ch = s[i]
        if q and ch == "\\" and i + 1 < len(s):
            cur += s[i + 1]
            i += 2
            continue
        if ch == '"':
            q = not q
        elif ch == ";" and not q:
            out.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    out.append(cur)
    return out


def live_config(bundle):
    """The active presets through the plugin API (UI thread): {"printer": {key: serialized},
    "filaments": [{key: serialized, "name": preset name} per slot]}. Raises if the bundle cannot be
    read; the caller falls back to the project copy."""
    pr = bundle.current_printer_preset()
    printer = {k: pr.config_value(k) for k in CTX_PRINTER_KEYS}
    printer["printer_settings_id"] = getattr(pr, "name", None)
    fils = []
    for p in bundle.current_filament_presets() or []:
        if p is None:
            fils.append(None)
            continue
        d = {k: p.config_value(k) for k in CTX_FILAMENT_KEYS}
        d["name"] = getattr(p, "name", None)
        fils.append(d)
    return {"printer": printer, "filaments": fils}


def _merge_live(ps, live):
    """The project config with the live preset values laid over it. Live wins: it is what Orca
    has selected now, unsaved edits included."""
    cfg = dict(ps or {})
    if not isinstance(live, dict):
        return cfg, False
    used = False
    for k, v in (live.get("printer") or {}).items():
        v = split_serialized(k, v)
        if v not in (None, "", []):
            cfg[k] = v
            used = True
    fils = live.get("filaments") or []
    if fils and all(isinstance(f, dict) for f in fils):
        for k in CTX_FILAMENT_KEYS:
            vals = [split_serialized(k, f.get(k)) for f in fils]
            if all(v for v in vals):   # every slot answered: one entry per slot (a preset's first column)
                cfg[k] = [v[0] for v in vals]
                used = True
        names = [str(f.get("name") or "") for f in fils]
        if all(names):
            cfg["filament_settings_id"] = names
    return cfg, used


def _floats(v):
    out = []
    for x in as_list(v):
        try:
            out.append(float(str(x).strip().rstrip("%")))
        except ValueError:
            out.append(None)
    return out


def _first_pos(v):
    """First positive number of a vector option (machine_max_* is [normal, silent] per column;
    the first is normal mode)."""
    f = [x for x in _floats(v) if x is not None]
    return f[0] if f and f[0] > 0 else None


def _bed_size(cfg):
    pts = []
    for p in as_list(cfg.get("printable_area")):
        for q in str(p).split(","):
            if "x" in q:
                try:
                    a, b = q.split("x", 1)
                    pts.append((float(a), float(b)))
                except ValueError:
                    pass
    if len(pts) < 3:
        return None
    w = max(p[0] for p in pts) - min(p[0] for p in pts)
    d = max(p[1] for p in pts) - min(p[1] for p in pts)
    return (_r1(w), _r1(d)) if w > 0 and d > 0 else None


def _type_temps(t):
    t = re.sub(r"[^A-Z]", "", str(t or "").upper())
    for k in sorted(FALLBACK_TEMPS, key=len, reverse=True):
        if t.startswith(k):
            return FALLBACK_TEMPS[k]
    return None


def machine_context(ps, live=None):
    """Everything the brief and the range checks need about the machine and its filaments.
    ps: the project copy's config; live: live_config() output or None."""
    cfg, used_live = _merge_live(ps, live)
    assumed = []
    nozzles = [x for x in _floats(cfg.get("nozzle_diameter")) if x and x > 0]
    nozzle = min(nozzles) if nozzles else None
    if nozzle is None:
        nozzle = FALLBACK_NOZZLE
        assumed.append(f"nozzle diameter not in the printer preset; assumed {FALLBACK_NOZZLE} mm")
    heads = len(nozzles) or None
    names = as_list(cfg.get("filament_settings_id"))
    types = [t.strip() for t in as_list(cfg.get("filament_type"))]
    n_fil = max(len(names), len(types), 1)
    semm = str(cfg.get("single_extruder_multi_material") or "").strip() == "1"
    if heads and heads > 1:
        mode = "multi-head"
    elif n_fil > 1 and semm:
        mode = "one nozzle, filament changer"
    elif n_fil > 1 and heads == 1:
        mode = "one nozzle, manual filament swaps"
    else:
        mode = "single material"

    bed = _bed_size(cfg)
    height = _first_pos(cfg.get("printable_height"))
    if bed is None:
        assumed.append("bed size not in the printer preset; the plate was not checked against it")
    sx, sy = _first_pos(cfg.get("machine_max_speed_x")), _first_pos(cfg.get("machine_max_speed_y"))
    max_xy = min(x for x in (sx, sy) if x) if (sx or sy) else None
    if max_xy is None:
        max_xy = FALLBACK_SPEED
        assumed.append(f"printer max speed not in the printer preset; speeds capped at {FALLBACK_SPEED} mm/s")
    accel = {k: _first_pos(cfg.get("machine_max_acceleration_" + k)) for k in ("x", "y", "extruding", "travel")}

    lmax = [x for x in _floats(cfg.get("max_layer_height")) if x and x > 0]
    lmin = [x for x in _floats(cfg.get("min_layer_height")) if x and x > 0]
    layer_max = min(lmax) if lmax else None
    if layer_max is None:
        layer_max = math.floor(nozzle * FALLBACK_LAYER_OF_NOZZLE * 100 + 1e-9) / 100
        assumed.append(f"max layer height not in the printer preset; assumed {_fmt_num(layer_max)} mm ({int(FALLBACK_LAYER_OF_NOZZLE * 100)}% of the nozzle)")
    layer_min = max(lmin) if lmin else None

    lo_v, hi_v = _floats(cfg.get("nozzle_temperature_range_low")), _floats(cfg.get("nozzle_temperature_range_high"))
    mvs = _floats(cfg.get("filament_max_volumetric_speed"))
    vendors = as_list(cfg.get("filament_vendor"))
    fils = []
    for i in range(n_fil):
        g = lambda arr: arr[i] if i < len(arr) and arr[i] not in ("", "nil", None) else None
        t, lo, hi = g(types), g(lo_v), g(hi_v)
        how = "preset"
        if not (lo and hi and 0 < lo < hi):
            fb = _type_temps(t)
            if fb:
                lo, hi, how = fb[0], fb[1], "type"
                assumed.append(f"slot {i + 1} ({t}) has no temperature range in its preset; assumed {fb[0]}-{fb[1]} C for {t}")
            else:
                lo = hi = None
                how = None
                assumed.append(f"slot {i + 1} has no temperature range and an unknown material; nozzle temperatures are left to you")
        m = g(mvs)
        fils.append({"slot": i + 1, "name": g(names), "type": t or None, "vendor": g(vendors),
                     "temp": (int(lo), int(hi)) if lo else None, "temp_from": how,
                     "mvs": m if m and m > 0 else None})
    return {"printer": str(cfg.get("printer_settings_id") or cfg.get("printer_model") or "unknown printer"),
            "model": str(cfg.get("printer_model") or ""),
            "structure": str(cfg.get("printer_structure") or "") if str(cfg.get("printer_structure") or "") not in ("", "undefine") else None,
            "nozzle": nozzle, "nozzles": nozzles, "heads": heads, "mode": mode, "filament_count": n_fil,
            "bed": bed, "height": height, "max_speed": max_xy, "max_speed_z": _first_pos(cfg.get("machine_max_speed_z")),
            "accel": accel, "layer": (layer_min, layer_max), "filaments": fils,
            "source": "active presets" if used_live else "project copy", "assumed": assumed}


def machine_limits(ctx):
    """key -> {"lo", "hi", "why"} or {"block": why}: the machine and filament range a value is
    capped to in plan_rows(), on top of the fixed TUNE ranges."""
    if not ctx:
        return {}
    L = {}
    for k in SPEED_KEYS:
        L[k] = {"lo": None, "hi": ctx["max_speed"], "why": "the printer's max speed"}
    lmin, lmax = ctx["layer"]
    L["layer_height"] = {"lo": lmin, "hi": lmax, "why": f"the printer's layer range for a {_fmt_num(ctx['nozzle'])} mm nozzle"}
    first = max(lmax, math.floor(ctx["nozzle"] * FALLBACK_LAYER_OF_NOZZLE * 100 + 1e-9) / 100)
    L["initial_layer_print_height"] = {"lo": lmin, "hi": first, "why": f"the first layer a {_fmt_num(ctx['nozzle'])} mm nozzle can lay"}
    temps = [f["temp"] for f in ctx["filaments"]]
    if temps and all(temps):
        lo, hi = max(t[0] for t in temps), min(t[1] for t in temps)
        for k in TEMP_KEYS:
            L[k] = {"lo": lo, "hi": hi, "why": "the filament's temperature range"} if lo <= hi else {"block": "the slots' temperature ranges do not overlap"}
    else:
        for k in TEMP_KEYS:
            L[k] = {"block": "the filament's temperature range is unknown; set it by hand in Orca"}
    return L


def cap_value(key, value, limits):
    """A normalized value -> (value, note or None, block reason or None)."""
    lim = (limits or {}).get(key)
    if not lim:
        return value, None, None
    if lim.get("block"):
        return value, None, lim["block"]
    try:
        v = float(value)
    except ValueError:
        return value, None, None
    rule = TUNE.get(key) or {}
    if lim.get("hi") is not None and v > lim["hi"] + 1e-9:
        hi = math.floor(lim["hi"]) if rule.get("int") or key in SPEED_KEYS else math.floor(lim["hi"] * 100 + 1e-9) / 100
        return _fmt_num(hi), f"capped at {_fmt_num(hi)} ({lim['why']})", None
    if lim.get("lo") is not None and v < lim["lo"] - 1e-9:
        lo = math.ceil(lim["lo"]) if rule.get("int") or key in SPEED_KEYS else math.ceil(lim["lo"] * 100 - 1e-9) / 100
        return _fmt_num(lo), f"raised to {_fmt_num(lo)} ({lim['why']})", None
    return value, None, None


def printer_lines(ps: dict, ctx=None) -> list:
    """The target machine, from the active printer preset (or the one baked into the copy)."""
    c = ctx or machine_context(ps)
    parts = [c["printer"]]
    if c["structure"]:
        parts.append(c["structure"])
    noz = c["nozzles"]
    if noz:
        sizes = sorted({_fmt_num(x) for x in noz}, key=float)
        parts.append(f"{len(noz)} extruder{'s' if len(noz) != 1 else ''} / tool head{'s' if len(noz) != 1 else ''}, nozzle {'/'.join(sizes)} mm")
    else:
        parts.append(f"nozzle {_fmt_num(c['nozzle'])} mm (assumed)")
    if c["bed"]:
        parts.append(f"bed {_fmt_num(c['bed'][0])} x {_fmt_num(c['bed'][1])} mm")
    if c["height"]:
        parts.append(f"max height {_fmt_num(c['height'])} mm")
    out = ["PRINTER (" + c["source"] + "): " + ", ".join(parts)]
    a = c["accel"]
    lim = [f"max speed {_fmt_num(c['max_speed'])} mm/s"]
    acc = [f"{k} {_fmt_num(v)}" for k, v in (("print", a.get("extruding")), ("travel", a.get("travel"))) if v]
    if acc:
        lim.append("max acceleration " + ", ".join(acc) + " mm/s2")
    lo, hi = c["layer"]
    lim.append(f"layer height {_fmt_num(lo) + '-' if lo else 'up to '}{_fmt_num(hi)} mm")
    out.append("MACHINE LIMITS: " + "; ".join(lim))
    if c["mode"] == "multi-head":
        out.append("MATERIAL HANDLING: several tool heads; each holds its own filament and tool changes are automatic.")
    elif c["mode"] == "one nozzle, filament changer":
        out.append(f"MATERIAL HANDLING: one nozzle fed by a filament changer ({c['filament_count']} slots); each change purges through the prime tower or into infill.")
    elif c["mode"] == "one nozzle, manual filament swaps":
        out.append(f"MATERIAL HANDLING: one nozzle and no filament changer; the {c['filament_count']} filaments mean the person swaps filament by hand at each change.")
    else:
        out.append("MATERIAL HANDLING: one filament.")
    return out


def filament_lines(ps: dict, used_slots=None, ctx=None) -> list:
    """What each filament slot holds in Orca, with the temps and flow limit those presets carry."""
    c = ctx or machine_context(ps)
    colors = as_list(ps.get("filament_colour"))
    temps = as_list(ps.get("nozzle_temperature"))
    beds = {k: as_list(ps.get(k)) for k in ("hot_plate_temp", "textured_plate_temp", "cool_plate_temp")}
    names = as_list(ps.get("filament_settings_id")) or [f["name"] or "" for f in c["filaments"]]
    n = max(len(names), len(as_list(ps.get("filament_type"))), len(colors), 0)
    out = ["FILAMENT SLOTS SET IN ORCA (slot: preset, type, color, nozzle temp and the filament's range; bed temps by plate type; max flow)" +
           ("; slots the plate uses: " + ", ".join(str(s) for s in sorted(used_slots)) if used_slots else "") + ":"]
    for i in range(n):
        g = lambda arr: arr[i] if i < len(arr) and arr[i] not in ("", "nil") else None
        f = c["filaments"][i] if i < len(c["filaments"]) else {}
        bits = [x for x in (g(names) or f.get("name"), f.get("type"), f.get("vendor"), g(colors)) if x]
        if g(temps):
            bits.append(g(temps) + " C nozzle")
        if f.get("temp"):
            bits.append(f"range {f['temp'][0]}-{f['temp'][1]} C" + (" (assumed for the type)" if f.get("temp_from") == "type" else ""))
        bt = [f"{k.split('_')[0]} {g(v)}" for k, v in beds.items() if g(v)]
        if bt:
            bits.append("bed " + "/".join(bt) + " C")
        if f.get("mvs"):
            bits.append(f"max flow {_fmt_num(f['mvs'])} mm3/s")
        out.append(f"  {i + 1}: " + ", ".join(bits))
    if n == 0:
        out.append("  (no filament settings in the project)")
    return out


def machine_summary(ctx) -> dict:
    """The context in a small, JSON-safe form for the panel and the saved result."""
    return {"printer": ctx["printer"], "nozzle": ctx["nozzle"], "heads": ctx["heads"], "mode": ctx["mode"],
            "bed": list(ctx["bed"]) if ctx["bed"] else None, "height": ctx["height"], "max_speed": ctx["max_speed"],
            "layer": list(ctx["layer"]), "filaments": [{"slot": f["slot"], "type": f["type"], "temp": list(f["temp"]) if f["temp"] else None}
                                                       for f in ctx["filaments"]],
            "source": ctx["source"], "assumed": list(ctx["assumed"])}


def fit_lines(facts, ctx) -> list:
    """Warnings when the plate does not fit the machine."""
    out = []
    if not (facts and facts.get("ok") and ctx):
        return out
    if ctx["bed"]:
        w, d = facts["size_mm"][0], facts["size_mm"][1]
        bw, bd = ctx["bed"]
        if not ((w <= bw and d <= bd) or (w <= bd and d <= bw)):
            out.append(f"FIT: the plate's footprint ({w} x {d} mm) is larger than the bed ({_fmt_num(bw)} x {_fmt_num(bd)} mm) - say so in \"watch\".")
    if ctx["height"] and facts.get("height_mm") and facts["height_mm"] > ctx["height"]:
        out.append(f"FIT: the tallest point ({facts['height_mm']} mm) is above the printer's max height ({_fmt_num(ctx['height'])} mm) - say so in \"watch\".")
    return out


def limits_line(ctx) -> str:
    """What the code will cap after the answer, stated so the AI can stay inside it."""
    L = machine_limits(ctx)
    bits = [f"speeds at most {_fmt_num(ctx['max_speed'])} mm/s"]
    lo, hi = ctx["layer"]
    bits.append(f"layer_height {_fmt_num(lo) + '-' if lo else 'at most '}{_fmt_num(hi)} mm")
    t = L.get("nozzle_temperature") or {}
    if t.get("block"):
        bits.append("nozzle temperatures are not changed (" + t["block"].split(";")[0] + ")")
    elif t:
        bits.append(f"nozzle_temperature {t['lo']}-{t['hi']} C")
    return "LIMITS (enforced after you answer, values outside are capped): " + "; ".join(bits) + "."


def model_brief_lines(name, facts, objects, ps, plate, flexi=None, ctx=None) -> list:
    ctx = ctx or machine_context(ps)
    L = ["FILE: " + name]
    md = (facts or {}).get("metadata") or {}
    tit = [x for x in (f'title "{md["Title"]}"' if md.get("Title") else None,
                       f"by {md['Designer']}" if md.get("Designer") else None,
                       f'designer\'s profile "{md["ProfileTitle"]}"' if md.get("ProfileTitle") else None,
                       f"saved by {md['Application']}" if md.get("Application") else None) if x]
    if tit:
        L.append("PROJECT: " + ", ".join(tit))
    if plate and plate.get("of", 1) > 1:
        L.append(f"PLATE: {plate['n']} of {plate['of']} in this project (only this plate is measured below)")
    if facts and facts.get("ok"):
        f, o = facts, facts["overhang"]
        L.append(f"GEOMETRY (measured from the meshes, mm): plate footprint {f['size_mm'][0]} x {f['size_mm'][1]}, tallest point {f['height_mm']}; "
                 f"{f['instances']} part{'' if f['instances'] == 1 else 's'} on the plate ({f['meshes']} distinct mesh{'' if f['meshes'] == 1 else 'es'}), "
                 f"{f['triangles']:,} triangles; solid volume {f['volume_cm3']} cm3 ({f['solid_g_pla']} g if printed solid in PLA); surface {f['area_cm2']} cm2"
                 + ("; NOTE: mesh data past the size budget, numbers are partial" if f.get("truncated") else ""))
        L.append(f"OVERHANGS: {o['steep_pct']}% of the surface faces down steeper than 30 degrees from vertical (needs support at Orca's default threshold); "
                 f"{o['flat_unsupported_pct']}% is flat underside not on the bed (bridges or floating)"
                 + (f"; {o['floating_instances']} part{' sits' if o['floating_instances'] == 1 else 's sit'} above the plate with nothing under it" if o["floating_instances"] else "")
                 + f"; bed contact {o['bed_contact_cm2']} cm2 = {o['bed_contact_pct_of_footprint']}% of the footprint")
        if f.get("surface"):
            sf = f["surface"]
            L.append(f"SURFACES: {sf['top_flat_pct']}% of the surface is flat and faces up (top skins, ironing candidates); "
                     f"{sf['shallow_slope_pct']}% is gently sloped upward (10-45 degrees from flat, where layer steps show most); "
                     f"{o.get('mild_pct', 0)}% faces down at a mild angle (prints without support but shows the overhang)")
        if f.get("detail"):
            dt = f["detail"]
            L.append(f"DETAIL: {dt['tris_per_cm2']} triangles per cm2 of surface (higher = finer modeled detail or curves); "
                     f"surface-to-volume {dt['surface_to_volume']} per mm; a 1.2 mm skin would be about {dt['skin_share_pct']}% of the solid volume "
                     f"(near 100 = walls are the part, low = infill drives strength, weight and time); smallest part dimension {dt['smallest_part_mm']} mm")
        if f.get("tallest"):
            t = f["tallest"]
            L.append(f"STABILITY: tallest part is {t['height_mm']} mm on a {t['base_mm'][0]} x {t['base_mm'][1]} mm base (height {t['aspect']}x its narrowest base dimension)")
        if f["paint"]["colors"]:
            p = f["paint"]
            # The paint codes are Orca's per-face segmentation strings, not colors, so their count
            # is not reported as a color count (it would overstate the colors).
            L.append(f"PAINT: {p['painted_pct']}% of faces are color-painted - multi-color by painting, not by separate objects")
        if f["support_paint"]["painted_tris"]:
            L.append(f"SUPPORT PAINT: {f['support_paint']['painted_tris']:,} faces carry support enforcers/blockers the designer painted - those supports are intended")
        if f.get("parts"):
            L.append("PARTS (largest first): " + "; ".join(
                f"{p['name'] or 'part'}{' x' + str(p['copies']) if p['copies'] > 1 else ''} {'x'.join(str(v) for v in p['size_mm'])} mm {p['volume_cm3']} cm3" for p in f["parts"]))
    else:
        L.append("GEOMETRY: not measured (" + str((facts or {}).get("reason") or "no mesh") + ")")
    if objects:
        L.append("OBJECTS (name, filament slot): " + "; ".join(f"{o['name']}{' (' + str(o['extruder']) + ')' if o.get('extruder') else ''}" for o in objects[:16]) + ("; ..." if len(objects) > 16 else ""))
    L.extend(printer_lines(ps, ctx))
    L.extend(filament_lines(ps, {o["extruder"] for o in objects or [] if o.get("extruder")}, ctx))
    L.extend(fit_lines(facts, ctx))
    L.append(limits_line(ctx))
    if ctx["assumed"]:
        L.append("ASSUMED (missing from the presets): " + "; ".join(ctx["assumed"]))
    heads, nfil = ctx["heads"] or 0, ctx["filament_count"]
    if heads > 1 and nfil > heads:
        L.append(f"NOTE: {nfil} filament slots on a {heads}-head printer - the person has not yet decided how to fit them "
                 "(merge colors, reassign parts, or print with filament swaps). Say in \"watch\" which colors look closest "
                 "or least visible and could share a head.")
    L.append("CURRENT SETTINGS IN ORCA (active presets plus any project overrides - what it would slice with now):")
    pl = project_lines(ps)
    L.extend(pl if pl else ["  (no project settings in the copy)"])
    if flexi and flexi.get("flexi"):
        L.append(f"HOUSE NOTE: this is treated as a flexi model ({flexi['why']}); its support settings stay as the designer set them.")
    return L


# =============================================================================
# Guardrail + house rules
# =============================================================================
def _num(lo, hi, integer=False, filament=False):
    return {"kind": "num", "lo": lo, "hi": hi, "int": integer, "filament": filament}


def _pctr(lo, hi):
    return {"kind": "pct", "lo": lo, "hi": hi, "filament": False}


def _bool():
    return {"kind": "bool", "filament": False}


def _one_of(*vals):
    return {"kind": "enum", "vals": list(vals), "filament": False}


# key -> rule. Only these keys can be applied; anything else the model says is shown as advice.
TUNE = {
    # Sanity ranges for any nozzle up to 1.2 mm; the printer's own range is applied on top
    # (machine_limits), so a 0.4 nozzle is still held to its preset's max layer height.
    "layer_height": _num(0.04, 1.2),
    "initial_layer_print_height": _num(0.04, 1.2),
    "wall_loops": _num(1, 10, True),
    "top_shell_layers": _num(0, 20, True),
    "bottom_shell_layers": _num(0, 20, True),
    "sparse_infill_density": _pctr(0, 100),
    # OrcaSlicer 2.5.4's choices, plus "zig-zag" (rectilinear in older slicers and forks).
    "sparse_infill_pattern": _one_of("grid", "gyroid", "cubic", "triangles", "tri-hexagon", "honeycomb", "adaptivecubic", "lightning", "line", "rectilinear", "zigzag", "zig-zag", "crosszag", "lockedzag", "quartercubic", "lateral-honeycomb", "lateral-lattice", "tpmsd", "tpmsfk", "crosshatch", "supportcubic", "alignedrectilinear", "3dhoneycomb", "hilbertcurve", "archimedeanchords", "octagramspiral", "concentric"),
    "enable_support": _bool(),
    "support_type": _one_of("normal(auto)", "tree(auto)", "normal(manual)", "tree(manual)"),
    "support_threshold_angle": _num(0, 90, True),
    "support_on_build_plate_only": _bool(),
    "brim_type": _one_of("auto_brim", "brim_ears", "outer_only", "inner_only", "outer_and_inner", "no_brim"),
    "brim_width": _num(0, 20),
    "brim_object_gap": _num(0, 2),
    "skirt_loops": _num(0, 10, True),
    "enable_prime_tower": _bool(),
    "prime_volume": _num(0, 150),
    "wipe_tower_extra_rib_length": _num(0, 50),
    "prime_tower_brim_width": _num(0, 20),
    "seam_position": _one_of("nearest", "aligned", "aligned_back", "back", "random"),
    "ironing_type": _one_of("no ironing", "top", "topmost", "solid"),
    "only_one_wall_top": _bool(),
    "detect_thin_wall": _bool(),
    "elefant_foot_compensation": _num(0, 1),
    "outer_wall_speed": _num(10, 500),
    "inner_wall_speed": _num(10, 600),
    "sparse_infill_speed": _num(10, 600),
    "initial_layer_speed": _num(5, 200),
    "internal_solid_infill_speed": _num(10, 600),
    "top_surface_speed": _num(10, 500),
    "gap_infill_speed": _num(10, 500),
    "bridge_speed": _num(5, 300),
    "overhang_3_4_speed": _num(5, 300),
    "overhang_4_4_speed": _num(5, 300),
    "travel_speed": _num(50, 1000),
    "nozzle_temperature": _num(170, 320, True, True),
    "nozzle_temperature_initial_layer": _num(170, 320, True, True),
    "hot_plate_temp": _num(0, 120, True, True),
    "textured_plate_temp": _num(0, 120, True, True),
    "cool_plate_temp": _num(0, 120, True, True),
    "fan_min_speed": _num(0, 100, True, True),
    "fan_max_speed": _num(0, 100, True, True),
    "slow_down_layer_time": _num(0, 60, True, True),
    # The temperature a parked tool head holds
    # while another prints (0 = cool by standby_temperature_delta instead).
    "idle_temperature": _num(0, 300, True, True),
    # How finely curves are cut into moves; a smooth, dense model at Orca's 0.012 mm
    # can overload a printer's host computer and stop the print.
    "resolution": _num(0.005, 0.1),
    # An enum since OrcaSlicer 2.5 (disabled / enabled / sparse_infill); older slicers and
    # forks store it as a bool (0 / 1), so the written value follows the project's own form.
    "enable_arc_fitting": _one_of("disabled", "enabled", "sparse_infill"),
    # Supports that come off clean.
    "support_interface_spacing": _num(0, 5),
    "tree_support_branch_distance_organic": _num(0.5, 10),
    "support_top_z_distance": _num(0, 1),
    "support_material_interface_fan_speed": _num(-1, 100, True, True),
}
ON = re.compile(r"^(1|true|yes|on|enabled?|everywhere)$", re.I)
OFF = re.compile(r"^(0|false|no|off|disabled?|none)$", re.I)
ENUM_ALIAS = {
    "support_type": {"tree": "tree(auto)", "tree auto": "tree(auto)", "normal": "normal(auto)", "normal auto": "normal(auto)", "tree manual": "tree(manual)", "normal manual": "normal(manual)"},
    "brim_type": {"auto": "auto_brim", "mouse ears": "brim_ears", "ears": "brim_ears", "brim ears": "brim_ears", "outer brim only": "outer_only", "outer": "outer_only", "outer only": "outer_only", "inner only": "inner_only", "inner brim only": "inner_only", "outer and inner": "outer_and_inner", "no brim": "no_brim", "none": "no_brim", "off": "no_brim"},
    "ironing_type": {"none": "no ironing", "off": "no ironing", "no": "no ironing", "top surfaces": "top", "topmost surface": "topmost", "all solid": "solid"},
    "sparse_infill_pattern": {"adaptive cubic": "adaptivecubic", "aligned rectilinear": "alignedrectilinear", "3d honeycomb": "3dhoneycomb", "hilbert curve": "hilbertcurve", "support cubic": "supportcubic", "tri hexagon": "tri-hexagon", "quarter cubic": "quartercubic", "cross zag": "crosszag", "locked zag": "lockedzag", "lateral honeycomb": "lateral-honeycomb", "lateral lattice": "lateral-lattice"},
    "enable_arc_fitting": {"0": "disabled", "1": "enabled", "off": "disabled", "on": "enabled", "false": "disabled", "true": "enabled",
                           "no": "disabled", "yes": "enabled", "disable": "disabled", "enable": "enabled", "sparse infill only": "sparse_infill", "sparse infill": "sparse_infill"},
}
_NUM_RE = re.compile(r"^(-?\d+(?:\.\d+)?)\s*(%|mm/s|mm|°c|°|c|s|sec|seconds|layers?|loops?|walls?)?$", re.I)


def _fmt_num(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else repr(float(n))


def normalize(key, raw):
    """One suggested value -> {'value': str Orca stores} or {'error': why}. Never clamps or guesses."""
    rule = TUNE.get(key)
    if not rule:
        return {"error": "not a setting this button may change"}
    s = str("" if raw is None else raw).strip()
    if not s:
        return {"error": "no value"}
    if ";" in s or "\n" in s:
        return {"error": "more than one value"}
    if rule["kind"] == "bool":
        if ON.match(s):
            return {"value": "1"}
        if OFF.match(s):
            return {"value": "0"}
        return {"error": "not on or off"}
    if rule["kind"] == "enum":
        low = re.sub(r"\s*\)\s*", " ", re.sub(r"\s*\(\s*", " ", re.sub(r"[_\s]+", " ", s.lower()))).strip()
        for v in rule["vals"]:
            if v.lower() == s.lower():
                return {"value": v}
        alias = ENUM_ALIAS.get(key, {}).get(low)
        if alias:
            return {"value": alias}
        squash = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
        for v in rule["vals"]:
            if squash(v) == squash(s):
                return {"value": v}
        return {"error": "not one of Orca's choices (" + ", ".join(rule["vals"][:6]) + (", ..." if len(rule["vals"]) > 6 else "") + ")"}
    m = _NUM_RE.match(s)
    if not m:
        return {"error": "not a single number"}
    n = float(m.group(1))
    unit = m.group(2)
    if rule["kind"] == "pct":
        if unit and unit != "%":
            return {"error": "not a percentage"}
        if n < rule["lo"] or n > rule["hi"]:
            return {"error": f"outside {rule['lo']}-{rule['hi']}%"}
        return {"value": _fmt_num(n) + "%"}
    if unit == "%":
        return {"error": "a percentage where Orca wants a number"}
    if rule["int"] and not n.is_integer():
        return {"error": "must be a whole number"}
    if n < rule["lo"] or n > rule["hi"]:
        return {"error": f"outside {_fmt_num(rule['lo'])}-{_fmt_num(rule['hi'])}"}
    return {"value": _fmt_num(n)}


# -----------------------------------------------------------------------------
# Rules versus preferences
#
# RULES are fixed and apply to everyone: only TUNE keys can be applied, every value
# must pass normalize() (type, range, one value), a key suggested twice is refused,
# a per-filament value is only written when every slot holds the same material
# (unless the preference itself is one value for every head), supports the designer
# painted are never switched off, and a flexi / articulated model's supports are
# never changed by the AI.
#
# PREFERENCES are the user's own house rules, edited in Settings. Each one is off
# when blank. They are enforced here in code after the AI answers, not just stated
# in the prompt: models have turned supports on for flexi prints whose designers print them
# without any, even when the prompt said not to.
# -----------------------------------------------------------------------------
PREF_KEYS = ("infill", "pattern", "minLayer", "primeVolume", "ribLength", "towerBrim", "brimGap", "primeTower", "idleTemp", "supports")
PATTERNS = TUNE["sparse_infill_pattern"]["vals"]
FLEXI_RE = re.compile(r"\b(flexi|flexy|articulated|articulating)\b", re.I)
SUPPORT_KEYS = {"enable_support", "support_type", "support_threshold_angle", "support_on_build_plate_only",
                "support_interface_spacing", "tree_support_branch_distance_organic", "support_top_z_distance"}
PRIME_KEYS = {"prime_volume": ("primeVolume", "Prime volume (house)"),
              "wipe_tower_extra_rib_length": ("ribLength", "Prime tower rib length (house)"),
              "prime_tower_brim_width": ("towerBrim", "Prime tower brim (house)")}

# Settings a user can fix for every file ("force"). Only TUNE keys that are safe on any
# file. Left out on purpose: temperatures, fans and slow-down time
# (they follow the material), enable_prime_tower (its own preference), and the keys
# with their own preference (infill, pattern, prime tower size, brim gap).
HOUSE_FORCE = [
    {"key": "layer_height", "group": "Quality", "label": "Layer height", "unit": "mm"},
    {"key": "initial_layer_print_height", "group": "Quality", "label": "First layer height", "unit": "mm"},
    {"key": "seam_position", "group": "Quality", "label": "Seam position"},
    {"key": "ironing_type", "group": "Quality", "label": "Ironing"},
    {"key": "resolution", "group": "Quality", "label": "Resolution", "unit": "mm"},
    {"key": "enable_arc_fitting", "group": "Quality", "label": "Arc fitting"},
    {"key": "only_one_wall_top", "group": "Quality", "label": "One wall on top surfaces"},
    {"key": "wall_loops", "group": "Walls & infill", "label": "Walls", "unit": "loops"},
    {"key": "top_shell_layers", "group": "Walls & infill", "label": "Top layers", "unit": "layers"},
    {"key": "bottom_shell_layers", "group": "Walls & infill", "label": "Bottom layers", "unit": "layers"},
    {"key": "detect_thin_wall", "group": "Walls & infill", "label": "Detect thin walls"},
    {"key": "enable_support", "group": "Supports", "label": "Supports"},
    {"key": "support_type", "group": "Supports", "label": "Support type"},
    {"key": "support_threshold_angle", "group": "Supports", "label": "Support angle", "unit": "deg"},
    {"key": "support_on_build_plate_only", "group": "Supports", "label": "Supports from the bed only"},
    {"key": "support_material_interface_fan_speed", "group": "Supports", "label": "Support interface fan", "unit": "%", "allSlots": True},
    {"key": "tree_support_branch_distance_organic", "group": "Supports", "label": "Tree branch spacing", "unit": "mm"},
    {"key": "support_top_z_distance", "group": "Supports", "label": "Support top gap", "unit": "mm"},
    {"key": "support_interface_spacing", "group": "Supports", "label": "Interface spacing", "unit": "mm"},
    {"key": "brim_type", "group": "Brim & adhesion", "label": "Brim type"},
    {"key": "brim_width", "group": "Brim & adhesion", "label": "Brim width", "unit": "mm"},
    {"key": "skirt_loops", "group": "Brim & adhesion", "label": "Skirt loops", "unit": "loops"},
    {"key": "elefant_foot_compensation", "group": "Brim & adhesion", "label": "Elephant foot compensation", "unit": "mm"},
    {"key": "outer_wall_speed", "group": "Speed", "label": "Outer wall speed", "unit": "mm/s"},
    {"key": "inner_wall_speed", "group": "Speed", "label": "Inner wall speed", "unit": "mm/s"},
    {"key": "sparse_infill_speed", "group": "Speed", "label": "Infill speed", "unit": "mm/s"},
    {"key": "initial_layer_speed", "group": "Speed", "label": "First layer speed", "unit": "mm/s"},
]
FORCE_BY_KEY = {r["key"]: r for r in HOUSE_FORCE}

# Preference sets, in the form Settings saves them (strings; blank = off).
PREFS_OFF = {**{k: "" for k in PREF_KEYS}, "force": {}}
# What the plugin did in 0.3 when nothing was saved. Used only for a config that
# was saved by 0.3 without house rules, so an existing install keeps its behavior.
PREFS_LEGACY = {**PREFS_OFF, "infill": "12", "pattern": "gyroid", "minLayer": "0.16", "brimGap": "0.2"}
PRESETS = {
    "off": {"label": "None - the AI decides, inside the safety rules", "house": PREFS_OFF, "flexi": []},
    "v03": {"label": "Version 0.3 defaults", "house": PREFS_LEGACY, "flexi": []},
    # A multi-head print farm's rules: low gyroid infill, a prime tower, outer-only brims, a parked
    # head held warm, tree supports from the bed only, seams at the back.
    "farm": {"label": "Print farm (multi-head printers)",
             "house": {**PREFS_OFF, "infill": "12", "pattern": "gyroid", "minLayer": "0.16", "primeTower": "1",
                       "primeVolume": "20", "ribLength": "4", "towerBrim": "3", "brimGap": "0.2", "idleTemp": "220",
                       "supports": "ai",
                       "force": {"seam_position": "back", "support_type": "tree(auto)", "support_on_build_plate_only": "1",
                                 "brim_type": "no_brim", "detect_thin_wall": "1", "support_top_z_distance": "0.25"}},
             "flexi": ["IXPatch", "3DGOB", "Flexi Factory", "Flexi Toys Lab", "FlexiSTL"]},
}


def prefs_base(c: dict | None) -> dict:
    """Which preference set fills in what a saved config leaves out: none, always. Since 0.7
    the AI decides every setting from its analysis of the file; preferences apply only when
    the person sets them (a config saved by 0.3 no longer brings 0.3's fixed infill and
    layer floor back on its own - "Version 0.3 defaults" is still a preset in Settings)."""
    return PREFS_OFF


def house_conf(h: dict | None = None, base: dict | None = None) -> dict:
    """Saved preferences -> the rules the code enforces. A key absent from h comes from
    base (default: none); blank turns that preference off; a value that fails
    its check falls back to base."""
    base = PREFS_OFF if base is None else base
    h = h if isinstance(h, dict) else {}

    def pick(key):
        return h[key] if key in h else base.get(key)

    def num_or_off(key, lo, hi):
        for v in (pick(key), base.get(key)):
            if v is None or str(v).strip() == "":
                return None
            try:
                n = float(str(v).strip().rstrip("%"))
            except ValueError:
                continue
            if lo <= n <= hi:
                return n
        return None

    def norm_or_off(key, tune_key):
        for v in (pick(key), base.get(key)):
            if v is None or str(v).strip() == "":
                return None
            n = normalize(tune_key, v)
            if "value" in n:
                return n["value"]
        return None

    infill = num_or_off("infill", 0, 100)
    pat = None
    for v in (pick("pattern"), base.get("pattern")):
        v = str(v or "").strip().lower()
        if not v or v in PATTERNS:
            pat = v or None
            break
    idle = norm_or_off("idleTemp", "idle_temperature")
    fh = pick("force")
    fh = fh if isinstance(fh, dict) else {}
    force = {}
    for r in HOUSE_FORCE:
        v = fh.get(r["key"])
        if v is None or str(v).strip() == "":
            continue
        n = normalize(r["key"], v)
        if "value" in n:
            force[r["key"]] = n["value"]
    return {
        "infillPct": infill,
        "infill": None if infill is None else _fmt_num(infill) + "%",
        "pattern": pat,
        "minLayer": num_or_off("minLayer", 0.04, 1.2),
        "primeVolume": num_or_off("primeVolume", 1, 150),
        "ribLength": num_or_off("ribLength", 0, 50),
        "towerBrim": num_or_off("towerBrim", 0, 20),
        # A brim, when there is one, is outer only with this gap.
        "brimGap": num_or_off("brimGap", 0, 2),
        "primeTower": norm_or_off("primeTower", "enable_prime_tower"),
        "idleTemp": None if idle is None else int(idle),
        "supports": "ai" if str(pick("supports") or "").strip() == "ai" else None,
        "force": force,
    }


def rules_for_config(c: dict | None) -> dict:
    c = c if isinstance(c, dict) else {}
    return house_conf(c.get("house"), prefs_base(c))


def house_conflict(R) -> str | None:
    """Preferences no file can follow at once: the reason, or None."""
    F = (R or {}).get("force") or {}
    if F.get("layer_height") is not None and R.get("minLayer") is not None and float(F["layer_height"]) < R["minLayer"]:
        return f"The layer height setting ({F['layer_height']} mm) is under the minimum layer height ({_fmt_num(R['minLayer'])} mm)."
    if F.get("brim_type") is not None and R.get("brimGap") is not None and F["brim_type"] not in ("outer_only", "no_brim"):
        return "With a brim gap set, a brim is always outer only, so the fixed brim type can only be outer_only or no_brim."
    if F.get("enable_support") is not None and R.get("supports") == "ai":
        return "Supports follow the AI and Supports is also fixed on or off - clear one of them."
    return None


def house_view(c: dict | None) -> dict:
    """What the Settings page needs to show the preferences."""
    c = c if isinstance(c, dict) else {}
    base = prefs_base(c)
    saved = c.get("house") if isinstance(c.get("house"), dict) else {}
    house = {k: str(saved.get(k, base.get(k)) or "") for k in PREF_KEYS}
    force = saved.get("force", base.get("force"))
    house["force"] = {k: str(v) for k, v in (force if isinstance(force, dict) else {}).items() if k in FORCE_BY_KEY}
    meta = [{**r, **{k: TUNE[r["key"]].get(k) for k in ("kind", "lo", "hi", "vals")}} for r in HOUSE_FORCE]
    return {"house": house, "patterns": PATTERNS, "flexi": c.get("flexiDesigners") or [], "forceMeta": meta,
            "presets": [{"id": k, "label": p["label"], "house": p["house"], "flexi": p["flexi"]} for k, p in PRESETS.items()]}


def house_from_message(msg: dict) -> tuple:
    """The Settings page's preferences -> (house, flexi designers, error or None)."""
    h = msg.get("house") if isinstance(msg.get("house"), dict) else {}
    house = {k: (str(h.get(k)).strip()[:40] if h.get(k) is not None else "") for k in PREF_KEYS}
    fh = h.get("force") if isinstance(h.get("force"), dict) else {}
    force = {}
    for k, v in fh.items():
        if k not in FORCE_BY_KEY or v is None or str(v).strip() == "":
            continue
        n = normalize(k, v)
        if "error" in n:
            return None, None, f"{FORCE_BY_KEY[k]['label']}: {n['error']}."
        force[k] = n["value"]
    house["force"] = force
    flexi = [str(x).strip()[:80] for x in (msg.get("flexi") or []) if str(x).strip()][:100]
    err = house_conflict(house_conf(house, PREFS_OFF))
    return (None, None, err) if err else (house, flexi, None)


def is_flexi(texts=(), designer="", designers=()):
    for t in texts:
        m = FLEXI_RE.search(str(t or ""))
        if m:
            return {"flexi": True, "why": f'"{m.group(1)}" in "{str(t)[:60]}"'}
    d = str(designer or "").strip().lower()
    if d and any(str(x).strip().lower() == d for x in designers or ()):
        return {"flexi": True, "why": f"{designer} is on the flexi designer list"}
    return {"flexi": False, "why": None}


def _val_of(row):
    s = row.get("set")
    return str(s if s is not None and str(s).strip() != "" else row.get("value", ""))


def _num_of(row):
    m = re.search(r"-?\d+(?:\.\d+)?", _val_of(row))
    return float(m.group(0)) if m else float("nan")


def _note(notes, row, reason):
    notes.append({"key": row.get("key"), "value": str(row.get("value") or ""), "reason": "house rule: " + reason})


def _same(key, row, want):
    n = normalize(key, _val_of(row))
    return n.get("value") == want


def house_rules(ps, settings, h):
    """ps: current settings; settings: the AI's rows; h: {rules, flexi, supportPaint, structural}.
    Returns {settings (allowed to be written), notes [{key, value, reason}]}. Order: core, fixed settings, prime tower, tower size, brim, idle temperature,
    supports follow the AI, flexi marked no supports."""
    h = h or {}
    R = h.get("rules") or house_conf({})
    res = _core_rules(ps, settings, R, h)
    res = _force_rules(ps, R, h, res)
    res = _tower_rules(R, res)
    res = _prime_rules(ps, R, res)
    res = brim_rules(ps, R, res)
    res = _idle_rules(R, res, h.get("machine"))
    res = _support_rules(ps, R, h, res)
    return _flexi_off_rules(h, res)


def _core_rules(ps, settings, R, h):
    flexi = bool(h.get("flexi") and h["flexi"].get("flexi"))
    structural = bool(h.get("structural") and h["structural"].get("is"))
    designer_supports = str((ps or {}).get("enable_support")) == "1"
    out, notes = [], []
    density = pattern = None
    infill_why = lambda: f"infill is {R['infill']}" + (f" {R['pattern']}" if R.get("pattern") else "") + " unless the part is structural"
    for row in settings or []:
        key = str(row.get("key") or "").strip()
        if key in SUPPORT_KEYS:
            # RULE: the AI never changes a flexi's supports (they grow into the joint gaps and fuse them).
            if flexi:
                _note(notes, row, f"flexi - supports stay as the designer set them ({h['flexi'].get('why') or 'flexi'})")
                continue
            # RULE: supports the designer painted are never switched off.
            sp = h.get("supportPaint")
            if key == "enable_support" and designer_supports and not ON.match(_val_of(row).strip()) and (sp is None or sp > 0):
                _note(notes, row, f"the designer painted supports on {sp} faces; they stay on" if sp else "supports stay on - the painted supports could not be counted")
                continue
        if key == "layer_height" and R.get("minLayer") is not None and _num_of(row) < R["minLayer"]:
            _note(notes, row, f"layers never below {_fmt_num(R['minLayer'])} mm")
            continue
        if key == "sparse_infill_density" and R.get("infillPct") is not None:
            if not structural:
                # Saying nothing beats a "blocked" row when the AI already asked for the house value.
                if not _same(key, row, R["infill"]):
                    _note(notes, row, infill_why())
                continue
            density = row
            continue
        if key == "sparse_infill_pattern" and R.get("pattern") is not None:
            pattern = row
            continue
        out.append(row)
    if R.get("infillPct") is not None:
        d = R["infill"]
        if structural and density:
            n = _num_of(density)
            if n >= R["infillPct"]:
                d = _fmt_num(n) + "%"
            else:
                _note(notes, density, f"structural infill is never under the house {R['infill']}")
        out.append({"key": "sparse_infill_density", "label": "Infill (structural)" if structural else "Infill (house)", "value": d, "set": d,
                    "why": (h["structural"].get("why") or "structural part") if structural else "house default"})
    if R.get("pattern") is not None:
        if pattern and not _same("sparse_infill_pattern", pattern, R["pattern"]):
            _note(notes, pattern, infill_why() if R.get("infillPct") is not None and not structural else f"infill pattern is {R['pattern']}")
        out.append({"key": "sparse_infill_pattern", "label": "Infill pattern (house)", "value": R["pattern"], "set": R["pattern"], "why": "house default"})
    return {"settings": out, "notes": notes}


def _force_rules(ps, R, h, res):
    """Each fixed setting replaces the AI's row for that key. Never on a flexi's supports, never
    turning painted supports off, never under the minimum layer (the save refuses that pair too)."""
    F = R.get("force") or {}
    keys = [k for k in F if k in FORCE_BY_KEY]
    if not keys:
        return res
    flexi = bool(h.get("flexi") and h["flexi"].get("flexi"))
    designer_supports = str((ps or {}).get("enable_support")) == "1"
    sp = h.get("supportPaint")
    painted = sp is None or sp > 0
    held = []
    for k in keys:
        why = None
        if k == "enable_support" and R.get("supports") == "ai":
            why = "supports follow the AI"
        elif flexi and k in SUPPORT_KEYS:
            why = f"flexi - supports stay as the designer set them ({h['flexi'].get('why') or 'flexi'})"
        elif k == "enable_support" and F[k] == "0" and designer_supports and painted:
            why = f"the designer painted supports on {sp} faces; they stay on" if sp else "supports stay on - the painted supports could not be counted"
        elif k == "layer_height" and R.get("minLayer") is not None and float(F[k]) < R["minLayer"]:
            why = f"layers never below {_fmt_num(R['minLayer'])} mm"
        if why:
            res["notes"].append({"key": k, "value": F[k], "reason": "house rule: " + why})
            continue
        held.append(k)
    settings = []
    for row in res["settings"]:
        if row.get("key") in held:
            if not _same(row["key"], row, F[row["key"]]):
                _note(res["notes"], row, f"you set this for every file ({F[row['key']]})")
            continue
        settings.append(row)
    for k in held:
        r = {"key": k, "label": FORCE_BY_KEY[k]["label"] + " (house)", "value": F[k], "set": F[k], "why": "house rule"}
        if FORCE_BY_KEY[k].get("allSlots"):
            r["allSlots"] = True
        settings.append(r)
    return {"settings": settings, "notes": res["notes"]}


def _tower_rules(R, res):
    """The prime tower itself, when the user set it on or off. Runs before the size rules, so with
    the tower off they have no tower to act on."""
    if R.get("primeTower") is None:
        return res
    settings = []
    for row in res["settings"]:
        if row.get("key") == "enable_prime_tower":
            if not _same("enable_prime_tower", row, R["primeTower"]):
                _note(res["notes"], row, "the prime tower is always " + ("on" if R["primeTower"] == "1" else "off"))
            continue
        settings.append(row)
    settings.append({"key": "enable_prime_tower", "label": "Prime tower (house)", "value": "On" if R["primeTower"] == "1" else "Off",
                     "set": R["primeTower"], "why": "house rule"})
    return {"settings": settings, "notes": res["notes"]}


def _prime_rules(ps, R, res):
    """The prime tower's size, when the user set it. Only for a project that has a tower; rib
    length only for rib walls."""
    on = [k for k, (rk, _) in PRIME_KEYS.items() if R.get(rk) is not None]
    if not on:
        return res
    kept = []
    for row in res["settings"]:
        if row.get("key") in on:
            want = _fmt_num(R[PRIME_KEYS[row["key"]][0]])
            if not _same(row["key"], row, want):
                _note(res["notes"], row, f"the prime tower size is yours ({want})")
            continue
        kept.append(row)
    ai_tower = next((x for x in kept if x.get("key") == "enable_prime_tower"), None)
    tower = ON.match(_val_of(ai_tower).strip()) if ai_tower else str((ps or {}).get("enable_prime_tower")) == "1"
    if tower:
        rib = (ps or {}).get("wipe_tower_wall_type") is None or str(ps.get("wipe_tower_wall_type")) == "rib"
        for k in on:
            if k == "wipe_tower_extra_rib_length" and not rib:
                continue
            v = _fmt_num(R[PRIME_KEYS[k][0]])
            kept.append({"key": k, "label": PRIME_KEYS[k][1], "value": v, "set": v, "why": "house prime tower"})
    return {"settings": kept, "notes": res["notes"]}


def brim_rules(ps, R, res):
    """A brim, when a part has one, is outer only with the user's gap. Whether there is one is the
    AI's brim_type when it set one, else the project's; no brim stays no brim, and the width stays
    the AI's. The AI's own gap is replaced by the user's."""
    if R.get("brimGap") is None:
        return res
    settings, notes, ai_type = [], res["notes"], None
    for row in res["settings"]:
        if row.get("key") == "brim_object_gap":
            if normalize("brim_object_gap", _val_of(row)).get("value") == _fmt_num(R["brimGap"]):
                continue  # the AI already asked for the user's gap: nothing to report
            notes.append({"key": "brim_object_gap", "value": str(row.get("value") or ""), "reason": f"house rule: the brim gap is yours ({_fmt_num(R['brimGap'])} mm)"})
            continue
        if row.get("key") == "brim_type":
            ai_type = ai_type or row
            continue
        settings.append(row)
    ai_norm = (normalize("brim_type", _val_of(ai_type)).get("value") or _val_of(ai_type).strip()) if ai_type else None
    kind = ai_norm if ai_type else str((ps or {}).get("brim_type") or "auto_brim")  # Orca's own default is auto
    if kind == "no_brim":
        if ai_type:
            settings.append(ai_type)
        return {"settings": settings, "notes": notes}
    if ai_type and ai_norm != "outer_only":
        notes.append({"key": "brim_type", "value": str(ai_type.get("value") or ""), "reason": "house rule: a brim is outer only"})
    gap = _fmt_num(R["brimGap"])
    settings.append({"key": "brim_type", "label": "Brim type (house)", "value": "outer_only", "set": "outer_only",
                     "why": (ai_type.get("why") if ai_type and ai_norm == "outer_only" and ai_type.get("why") else "house brim: outer only")})
    settings.append({"key": "brim_object_gap", "label": "Brim gap (house)", "value": gap + " mm", "set": gap, "why": "house brim gap"})
    return {"settings": settings, "notes": notes}


def _idle_rules(R, res, ctx=None):
    """The temperature parked heads hold, one number for every filament (allSlots: written over
    mixed materials too). Only on a printer with several heads: one head never parks."""
    if R.get("idleTemp") is None:
        return res
    if ctx and ctx.get("heads") == 1:
        return res
    want = str(R["idleTemp"])
    settings = []
    for row in res["settings"]:
        if row.get("key") == "idle_temperature":
            if not _same("idle_temperature", row, want):
                _note(res["notes"], row, f"parked heads hold {want} C")
            continue
        settings.append(row)
    settings.append({"key": "idle_temperature", "label": "Idle temperature (house)", "value": want + " C", "set": want, "why": "house rule", "allSlots": True})
    return {"settings": settings, "notes": res["notes"]}


def _support_rules(ps, R, h, res):
    """Supports: follow the AI.
      flexi                          -> supports off
      AI says on, project has them   -> the project's own support settings
      AI says on, project has none   -> on, with the AI's settings
      AI says off                    -> off, unless the designer painted supports (core rule)
      AI says nothing                -> the project's own setting
    Fixed support settings (bed only, interface fan, ...) still apply."""
    if R.get("supports") != "ai":
        return res
    if h.get("flexi") and h["flexi"].get("flexi"):
        settings = [r for r in res["settings"] if r.get("key") != "enable_support"]
        settings.append({"key": "enable_support", "label": "Supports (flexi)", "value": "off", "set": "0",
                         "why": f"flexi - no supports ({h['flexi'].get('why') or 'flexi'})"})
        return {"settings": settings, "notes": res["notes"]}
    ai = next((r for r in res["settings"] if r.get("key") == "enable_support"), None)
    if not ai or not ON.match(_val_of(ai).strip()) or str((ps or {}).get("enable_support")) != "1":
        return res
    settings = []
    for r in res["settings"]:
        if r.get("key") in SUPPORT_KEYS and r.get("key") != "enable_support" and r.get("why") != "house rule":
            _note(res["notes"], r, "the project already has supports, so its own support settings are used")
            continue
        settings.append(r)
    return {"settings": settings, "notes": res["notes"]}


def _flexi_off_rules(h, res):
    """A model the user marked "flexi - no supports" for this run prints with supports off, painted
    ones too. The panel does not offer the mark
    yet; flexi_for() can pass it as flexi["noSupports"]."""
    if not (h.get("flexi") and h["flexi"].get("noSupports")):
        return res
    settings = [r for r in res["settings"] if r.get("key") != "enable_support"]
    settings.append({"key": "enable_support", "label": "Supports (flexi)", "value": "off", "set": "0", "why": "marked flexi - no supports"})
    return {"settings": settings, "notes": res["notes"]}


# Settings whose stored form differs between slicers: {key: {canonical value: older form}}.
# OrcaSlicer 2.5 made arc fitting an enum; older slicers and forks keep a bool.
LEGACY_FORMS = {"enable_arc_fitting": {"disabled": "0", "enabled": "1"}}


def current_values(ps, key):
    """The project's current value(s) for key, each in canonical form (so "250", "250.0" and
    "250,250" all read as 250, and arc fitting "0" reads as disabled). Per-extruder vectors may be
    stored as a list or a comma-joined string; empty and "nil" entries (unset slots) are dropped.
    Returns (canonical list, raw list)."""
    raw = []
    for v in as_list((ps or {}).get(key)) if key in (ps or {}) else []:
        raw.extend(x.strip() for x in (v.split(",") if TUNE.get(key, {}).get("kind") in ("num", "pct") else [v]))
    raw = [x for x in raw if x and x.lower() != "nil"]
    canon = []
    for x in raw:
        n = normalize(key, x) if key in TUNE else {}
        canon.append(n.get("value", x))
    return canon, raw


def stored_form(key, value, raw_current):
    """value (canonical) in the form this project stores key: (value, None) or (None, why)."""
    legacy = LEGACY_FORMS.get(key)
    if legacy and raw_current and all(x in legacy.values() for x in raw_current):
        if value not in legacy:
            return None, f"this slicer stores {key} as on/off only"
        return legacy[value], None
    return value, None


def plan_rows(ps, ai_rows, h):
    """Everything the panel shows: each row is 'apply' (tickable), 'same', 'blocked' or 'advice'.
    h["machine"] is machine_context() (built from ps when absent); every value is capped to it."""
    h = dict(h or {})
    ctx = h.get("machine") or machine_context(ps)
    h["machine"] = ctx
    limits = machine_limits(ctx)
    hr = house_rules(ps, ai_rows, h)
    types = [t.strip().upper() for t in as_list((ps or {}).get("filament_type")) if t.strip()]
    one_material = bool(types) and all(t == types[0] for t in types)
    n_fil = max(len(as_list((ps or {}).get("filament_settings_id"))), len(types), 1)
    rows, seen = [], set()
    for row in hr["settings"]:
        key = str(row.get("key") or "").strip()
        shown = str(row.get("value") or "")
        base = {"key": key, "label": row.get("label") or key, "value": shown, "why": row.get("why") or "", "from": row.get("from")}
        if not key:
            continue
        if key in seen:
            rows.append({**base, "status": "blocked", "reason": "suggested twice; the first one was used"})
            continue
        seen.add(key)
        if key not in TUNE:
            rows.append({**base, "status": "advice", "reason": "change this one by hand in Orca"})
            continue
        n = normalize(key, _val_of(row))
        if "error" in n:
            rows.append({**base, "status": "blocked", "reason": n["error"]})
            continue
        all_slots = bool(row.get("allSlots")) and TUNE[key]["filament"]
        cur, cur_raw = current_values(ps, key)
        cur_now = cur_raw[0] if cur_raw else None
        if cur and all(c == n["value"] for c in cur) and not (all_slots and len(cur) < n_fil):
            rows.append({**base, "status": "same", "set": n["value"], "reason": f"already {n['value']}"})
            continue
        # RULE: one value for a per-filament key only when every slot holds the same material,
        # unless the user's preference is one value for every head (idle temperature, interface fan).
        if TUNE[key]["filament"] and not one_material and not all_slots:
            rows.append({**base, "status": "blocked", "reason": "the slots hold different materials; set it per filament in Orca"})
            continue
        # RULE: the value fits this machine and this filament (capped, or refused when unknown).
        capped, cap_note, cap_block = cap_value(key, n["value"], limits)
        if cap_block:
            rows.append({**base, "status": "blocked", "reason": cap_block})
            continue
        if cap_note:
            n = {"value": capped}
            m = re.match(r"^\s*-?\d+(?:\.\d+)?\s*(\S*)", shown)
            unit = m.group(1) if m else ""
            base["value"] = capped + (" " + unit if unit else "")
            base["why"] = (base["why"] + " · " if base["why"] else "") + cap_note
            base["capped"] = True
            if cur and all(c == n["value"] for c in cur) and not (all_slots and len(cur) < n_fil):
                rows.append({**base, "status": "same", "set": n["value"], "reason": f"already {n['value']}"})
                continue
        # RULE: written in the form this project's slicer stores (e.g. arc fitting 0/1 on older slicers).
        out_val, form_block = stored_form(key, n["value"], cur_raw)
        if form_block:
            rows.append({**base, "status": "blocked", "reason": form_block})
            continue
        if cur_raw:
            base["from"] = cur_now   # what Orca has now, in its own form, over the AI's reading of it
        rows.append({**base, "status": "apply", "set": out_val, "current": cur_now, "filament": TUNE[key]["filament"], **({"allSlots": True} if all_slots else {})})
    for nt in hr["notes"]:
        rows.append({"key": nt["key"], "label": nt["key"], "value": nt["value"], "why": "", "status": "blocked", "reason": nt["reason"]})
    return rows


# =============================================================================
# Prompt and answer
# =============================================================================
def house_line(R, ctx=None) -> str:
    """The SAFETY and USER PREFERENCES lines of the prompt. Safety rules always apply; a preference
    is stated only when the person set it in Settings, so with none set every choice is the AI's.
    The same rules are enforced in code after the answer."""
    structural = (" When the part is structural (it carries a load, takes a screw, clips or hangs something), set \"structural\" to {\"is\":true,\"why\":\"...\"}.")
    if R.get("supports") == "ai":
        sup = (" On flexi or articulated models supports are always off (they grow into the joint gaps and fuse them) - do not suggest supports for those."
               " On every other model always give enable_support (1 or 0); when the project already has supports and they are needed, its own support settings are kept.")
    else:
        sup = (" On flexi or articulated models, support settings stay exactly as the designer set them (supports grow into the joint gaps and fuse them) - do not suggest support changes for those.")
    safety = ("SAFETY (always enforced after you answer): stay inside LIMITS." + sup +
              " Supports the designer painted stay on. When an area of a non-flexi model needs support the designer did not give it, say where in \"watch\" (e.g. \"wing tips overhang - paint supports there\").")
    prefs = []
    if R.get("infillPct") is not None:
        pat = f" {R['pattern']}" if R.get("pattern") else ""
        prefs.append(f"infill is {R['infill']}{pat} unless the part is structural; if it is, give the infill density you want ({R['infill']} or more).")
    elif R.get("pattern"):
        prefs.append(f"The infill pattern is always {R['pattern']}.")
    if R.get("minLayer") is not None:
        prefs.append(f"Layer height is never below {_fmt_num(R['minLayer'])} mm.")
    pt = [x for x in (f"prime volume {_fmt_num(R['primeVolume'])} mm3" if R.get("primeVolume") is not None else None,
                      f"rib length {_fmt_num(R['ribLength'])} mm" if R.get("ribLength") is not None else None,
                      f"tower brim {_fmt_num(R['towerBrim'])} mm" if R.get("towerBrim") is not None else None) if x]
    if R.get("primeTower") == "0":
        prefs.append("The prime tower is always off (enable_prime_tower 0) - do not suggest turning it on or changing its size.")
    elif R.get("primeTower") == "1":
        prefs.append("The prime tower is always on (enable_prime_tower 1) - do not suggest turning it off.")
    if R.get("primeTower") != "0" and pt:
        prefs.append(f"The prime tower's size is fixed ({', '.join(pt)}) - do not suggest prime tower size changes.")
    if R.get("idleTemp") is not None and not (ctx and ctx.get("heads") == 1):
        prefs.append(f"Parked heads hold {R['idleTemp']} C while another head prints (idle_temperature {R['idleTemp']}) - do not suggest idle or standby temperatures.")
    if R.get("brimGap") is not None:
        prefs.append(f"A brim, when a part needs one, is always outer only (brim_type outer_only) with a {_fmt_num(R['brimGap'])} mm gap "
                     "(brim_object_gap) - decide only whether a brim is needed and its width.")
    F = R.get("force") or {}
    if F:
        prefs.append("These are fixed for every file, so do not suggest them: " + ", ".join(f"{k} {v}" for k, v in F.items()) + ".")
    if R.get("supports") == "ai":
        prefs.append("YOU decide whether supports are needed on every non-flexi model.")
    if prefs:
        pl = ("USER PREFERENCES (the person chose these in Settings; they are enforced after you answer, so work inside them and decide everything else yourself): "
              + " ".join(prefs))
    else:
        pl = "USER PREFERENCES: none. Every setting is yours to decide from your analysis of this model."
    return safety + structural + "\n" + pl


# The areas every answer decides, in the order a person reads them. Each is decided for THIS
# model, so the sheet shows a full plan, not only the settings that happened to differ.
DECISION_AREAS = [
    ("Layers", "layer_height and initial_layer_print_height: from the visible detail, the gentle slopes where steps show, the part's size and the nozzle"),
    ("Walls and skins", "wall_loops, top_shell_layers, bottom_shell_layers, only_one_wall_top, detect_thin_wall: from strength needs, thin features and the flat tops"),
    ("Infill", "sparse_infill_density and sparse_infill_pattern: from how the part is used and how much of it is skin versus interior"),
    ("Supports", "enable_support and, when on, support_type, support_threshold_angle, support_on_build_plate_only, support_top_z_distance: from the overhang and floating numbers"),
    ("Adhesion", "brim_type, brim_width, skirt_loops, elefant_foot_compensation: from bed contact, height against base, and the material's warping"),
    ("Surface", "seam_position, ironing_type, resolution, enable_arc_fitting: from where the visible faces are, the flat tops and the mesh density"),
    ("Speeds", "outer_wall_speed, inner_wall_speed, sparse_infill_speed, internal_solid_infill_speed, top_surface_speed, initial_layer_speed, plus bridge_speed and overhang speeds when the numbers call for it"),
    ("Material", "nozzle and bed temperatures, fan_min_speed, fan_max_speed, slow_down_layer_time: from the filament in the slots and how small the layers are"),
]


def model_system(R, ctx=None) -> str:
    return "\n".join([
        "You are an expert 3D printing engineer. Your job is to work out the BEST POSSIBLE OrcaSlicer settings for this specific model, on this specific printer, with this specific filament. You decide them from your own analysis, the way an expert would before slicing a print that matters - not by keeping a profile and not by applying a generic recipe.",
        "The printer can be anything: a bed slinger, a CoreXY, one with a filament changer or several tool heads. It is described under PRINTER, MACHINE LIMITS and MATERIAL HANDLING (from the active printer preset); go by those, never by what a typical printer can do.",
        "You are given: the plate render saved in the project (an image, when there is one); geometry MEASURED from the meshes (sizes, the tallest part against its base, steep and mild overhangs, floating undersides, bed contact, flat tops, gentle slopes, mesh detail, how much of the solid is skin, paint); the settings Orca would slice with right now; and the filament in each slot. The numbers are the truth; the image and names tell you what the object is and which faces people will see. Do not invent geometry you were not given.",
        "STEP 1 - ANALYZE. Before choosing anything, work out: what the object is; how it will be used (display piece, toy, functional or mechanical part, enclosure, wearable, print-in-place, and so on); what matters most for THIS print (surface finish on which faces, strength in which direction, dimensional accuracy, flexibility, print time, material use); and what could make it fail (overhangs, bridges, a tall part on a small base, warping for this material and footprint, thin or tiny features, stringing). Put this in \"analysis\".",
        "STEP 2 - DECIDE every area below from that analysis. Give a settings row for each key you decide, even when your value happens to match what Orca has now (the person wants to see the whole plan; matching rows are shown as already set). The current settings are only the starting point for \"from\" - they are often the designer's profile for a different printer, or a generic default, and are not a reason to keep a value. Each \"why\" must point to something in this model, this printer or this filament, not a general habit.",
        *[f"  - {a}: {d}." for a, d in DECISION_AREAS],
        "SPEEDS: spend time only where someone will see it, and never slow a whole print down for detail it does not have. Visible detail, small parts and short layers want slower outer walls and top surfaces; large, simple or hidden areas want inner walls, infill and solid infill as fast as the filament allows. The flow limit is speed (mm/s) x line width (mm) x layer height (mm) <= filament_max_volumetric_speed (mm3/s): work it out from the numbers given, stay just under it for hidden features, and say the mm3/s in \"why\" when a speed is set by that limit. Never exceed the printer's max speeds, and scale speeds, layer heights and line widths to the nozzle diameter given. Temperatures follow the filament in the slots, not the designer's file.",
        house_line(R, ctx),
        "These keys can be applied with one click, so prefer them: " + ", ".join(TUNE) + ". Other Orca keys are allowed but are shown as advice to set by hand.",
        "Write in American English (color, not colour).",
        "Answer with ONE JSON object and nothing else, no code fence, this shape:",
        '{"analysis":{"object":"what it is","use":"how it will be used","priorities":["what matters most for this print, most important first"],"risks":["what could make it fail"]},"summary":"one sentence on the plan","settings":[{"key":"brim_width","label":"Brim width","value":"8 mm","set":"8","from":"5 mm","why":"tall part on a small base"}],"structural":{"is":false,"why":null},"watch":["short warnings, most important first"],"orientation":"one sentence, or null if the plate is fine as is"}',
        f'analysis: priorities and risks at most 4 each, a few words each. settings: at most {MAX_SETTINGS} entries, grouped by the areas above in that order; "from" is the current value when yours differs, else null; "why" under 20 words. watch: at most 5. Keep values in the units Orca shows.',
        '"set" is the exact value Orca stores for that key, with no units: plain numbers (0.12, 220, 3), percentages with a % sign (15%), on/off as 1 or 0, and choices as Orca\'s internal value (tree(auto), normal(auto), auto_brim, outer_only, brim_ears, no_brim, aligned, no ironing). One value per key - never a range or a list. Use null for advice that is not a single Orca setting.',
    ])


def parse_analysis(a):
    """The AI's read of the model: {object, use, priorities, risks}, or None."""
    if not isinstance(a, dict):
        return None
    txt = lambda v: str(v).strip()[:200] if v is not None and str(v).strip() else None
    lst = lambda v: [str(x).strip()[:120] for x in (v if isinstance(v, list) else []) if x is not None and str(x).strip()][:4]
    out = {"object": txt(a.get("object")), "use": txt(a.get("use")), "priorities": lst(a.get("priorities")), "risks": lst(a.get("risks"))}
    return out if any(out.values()) else None


def parse_suggestion(text):
    s = str(text or "")
    a, b = s.find("{"), s.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        j = json.loads(s[a:b + 1])
    except ValueError:
        return None
    if not isinstance(j, dict):
        return None
    st = lambda v: None if v is None else str(v)
    rows = []
    for x in (j.get("settings") if isinstance(j.get("settings"), list) else [])[:MAX_SETTINGS]:
        if not isinstance(x, dict):
            continue
        r = {"key": st(x.get("key")) or "", "label": st(x.get("label")) or st(x.get("key")) or "", "value": st(x.get("value")) or "",
             "set": st(x.get("set")), "from": st(x.get("from")), "why": st(x.get("why")) or ""}
        if r["key"] or r["label"]:
            rows.append(r)
    sj = j.get("structural")
    structural = ({"is": sj.get("is") is True or sj.get("is") == "true", "why": st(sj.get("why"))} if isinstance(sj, dict)
                  else {"is": sj is True, "why": None})
    out = {
        "analysis": parse_analysis(j.get("analysis")),
        "summary": st(j.get("summary")) or "",
        "settings": rows,
        "watch": [str(w) for w in (j.get("watch") if isinstance(j.get("watch"), list) else [])[:5] if w],
        "orientation": st(j.get("orientation")),
        "structural": structural,
    }
    return out if (out["settings"] or out["summary"]) else None


# The JSON shape every provider is held to. All three accept this subset of JSON
# Schema for structured output: every object closed, every property required,
# null allowed through a type list, no numeric or length limits.
_NULLABLE_STR = {"type": ["string", "null"]}
RESPONSE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["analysis", "summary", "settings", "structural", "watch", "orientation"],
    "properties": {
        "analysis": {"type": "object", "additionalProperties": False, "required": ["object", "use", "priorities", "risks"],
                     "properties": {"object": {"type": "string"}, "use": {"type": "string"},
                                    "priorities": {"type": "array", "items": {"type": "string"}},
                                    "risks": {"type": "array", "items": {"type": "string"}}}},
        "summary": {"type": "string"},
        "settings": {"type": "array", "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["key", "label", "value", "set", "from", "why"],
            "properties": {"key": {"type": "string"}, "label": {"type": "string"}, "value": {"type": "string"},
                           "set": _NULLABLE_STR, "from": _NULLABLE_STR, "why": {"type": "string"}},
        }},
        "structural": {"type": "object", "additionalProperties": False, "required": ["is", "why"],
                       "properties": {"is": {"type": "boolean"}, "why": _NULLABLE_STR}},
        "watch": {"type": "array", "items": {"type": "string"}},
        "orientation": _NULLABLE_STR,
    },
}


def provider_of(name):
    return name if name in PROVIDERS else PROVIDER_DEFAULT


def model_info(provider, model):
    return PROVIDERS[provider_of(provider)]["models"].get(model)


def model_label(provider, model):
    m = model_info(provider, model)
    return m["label"].split(" (")[0] if m else model


def model_price(model, provider="anthropic", day=None):
    """(input, output) USD per million tokens on `day` ("YYYY-MM-DD", default today, local
    time), or None when the provider lists no price for this model."""
    p = model_info(provider, model)
    if not p or p.get("in") is None or p.get("out") is None:
        return None
    day = day or time.strftime("%Y-%m-%d")
    price = (p["in"], p["out"])
    for start, i, o in sorted(p.get("later") or []):
        if day >= start:
            price = (i, o)
    return price


def project_view(path, known=None):
    """The panel header for the open project before any Flight: its name ("Untitled project" when
    it has never been saved), keeping the plate numbers a Flight measured for the same project."""
    name = os.path.splitext(os.path.basename(path))[0] if path else "Untitled project"
    if known and known.get("name") == name:
        return known
    return {"name": name, "plate": None, "of": None}


def estimate_cost(model, usage, provider="anthropic", day=None):
    price = model_price(model, provider, day)
    if price is None or not usage:
        return None
    return round(((usage.get("input_tokens") or 0) * price[0] + (usage.get("output_tokens") or 0) * price[1]) / 1e6, 4)


class AIError(RuntimeError):
    """A provider call that failed, with a message a person can act on.

    kind: auth, rate, quota, timeout, model, blocked, network, busy, refused, malformed, schema, other.
    """

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def _host_name(provider):
    return PROVIDERS[provider_of(provider)]["host"].split("://", 1)[-1]


def _error_message(raw):
    """Pull the human part out of an error body from any of the three APIs."""
    try:
        j = json.loads(raw)
    except ValueError:
        return (raw or "").strip()[:300]
    e = j.get("error") if isinstance(j, dict) else None
    if isinstance(e, dict):
        return str(e.get("message") or e.get("status") or e.get("type") or "").strip()
    if isinstance(j, list) and j and isinstance(j[0], dict):          # Gemini sometimes wraps it in a list
        return _error_message(json.dumps(j[0]))
    return str(e or "").strip()


def _error_code(raw):
    try:
        e = json.loads(raw).get("error")
        return str(e.get("code") or e.get("type") or e.get("status") or "") if isinstance(e, dict) else ""
    except (ValueError, AttributeError):
        return ""


def _http_error(provider, model, code, raw):
    who = PROVIDERS[provider_of(provider)]["short"]
    msg = _error_message(raw) or f"HTTP {code}"
    low, ecode = msg.lower(), _error_code(raw).lower()
    if code in (401, 403) or "api key not valid" in low or "api_key_invalid" in low or "invalid api key" in low or "incorrect api key" in low:
        return AIError("auth", f"{who} rejected the API key ({code}). Check it in Settings. ({msg})")
    if code == 429 and ("quota" in low or "billing" in low or "credit" in low or "insufficient_quota" in ecode):
        return AIError("quota", f"{who} says this account is out of quota or credit (429). Check billing with {who}. ({msg})")
    if code == 429:
        return AIError("rate", f"Rate limited by {who} (429). Wait a minute and try again.")
    if code in (408, 504):
        return AIError("timeout", f"{who} timed out ({code}). Try again.")
    if code in (500, 502, 503, 529):
        return AIError("busy", f"{who} is busy or having trouble ({code}). Try again in a minute.")
    if code == 404 or (code == 400 and "model" in low and ("not found" in low or "not supported" in low or "invalid" in low or "does not exist" in low or "unknown" in low)):
        return AIError("model", f'{who} did not accept the model "{model}": {msg}')
    if code == 400 and any(w in low for w in ("schema", "response_format", "output_config", "responsejsonschema", "json_schema", "text.format")):
        return AIError("schema", f"{who} refused the answer format: {msg}")
    if code == 400 and ("credit balance" in low or "billing" in low):
        return AIError("quota", f"{who} says this account is out of credit. Check billing with {who}. ({msg})")
    return AIError("other", f"{who} answered {code}: {msg}")


def _post_json(provider, model, url, headers, body, timeout=None):
    """POST JSON with the standard library and return the decoded answer, or raise AIError."""
    who = PROVIDERS[provider_of(provider)]["short"]
    timeout = timeout or TIMEOUT_S
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers=dict({"content-type": "application/json"}, **headers))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            raw = e.read().decode("utf-8", "replace")
        except Exception:
            raw = ""
        raise _http_error(provider, model, e.code, raw) from None
    except PermissionError:
        host = _host_name(provider)
        raise AIError("blocked", f"Orca has not allowed the plugin to reach {host} yet. If Orca is asking, allow it, then try again. "
                                 "Otherwise re-enable the plugin to see the prompt again.") from None
    except (TimeoutError, socket.timeout):
        raise AIError("timeout", f"{who} did not answer within {timeout} s. Try again, or pick a faster model.") from None
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            raise AIError("timeout", f"{who} did not answer within {timeout} s. Try again, or pick a faster model.") from None
        if isinstance(e.reason, PermissionError):
            host = _host_name(provider)
            raise AIError("blocked", f"Orca has not allowed the plugin to reach {host} yet. If Orca is asking, allow it, then try again.") from None
        raise AIError("network", f"Could not reach {who}: {e.reason}") from None
    except OSError as e:
        raise AIError("network", f"Could not reach {who}: {e}") from None
    try:
        j = json.loads(raw)
    except ValueError:
        raise AIError("malformed", f"{who} sent an answer that is not JSON. Try again.") from None
    if not isinstance(j, dict):
        raise AIError("malformed", f"{who} sent an answer in an unexpected shape. Try again.")
    return j


# ---- the three providers: same inputs, same output ------------------------------------------
# Each takes (key, model, system, text, image_b64 or None, schema or None, max_tokens, base)
# and returns {"text", "usage": {"input_tokens", "output_tokens"}, "model"}.

def _ask_anthropic(key, model, system, text, image, schema, max_tokens, base):
    content = []
    if image:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image}})
    content.append({"type": "text", "text": text})
    body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": content}]}
    if schema:
        body["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
    j = _post_json("anthropic", model, base.rstrip("/") + "/v1/messages",
                   {"x-api-key": key, "anthropic-version": API_VERSION}, body)
    stop = j.get("stop_reason")
    if stop == "refusal":
        raise AIError("refused", "Claude declined to answer this one. Try again, or try another model.")
    if stop == "schema_enforcement_failed":
        raise AIError("malformed", "Claude's answer did not fit the settings sheet. Press Fly again.")
    out = "\n".join(c.get("text", "") for c in j.get("content", []) or [] if isinstance(c, dict) and c.get("type") == "text").strip()
    if not out:
        raise AIError("malformed", f"Claude answered with no text (stop_reason {stop}). Press Fly again.")
    u = j.get("usage") or {}
    return {"text": out, "usage": {"input_tokens": u.get("input_tokens") or 0, "output_tokens": u.get("output_tokens") or 0},
            "model": j.get("model") or model}


GEMINI_BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT"}


def _ask_gemini(key, model, system, text, image, schema, max_tokens, base):
    m = model[len("models/"):] if model.startswith("models/") else model
    parts = []
    if image:
        parts.append({"inlineData": {"mimeType": "image/png", "data": image}})
    parts.append({"text": text})
    gen = {"maxOutputTokens": max_tokens}
    if schema:
        gen.update(responseMimeType="application/json", responseJsonSchema=schema)
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": parts}], "generationConfig": gen}
    url = base.rstrip("/") + "/v1beta/models/" + urllib.parse.quote(m, safe="-._") + ":generateContent"
    j = _post_json("gemini", model, url, {"x-goog-api-key": key}, body)
    block = (j.get("promptFeedback") or {}).get("blockReason")
    if block:
        raise AIError("refused", f"Gemini declined to answer this one ({block}). Try again, or try another model.")
    cands = j.get("candidates") or []
    c0 = cands[0] if cands and isinstance(cands[0], dict) else {}
    finish = c0.get("finishReason")
    if finish in GEMINI_BLOCKED:
        raise AIError("refused", f"Gemini declined to answer this one ({finish}). Try again, or try another model.")
    ps = ((c0.get("content") or {}).get("parts")) or []
    out = "".join(p.get("text", "") for p in ps if isinstance(p, dict) and not p.get("thought")).strip()
    if not out:
        raise AIError("malformed", f"Gemini answered with no text (finishReason {finish}). Press Fly again.")
    u = j.get("usageMetadata") or {}
    return {"text": out, "usage": {"input_tokens": u.get("promptTokenCount") or 0,
                                   "output_tokens": (u.get("candidatesTokenCount") or 0) + (u.get("thoughtsTokenCount") or 0)},
            "model": j.get("modelVersion") or m}


def _ask_openai(key, model, system, text, image, schema, max_tokens, base):
    content = []
    if image:
        content.append({"type": "input_image", "image_url": "data:image/png;base64," + image})
    content.append({"type": "input_text", "text": text})
    body = {"model": model, "instructions": system, "input": [{"role": "user", "content": content}],
            "max_output_tokens": max_tokens, "store": False}
    if schema:
        body["text"] = {"format": {"type": "json_schema", "name": "settings_sheet", "schema": schema, "strict": True}}
    j = _post_json("openai", model, base.rstrip("/") + "/v1/responses", {"authorization": "Bearer " + key}, body)
    if j.get("error"):
        raise AIError("other", "OpenAI reported an error: " + (_error_message(json.dumps(j)) or "unknown"))
    texts, refusal = [], None
    for item in j.get("output") or []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for c in item.get("content") or []:
            if isinstance(c, dict) and c.get("type") == "output_text":
                texts.append(c.get("text") or "")
            elif isinstance(c, dict) and c.get("type") == "refusal":
                refusal = c.get("refusal") or "no reason given"
    out = "".join(texts).strip()
    if refusal and not out:
        raise AIError("refused", f"OpenAI declined to answer this one ({refusal}). Try again, or try another model.")
    if not out:
        why = (j.get("incomplete_details") or {}).get("reason") or j.get("status")
        raise AIError("malformed", f"OpenAI answered with no text ({why}). Press Fly again.")
    u = j.get("usage") or {}
    return {"text": out, "usage": {"input_tokens": u.get("input_tokens") or 0, "output_tokens": u.get("output_tokens") or 0},
            "model": j.get("model") or model}


_ASK = {"anthropic": _ask_anthropic, "gemini": _ask_gemini, "openai": _ask_openai}


def ask_ai(provider, key, model, system, text, image=None, schema=None, max_tokens=MAX_OUTPUT_TOKENS, base=None):
    """One call to the chosen provider. Raises AIError with a readable message.

    If the provider refuses the structured-output schema itself (an older model, an account
    without the feature), asks once more without it: the prompt still demands the same JSON
    and parse_suggestion still checks it.
    """
    provider = provider_of(provider)
    base = base or PROVIDERS[provider]["host"]
    try:
        r = _ASK[provider](key, model, system, text, image, schema, max_tokens, base)
    except AIError as e:
        if e.kind != "schema" or not schema:
            raise
        r = _ASK[provider](key, model, system, text, image, None, max_tokens, base)
    r["provider"] = provider
    return r


def ask_for_suggestion(provider, key, model, req, base=None):
    """Brief in, parsed settings sheet out - the same shape whichever provider answered."""
    r = ask_ai(provider, key, model, req["system"], req["text"], req.get("image"), RESPONSE_SCHEMA, base=base)
    sug = parse_suggestion(r["text"])
    if not sug:
        who = PROVIDERS[provider_of(provider)]["short"]
        raise AIError("malformed", f"{who} did not answer with a settings sheet. Press Fly again.")
    return {"suggestion": sug, "model": r["model"], "usage": r["usage"], "provider": r["provider"],
            "cost": estimate_cost(model, r["usage"], provider)}


# ---- provider settings in the capability config (pure: testable offline) ------------------
# Layout: {"provider": "gemini", "keys": {"anthropic": "...", "gemini": "..."}, "models": {...}}.
# 0.3.x saved one Anthropic key and model as "api_key" / "model"; both are still read and
# move under "keys" / "models" the next time settings are saved.

def _saved_key(c, provider):
    k = str((c.get("keys") or {}).get(provider) or "") if isinstance(c.get("keys"), dict) else ""
    if not k and provider == "anthropic":
        k = str(c.get("api_key") or "")
    return k


def key_for(c, provider, env=None):
    """(key, "saved" | "env" | None) for one provider."""
    provider = provider_of(provider)
    k = _saved_key(c, provider)
    if k:
        return k, "saved"
    for name in PROVIDERS[provider]["env"]:
        k = (env if env is not None else os.environ).get(name, "")
        if k:
            return k, "env"
    return "", None


def model_for(c, provider):
    provider = provider_of(provider)
    m = (c.get("models") or {}).get(provider) if isinstance(c.get("models"), dict) else None
    if not m and provider == "anthropic":
        m = c.get("model")
    m = str(m or "").strip()
    return m if m and MODEL_RE.match(m) else PROVIDERS[provider]["default"]


def provider_views(c, env=None):
    out = []
    for pid, p in PROVIDERS.items():
        k, src = key_for(c, pid, env)
        m = model_for(c, pid)
        out.append({"id": pid, "label": p["label"], "placeholder": p["placeholder"], "host": _host_name(pid),
                    "env": p["env"][0], "key_set": bool(k), "key_tail": k[-4:] if k else None, "key_source": src,
                    "model": m, "custom": m not in p["models"],
                    "models": [{"id": i, "label": x["label"]} for i, x in p["models"].items()]})
    return out


def _migrate_ai_config(c):
    keys = c.get("keys") if isinstance(c.get("keys"), dict) else {}
    models = c.get("models") if isinstance(c.get("models"), dict) else {}
    if c.get("api_key") and not keys.get("anthropic"):
        keys["anthropic"] = str(c["api_key"])
    if c.get("model") and not models.get("anthropic"):
        models["anthropic"] = str(c["model"])
    c.pop("api_key", None)
    c.pop("model", None)
    c["keys"], c["models"] = keys, models


def apply_ai_settings(c, msg):
    """Fold the Settings form's provider, key and model into config c. Returns an error or None."""
    prov = msg.get("provider") if msg.get("provider") in PROVIDERS else provider_of(c.get("provider"))
    k = str(msg.get("key") or "").strip()
    if k and not KEY_RES[prov].match(k):
        p = PROVIDERS[prov]
        return f"That does not look like a {p['label']} API key" + (f" (they start with {p['placeholder'].rstrip('.')})." if prov != "gemini" else ".")
    m = str(msg.get("model") or "").strip()
    if m and not MODEL_RE.match(m):
        return "That model name has characters a model name never has. Use the name from the provider's model list, like " + PROVIDERS[prov]["default"] + "."
    _migrate_ai_config(c)
    c["provider"] = prov
    if k:
        c["keys"][prov] = k
    if m:
        c["models"][prov] = m
    return None


def clear_key(c, provider):
    provider = provider_of(provider)
    if isinstance(c.get("keys"), dict):
        c["keys"].pop(provider, None)
    if provider == "anthropic":
        c.pop("api_key", None)


# ---- saved settings in Orca's orca_plugins/config.json (read at load time) ----------------
# Capability config is not reachable from register_capabilities(), so the load-time reads below
# (which host and which folder to ask permission for, and the settings of the plugin's old name)
# open Orca's config.json next to the installed plugin folder. Orca 2.5 keeps it as
# {"config": [{"plugin_key", "capability", "capability_type", "plugin_version", "cap_config"}]};
# an entry outlives uninstalling its plugin. Anything unexpected falls back to the defaults.

CAPABILITY_NAME = "Aviator"
# Earlier releases were called "AI Settings Advisor". Orca keys saved settings by plugin file and
# capability name, so a renamed plugin starts empty; its first load copies the old settings over.
LEGACY_CAPABILITY_NAMES = ("AI Settings Advisor",)


def plugin_key_for(plugin_file):
    """Orca's key for a local plugin: the file stem reduced to letters, digits, _, - and ."""
    stem = os.path.splitext(os.path.basename(str(plugin_file or "")))[0]
    return re.sub(r"[^A-Za-z0-9_.-]", "", stem)


def read_plugin_config(plugin_file):
    """Orca's orca_plugins/config.json as parsed JSON, or None."""
    try:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(plugin_file))), "config.json")
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _as_dict(v):
    if isinstance(v, str) and v[:1] == "{":
        try:
            v = json.loads(v)
        except ValueError:
            return None
    return v if isinstance(v, dict) else None


def _looks_like_ours(node):
    return isinstance(node, dict) and (
        (node.get("provider") in PROVIDERS and ("house" in node or "keys" in node)) or bool(node.get("api_key")))


def _find_settings(node, depth=0):
    """Fallback for a config.json in an unknown layout: the first dict that looks like ours."""
    if depth > 6:
        return None
    node = _as_dict(node) if isinstance(node, str) else node
    if _looks_like_ours(node):
        return node
    kids = node.values() if isinstance(node, dict) else node if isinstance(node, list) else ()
    for v in kids:
        hit = _find_settings(v, depth + 1)
        if hit is not None:
            return hit
    return None


def stored_settings(root, names=None, plugin_key=None):
    """(capability name, saved settings) for the first of names that has an entry in config.json,
    preferring this plugin's own key; (None, None) when there is none. Without names: Aviator,
    then the old names."""
    names = tuple(names or (CAPABILITY_NAME,) + LEGACY_CAPABILITY_NAMES)
    entries = root.get("config") if isinstance(root, dict) else None
    if isinstance(entries, list):
        for name in names:
            hits = [e for e in entries if isinstance(e, dict) and e.get("capability") == name
                    and str(e.get("capability_type") or "script").lower() in ("script", "unknown", "")]
            hits.sort(key=lambda e: e.get("plugin_key") != plugin_key)
            for e in hits:
                cfg = _as_dict(e.get("cap_config"))
                if cfg is not None:
                    return name, cfg
        return None, None
    hit = _find_settings(root)  # an older or unknown layout
    return (names[0], hit) if hit is not None else (None, None)


def legacy_settings(root, plugin_key=None):
    """The old plugin's saved settings when Aviator has none of its own yet, else None."""
    name, cfg = stored_settings(root, plugin_key=plugin_key)
    if name in LEGACY_CAPABILITY_NAMES and cfg:
        return dict(cfg)
    return None


def migrate_config(stored, legacy, version=""):
    """What the capability should start with. stored: its own config ({} if never saved); legacy:
    legacy_settings(); version: get_config_version(), empty when the config was never saved (so a
    config reset to defaults later is not filled in again). -> (config, migrated?)"""
    stored = stored if isinstance(stored, dict) else {}
    if stored or version or not legacy:
        return stored, False
    c = json.loads(json.dumps(legacy))
    c["migratedFrom"] = LEGACY_CAPABILITY_NAMES[0]
    return c, True


def saved_provider(plugin_file, root=None):
    """The provider saved in Settings, so Orca asks for that host only at load. A provider switched
    later is covered by Orca's runtime prompt on the first call."""
    root = read_plugin_config(plugin_file) if root is None else root
    p = _stored_for(plugin_file, root).get("provider")
    return p if p in PROVIDERS else PROVIDER_DEFAULT


def _stored_for(plugin_file, root):
    return stored_settings(root, plugin_key=plugin_key_for(plugin_file))[1] or {}


def open_at_start(c):
    """Settings > "Open Aviator when Orca starts": on unless turned off."""
    return not (isinstance(c, dict) and c.get("openAtStart") is False)


def saved_open_at_start(plugin_file, root=None):
    """The open-at-start choice saved in Settings, read at load: only then is threading asked for."""
    root = read_plugin_config(plugin_file) if root is None else root
    return open_at_start(_stored_for(plugin_file, root))


def saved_library_dir(plugin_file, root=None):
    """The library folder saved in Settings, read at load time so Orca asks for that folder only."""
    root = read_plugin_config(plugin_file) if root is None else root
    return library_dir(_stored_for(plugin_file, root))


# =============================================================================
# One analysis, start to finish (no orca calls: testable offline)
# =============================================================================
def gather(copy_path, plate_index=0, project_name=None, live=None):
    """Read the exported copy -> everything the brief needs. live: live_config() of the active
    presets, read on the UI thread; without it the machine comes from the copy alone."""
    with zipfile.ZipFile(copy_path) as zf:
        names = {i.filename.lstrip("/"): i for i in zf.infolist()}
        ps = {}
        if "Metadata/project_settings.config" in names:
            try:
                ps = json.loads(zf.read(names["Metadata/project_settings.config"]).decode("utf-8"))
            except ValueError:
                ps = {}
        ms = zf.read(names["Metadata/model_settings.config"]).decode("utf-8", "replace") if "Metadata/model_settings.config" in names else ""
        pl = plates_from_model_settings(ms)
        plates = pl["plates"]
        idx = plate_index if 0 <= plate_index < len(plates) else 0
        plate = plates[idx] if plates else None
        only = set(plate["objects"]) if plate and len(plates) > 1 and plate["objects"] else None
        try:
            facts = facts_3mf(zf, only=only, names=pl["names"])
        except Exception as e:  # a strange mesh must not stop the brief
            facts = {"ok": False, "reason": f"{type(e).__name__}: {e}"}
        plate_id = plate["id"] if plate else 1
        thumb_name = pick_vision_thumb([(n, i.file_size) for n, i in names.items()], plate_id)
        thumb = base64.b64encode(zf.read(names[thumb_name])).decode("ascii") if thumb_name else None
    obj_ids = (plate["objects"] if plate and len(plates) > 1 else list(pl["names"]))
    objects = [{"name": pl["names"].get(i, f"object {i}"), "extruder": pl["extruders"].get(i)} for i in obj_ids if i in pl["names"]]
    return {"ps": ps, "facts": facts, "objects": objects, "plate": {"n": plate_id, "of": max(len(plates), 1)},
            "machine": machine_context(ps, live), "thumb": thumb, "thumb_name": thumb_name, "name": project_name or os.path.basename(copy_path)}


def legacy_target(c) -> bool:
    """A config saved by 0.3 before Target printer existed: it keeps 0.3's default target."""
    c = c if isinstance(c, dict) else {}
    return "targetPrinter" not in c and any(k in c for k in ("api_key", "model", "keys", "models", "house", "flexiDesigners", "provider"))


# 0.3 converted every project to one printer when none was chosen; only a config saved by 0.3
# keeps that default.
LEGACY_TARGET = "snapmaker u1"


def resolve_target(cfg_value, names, legacy=False):
    """The printer preset Analyze switches to. "" or not set -> none (keep the project's printer,
    whatever it is); a saved name -> that name if Orca still has it. legacy (a 0.3 config that never
    saved a target): 0.3's default, the first 0.4 preset of the printer 0.3 was built for."""
    names = [str(n) for n in names or []]
    if cfg_value is None and not legacy:
        return ""
    if cfg_value is None:
        first = [n for n in names if LEGACY_TARGET in n.lower()]
        return next((n for n in first if "0.4" in n), first[0] if first else "")
    v = str(cfg_value)
    return v if v in names else ""


# =============================================================================
# Convert a project to the target printer, keeping the designer's colors
# =============================================================================
# Orca's own printer switch resets every filament slot's color when the slot's
# preset is replaced, so a painted Bambu model turns one color. Instead the
# plugin writes a converted COPY and opens that:
#   - printer and filament side from a template project saved for the target
#     printer (captured once from Orca's own switch, kept in the plugin folder);
#   - process side from the source, but only geometry keys the target's process
#     profiles define, never the source printer's tuning (speeds, accelerations,
#     temperatures, flow, retraction, cooling, gcode hooks);
#   - filament slots keep the designer's colors; the template's presets and types
#     stay (so temps are right for the target); a slot whose type differs is reported;
#   - stale embedded preset members stripped, printer id in slice_info patched,
#     object extruders past the target's slot count set to 1.
CONVERT_PROCESS_KEYS = set("""
adaptive_layer_height bottom_shell_layers bottom_shell_thickness bottom_solid_infill_flow_ratio
bottom_surface_pattern bridge_acceleration bridge_angle bridge_density bridge_flow bridge_no_support
bridge_speed brim_object_gap brim_type brim_width default_acceleration default_jerk description
detect_narrow_internal_solid_infill detect_overhang_wall detect_thin_wall draft_shield
elefant_foot_compensation enable_arc_fitting enable_overhang_speed enable_prime_tower enable_support
enforce_support_layers ensure_vertical_shell_thickness exclude_object filename_format
filter_out_gap_fill flush_into_infill flush_into_objects flush_into_support fuzzy_skin
fuzzy_skin_point_distance fuzzy_skin_thickness gap_fill_enabled gap_fill_target gap_infill_speed
gcode_add_line_number gcode_comments gcode_label_objects independent_support_layer_height
infill_combination infill_direction infill_jerk infill_wall_overlap initial_layer_acceleration
initial_layer_infill_speed initial_layer_jerk initial_layer_line_width initial_layer_print_height
initial_layer_speed initial_layer_travel_speed inner_wall_acceleration inner_wall_jerk
inner_wall_line_width inner_wall_speed interface_shells internal_bridge_speed
internal_bridge_support_thickness internal_solid_infill_acceleration
internal_solid_infill_line_width internal_solid_infill_pattern internal_solid_infill_speed
ironing_flow ironing_spacing ironing_speed ironing_type layer_height line_width max_bridge_length
max_travel_detour_distance min_bead_width min_feature_size min_width_top_surface
minimum_sparse_infill_area only_one_wall_first_layer only_one_wall_top ooze_prevention
outer_wall_acceleration outer_wall_jerk outer_wall_line_width outer_wall_speed overhang_1_4_speed
overhang_2_4_speed overhang_3_4_speed overhang_4_4_speed overhang_speed_classic
overhang_totally_speed post_process precise_outer_wall precise_z_height preheat_steps preheat_time
prime_tower_brim_width prime_tower_width prime_volume print_flow_ratio print_sequence
process_flow_support raft_contact_distance raft_expansion raft_first_layer_density
raft_first_layer_expansion raft_layers reduce_crossing_wall reduce_infill_retraction renamed_from
resolution role_based_wipe_speed seam_gap seam_position single_extruder_multi_material_priming
skirt_distance skirt_height skirt_loops slice_closing_radius slicing_mode
slowdown_for_curled_perimeters small_perimeter_speed small_perimeter_threshold smooth_coefficient
sparse_infill_acceleration sparse_infill_density sparse_infill_line_width sparse_infill_pattern
sparse_infill_speed spiral_mode standby_temperature_delta support_angle support_base_pattern
support_base_pattern_spacing support_bottom_interface_spacing support_bottom_z_distance
support_critical_regions_only support_expansion support_filament support_interface_bottom_layers
support_interface_filament support_interface_loop_pattern support_interface_pattern
support_interface_spacing support_interface_speed support_interface_top_layers support_line_width
support_material_synchronize_layers support_object_xy_distance support_on_build_plate_only
support_speed support_style support_threshold_angle support_top_z_distance support_type
thick_bridges timelapse_type top_shell_layers top_shell_thickness top_solid_infill_flow_ratio
top_surface_acceleration top_surface_jerk top_surface_line_width top_surface_pattern
top_surface_speed travel_acceleration travel_jerk travel_speed tree_support_adaptive_layer_height
tree_support_auto_brim tree_support_branch_angle tree_support_branch_diameter
tree_support_branch_distance tree_support_brim_width tree_support_wall_count
tree_support_with_infill wall_distribution_count wall_generator wall_infill_order wall_loops
wall_transition_angle wall_transition_filter_deviation wall_transition_length wipe_on_loops
wipe_speed wipe_tower_cone_angle wipe_tower_extra_rib_length wipe_tower_extra_spacing
wipe_tower_filament wipe_tower_no_sparse_layers wipe_tower_rotation_angle wipe_tower_wall_type
xy_contour_compensation xy_hole_compensation""".split())
CONVERT_NEVER = set("""
print_settings_id inherits name from version is_custom_defined compatible_printers compatible_printers_condition
print_compatible_printers printer_settings_id printer_model printer_variant curr_bed_type default_bed_type
different_settings_to_system wipe_tower_x wipe_tower_y flush_volumes_matrix flush_volumes_vector flush_multiplier
filament_colour filament_type filament_settings_id extruder_clearance_height_to_lid extruder_clearance_height_to_rod
extruder_clearance_radius bed_exclude_area printable_area printable_height
post_process filename_format description renamed_from setting_id instantiation""".split())
CONVERT_TUNING_RE = re.compile(r"speed|accel|jerk|temperature|_delta$|timelapse|exclude_object|arc_fitting|ooze|flow|pressure|retract|z_hop|fan|cooling|slow_down|standby|gcode|travel|wipe|overhang_[0-9]|precise|resonance|smooth|junction|max_volumetric|extruder_clearance|spiral|role_base")
CONVERT_SLOT_KEYS = ("support_filament", "support_interface_filament")
_PS, _MS, _SI = "Metadata/project_settings.config", "Metadata/model_settings.config", "Metadata/slice_info.config"
_STALE_RE = re.compile(r"^Metadata/(machine_settings_|process_settings_|filament_settings_).*\.config$")


def resolve_process(wanted, names, printer_id):
    """Which installed process preset the template's id means: exact, then '0.20 X' -> '0.20mm X',
    then a Standard preset for this printer and nozzle."""
    wanted = str(wanted or "")
    if not names:
        return {"id": wanted, "how": "kept (no preset list)"}
    if wanted in names:
        return {"id": wanted, "how": "exact"}
    mm = re.sub(r"^(\d+\.\d+)\s", r"\1mm ", wanted)
    if mm in names:
        return {"id": mm, "how": "mm inserted"}
    nozzle = (re.search(r"\(([\d.]+) nozzle\)", printer_id or "") or [None, None])[1]
    model = re.sub(r" \(.*$", "", str(printer_id or ""))
    cand = next((n for n in names if "Standard" in n and "@" + model in n and (not nozzle or f"({nozzle} nozzle)" in n)), None)
    return {"id": cand, "how": "closest installed"} if cand else {"id": wanted, "how": "not installed"}


def _read_ps(zf, what):
    if _PS not in zf.namelist():
        raise ValueError(what + " is not a project 3MF (no project_settings.config)")
    try:
        return json.loads(zf.read(_PS).decode("utf-8"))
    except ValueError:
        raise ValueError(what + "'s project_settings.config is not valid JSON") from None


def project_printer(path):
    with zipfile.ZipFile(path) as zf:
        ps = _read_ps(zf, "the file")
    return str(ps.get("printer_model") or ""), str(ps.get("printer_settings_id") or "")


# Filament options that are not named filament_* (a fallback for when Orca's own list of a
# filament preset's keys is not at hand, e.g. in the offline tests).
FILAMENT_EXTRA_KEYS = set("""
nozzle_temperature nozzle_temperature_initial_layer nozzle_temperature_range_low nozzle_temperature_range_high
cool_plate_temp cool_plate_temp_initial_layer eng_plate_temp eng_plate_temp_initial_layer hot_plate_temp
hot_plate_temp_initial_layer textured_plate_temp textured_plate_temp_initial_layer supertack_plate_temp
supertack_plate_temp_initial_layer textured_cool_plate_temp textured_cool_plate_temp_initial_layer
fan_min_speed fan_max_speed fan_cooling_layer_time slow_down_layer_time slow_down_min_speed
slow_down_for_layer_cooling close_fan_the_first_x_layers full_fan_speed_layer overhang_fan_speed
overhang_fan_threshold enable_overhang_bridge_fan additional_cooling_fan_speed reduce_fan_stop_start_freq
dont_slow_down_outer_wall default_filament_colour temperature_vitrification required_nozzle_HRC
chamber_temperature activate_chamber_temp_control enable_pressure_advance pressure_advance
adaptive_pressure_advance adaptive_pressure_advance_bridges adaptive_pressure_advance_model
adaptive_pressure_advance_overhangs activate_air_filtration during_print_exhaust_fan_speed
complete_print_exhaust_fan_speed""".split())


def _grow_slots(out, keys, F, V, n):
    """Grow every per-filament array from F slots to n (repeat the last slot). Arrays that hold one
    entry per filament AND per nozzle variant (F*V long) grow by whole V-blocks. Printer arrays (one
    per tool head) are never touched, which is why the filament key list matters: on a 4-head printer
    with 4 slots a head array and a slot array are the same length."""
    grown = []
    for k in sorted(keys):
        v = out.get(k)
        if not isinstance(v, list) or not v:
            continue
        if len(v) == F:
            out[k] = v + [v[-1]] * (n - F)
        elif V > 1 and len(v) == F * V:
            out[k] = v + v[-V:] * (n - F)
        else:
            continue
        grown.append(k)
    if "filament_self_index" in out and isinstance(out["filament_self_index"], list):
        out["filament_self_index"] = [str(i + 1) for i in range(n) for _ in range(max(V, 1))]
    # Purge volumes are sized to the slot count; Orca builds new ones for the larger set.
    for k in ("flush_volumes_matrix", "flush_volumes_vector"):
        out.pop(k, None)
    return grown


def convert_project(src_path, tpl_path, out_path, process_names=None, filament_keys=None):
    """Write a copy of src converted to the template's printer. Returns a report dict."""
    with zipfile.ZipFile(src_path) as src, zipfile.ZipFile(tpl_path) as tpl:
        sp, tp0 = _read_ps(src, "the project"), _read_ps(tpl, "the printer template")
        target = str(tp0.get("printer_model") or "")
        if not target:
            raise ValueError("the printer template has no printer_model")
        frm = str(sp.get("printer_model") or sp.get("printer_settings_id") or "unknown printer")
        if str(sp.get("printer_model") or "") == target:
            return {"already": True, "printer": {"from": frm, "to": target}}
        heads = max(len(as_list(tp0.get("nozzle_diameter"))), 1)
        slots = max(heads, len(as_list(tp0.get("filament_settings_id"))), 1)
        tp = json.loads(json.dumps(tp0))
        for k, v in list(tp.items()):  # every filament array covers every slot (repeat the last)
            if k.startswith("filament_") and isinstance(v, list) and 0 < len(v) < slots:
                tp[k] = v + [v[-1]] * (slots - len(v))
        # Every color the project uses comes across, even past the printer's tool heads: the person
        # decides in Orca how to fit them (merge colors, reassign, or print with filament swaps).
        colors = [c.strip() for c in as_list(sp.get("filament_colour")) if c.strip()]
        if len(colors) > slots:
            F = slots
            fv = as_list(tp.get("filament_extruder_variant"))
            V = len(fv) // F if fv and len(fv) % F == 0 else 1
            keys = (set(filament_keys or ()) | FILAMENT_EXTRA_KEYS | {k for k in tp if k.startswith("filament_")}) \
                - {"compatible_printers", "compatible_prints", "inherits", "filament_map_2"}
            _grow_slots(tp, keys, F, V, len(colors))
            slots = len(colors)
        out = dict(tp)
        carried, skipped = [], []
        for k in sp:
            if k in CONVERT_NEVER or k not in CONVERT_PROCESS_KEYS or CONVERT_TUNING_RE.search(k):
                continue
            if k not in tp:
                skipped.append(k)
                continue
            if json.dumps(tp[k]) != json.dumps(sp[k]):
                carried.append(k)
            out[k] = sp[k]
        notes = []
        for k in CONVERT_SLOT_KEYS:
            try:
                if int(str(out.get(k, "0"))) > slots:
                    notes.append(f"{k} was filament {out[k]}, set to default")
                    out[k] = "0"
            except ValueError:
                pass
        types = [t.strip() for t in as_list(sp.get("filament_type"))]
        over = len(colors) if len(colors) > heads else 0
        if colors:
            c = colors[:slots]
            out["filament_colour"] = c + [c[-1]] * (slots - len(c))
        tt = as_list(tp.get("filament_type"))
        mismatched = []
        for i, t in enumerate(types[: min(slots, len(colors) or len(types))]):
            mine = str(tt[i] if i < len(tt) else (tt[-1] if tt else ""))
            if t and mine and t.upper() != mine.upper():
                mismatched.append({"slot": i + 1, "was": t, "now": mine})
        out["different_settings_to_system"] = [";".join(sorted(carried))] + [""] * (slots + 1)
        proc = resolve_process(tp.get("print_settings_id"), process_names, tp.get("printer_settings_id"))
        out["print_settings_id"] = proc["id"]
        changed, remapped = [], 0
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                name = info.filename
                if _STALE_RE.match(name):
                    changed.append("stripped " + name)
                    continue
                data = src.read(info)
                if name == _PS:
                    data = json.dumps(out, indent=4).encode("utf-8")
                elif name == _SI:
                    xml = data.decode("utf-8", "replace")
                    patched = re.sub(r'(<(?:header_item|metadata) key="printer_model_id" value=")[^"]*(")', lambda m: m.group(1) + target + m.group(2), xml)
                    if patched != xml:
                        changed.append("printer id in slice_info set to " + target)
                    data = patched.encode("utf-8")
                elif name == _MS:
                    xml = data.decode("utf-8", "replace")

                    def fix(m):
                        nonlocal remapped
                        n = int(m.group(2))
                        if 1 <= n <= slots:
                            return m.group(0)
                        remapped += 1
                        return m.group(1) + "1" + m.group(3)
                    patched = re.sub(r'(<metadata key="extruder" value=")(\d+)("\s*/>)', fix, xml)
                    if remapped:
                        changed.append(f"{remapped} object extruder{'s' if remapped != 1 else ''} above {slots} set to 1")
                    data = patched.encode("utf-8")
                dst.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return {"already": False, "printer": {"from": frm, "to": target}, "process": proc, "carried": sorted(carried),
            "skipped": sorted(skipped), "colors": out.get("filament_colour") if colors else [], "mismatched": mismatched,
            "over": over, "heads": heads, "remapped": remapped, "notes": notes, "changed": changed, "slots": slots}


def template_name(target):
    """Plugin-folder file name of the printer template (no 'conf', 'cert' or 'secret' in it)."""
    return "printer-template-" + (re.sub(r"[^a-z0-9]+", "-", str(target).lower()).strip("-") or "target") + ".3mf"


def converted_name(target_model):
    """One fixed file per target printer. Orca grants a plugin's launch command verbatim, so a fixed
    path means the "open this file" prompt is answered once, not once per model."""
    short = str(target_model or "converted").strip() or "converted"
    return re.sub(r'[<>:"/\\|?*]+', "_", f"Converted to {short}.3mf")


def orca_exe():
    """Path of the running slicer (the plugin lives inside it)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetModuleFileNameW(None, buf, 32768):
            return buf.value
    except Exception:
        pass
    import sys
    return sys.executable


def flexi_for(g, designers, project_name):
    md = (g["facts"] or {}).get("metadata") or {}
    texts = [md.get("Title") or "", project_name or ""] + [o["name"] for o in g["objects"]] + [p.get("name") or "" for p in (g["facts"] or {}).get("parts") or []]
    return is_flexi(texts, md.get("Designer") or "", designers)


def build_request(g, rules, flexi, model, provider="anthropic"):
    """The provider-neutral request: system prompt, text brief, optional plate image (base64 PNG).
    "content" is the same brief as Anthropic content blocks, kept for older callers."""
    ctx = g.get("machine") or machine_context(g["ps"])
    lines = model_brief_lines(g["name"], g["facts"], g["objects"], g["ps"], g["plate"], flexi, ctx)
    text = "\n".join(lines + ["", "Return the JSON object now."])
    sig = json.dumps(rules, sort_keys=True)
    parts = lines + [model, g["thumb_name"] or "", PROMPT_VERSION, sig]
    if provider_of(provider) != "anthropic":   # Anthropic keys stay as before, so saved answers still hit
        parts.append(provider_of(provider))
    ckey = hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()
    text = ("Above: the plate render saved in the project.\n" if g["thumb"] else "(The project carries no plate render; go by the numbers.)\n") + text
    content = []
    if g["thumb"]:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": g["thumb"]}})
    content.append({"type": "text", "text": text})
    return {"lines": lines, "text": text, "image": g["thumb"] or None, "content": content, "key": ckey, "system": model_system(rules, ctx)}


# ---- The Flight pipeline, shared by the plugin and the companion (no orca calls) -------------
# The plugin's worker and the companion both run these four steps in this order; each caller
# only adds its own way of reporting progress and of getting the project copy.
def flight_measure(copy_path, plate_index=0, name=None, live=None):
    """Steps 1-2: read a project copy -> (gather() result, geometry fingerprint or None)."""
    g = gather(copy_path, plate_index, name, live)
    try:
        fp = fingerprint_file(copy_path, plate_index)
    except Exception:
        fp = None
    return g, fp


def flight_printer(g, fallback=""):
    """The printer preset the project is set up for (library copies are kept per printer)."""
    return (as_list(g["ps"].get("printer_settings_id")) or [""])[0] or (fallback or "")


def flight_answer(g, fp, c, records, printer, cache, key, force=False, reuse_file=None, on_ask=None):
    """Steps 3-4: the settings sheet for this plate, from the library, the answer cache or the AI.

    c: the settings dict (provider, keys, models, house, flexiDesigners); records: list_library();
    cache: the saved answers (list); key: the provider's API key. reuse_file names a library copy
    to take the answer from (the "Reuse its settings" button); otherwise a copy of this same
    geometry for this same printer is reused unless force. on_ask(label) is called just before
    the AI call. Returns {"error": message} or the answer with "cache" set to the new cache list
    when it changed (None when it did not)."""
    prov = provider_of(c.get("provider"))
    model = model_for(c, prov)
    rules = rules_for_config(c)
    flexi = flexi_for(g, c.get("flexiDesigners") or [], g.get("name"))
    req = build_request(g, rules, flexi, model, prov)
    lib_hit = None
    if reuse_file:
        lib_hit = next((r for r in records or [] if r.get("file") == reuse_file), None)
    elif not force and fp:
        lib_hit = next((r for r in find_repeats(records, fp["fp"], printer)
                        if (r.get("printer") or "") == (printer or "") and reuse_suggestion(r)), None)
    lib_sug = reuse_suggestion(lib_hit) if lib_hit else None
    cache = list(cache or [])
    hit = None if force or lib_sug else next((r for r in cache if r.get("key") == req["key"]), None)
    new_cache = None
    if lib_sug:
        sug = lib_sug
        meta = {"model": lib_hit.get("model"), "cost": None, "cached": False, "source": "library",
                "library": {"file": lib_hit["file"], "saved_at": lib_hit.get("saved_at")}}
    elif hit:
        sug, meta = hit["suggestion"], {"model": hit.get("model"), "cost": hit.get("cost"), "cached": True, "source": "cache"}
    else:
        if not key:
            return {"error": f"Add your {PROVIDERS[prov]['label']} API key in Settings first."}
        if on_ask:
            on_ask(model_label(prov, model))
        try:
            r = ask_for_suggestion(prov, key, model, req)
        except AIError as e:
            return {"error": str(e)}
        sug = r["suggestion"]
        meta = {"model": r["model"], "cost": r["cost"], "cached": False, "source": "ai"}
        new_cache = [x for x in cache if x.get("key") != req["key"]] + [{"key": req["key"], "at": time.time(), "suggestion": sug, **{k: meta[k] for k in ("model", "cost")}}]
    return {"suggestion": sug, "meta": meta, "provider": prov, "rules": rules, "flexi": flexi, "request": req,
            "library_hit": lib_hit, "cache": new_cache}


def flight_result(g, ans):
    """Step 5: the answer checked against the safety and house rules -> the settings sheet
    (rows with status apply / same / blocked / advice, plus summary, warnings and costs)."""
    sug, meta = ans["suggestion"], ans["meta"]
    sp = g["facts"].get("support_paint", {}).get("painted_tris") if g["facts"].get("ok") else None
    rows = plan_rows(g["ps"], sug["settings"], {"rules": ans["rules"], "flexi": ans["flexi"], "supportPaint": sp,
                                               "structural": sug["structural"], "machine": g["machine"]})
    res = {**sug, "rows": rows, "facts": g["facts"] if g["facts"].get("ok") else {"ok": False, "reason": g["facts"].get("reason")}, **meta,
           "machine": machine_summary(g["machine"]),
           # What was assumed shows first under Watch, so the person knows what to check.
           "watch": ["Assumed: " + a for a in g["machine"]["assumed"]] + list(sug.get("watch") or [])}
    res.pop("settings", None)
    res.pop("source", None)
    return res


# =============================================================================
# Geometry fingerprint (port of the idea in 3mf-explorer's lib/mesh.mjs)
# =============================================================================
# Re-saving a model rewrites its metadata, settings and often the order of its
# vertices, so a byte hash of the file misses copies that are geometrically the
# same. The fingerprint depends only on the SET of each mesh's vertices, taken
# relative to the mesh's own corner (so moving it on the bed changes nothing),
# and on the set of distinct meshes on the plate (so object order and the number
# of copies change nothing either).
FP_SCALE = 1000  # 3 decimals ~= 1 micron, stable across slicer round trips


def mesh_signature(verts, ntris=0):
    """One mesh -> 'vcount-tcount-hash-WxDxH'. Order of vertices and placement do not matter."""
    if not verts:
        return None
    mnx = min(v[0] for v in verts)
    mny = min(v[1] for v in verts)
    mnz = min(v[2] for v in verts)
    s = FP_SCALE
    q = sorted((round((x - mnx) * s), round((y - mny) * s), round((z - mnz) * s)) for x, y, z in verts)
    h = hashlib.sha1(b";".join(b"%d,%d,%d" % t for t in q)).hexdigest()[:16]
    dx = q[-1][0] / s  # sorted by x, and every coordinate starts at 0
    dy = max(t[1] for t in q) / s
    dz = max(t[2] for t in q) / s
    return f"{len(verts):x}-{int(ntris):x}-{h}-{dx:.2f}x{dy:.2f}x{dz:.2f}"


def _plate_mesh_leaves(zf, only=None, max_bytes=MAX_BYTES):
    """Every distinct mesh the plate's printable build items reach (components followed)."""
    infos = {i.filename.lstrip("/"): i for i in zf.infolist()}
    lower = {k.lower(): k for k in infos}
    budget = {"bytes": 0}
    docs = {}

    def load(path_key):
        key = str(path_key or "3D/3dmodel.model").lstrip("/")
        if key not in docs:
            real = infos.get(key) or infos.get(lower.get(key.lower(), ""))
            if real is None or budget["bytes"] + real.file_size > max_bytes:
                docs[key] = None
            else:
                budget["bytes"] += real.file_size
                docs[key] = parse_model(zf.read(real))
        return docs[key]

    root = load("3D/3dmodel.model")
    if not root:
        return {}
    leaves = {}

    def walk(path_key, objectid, depth):
        if depth > 8:
            return
        doc = load(path_key)
        obj = doc and doc["objects"].get(str(objectid))
        if not obj:
            return
        if obj["mesh"]:
            leaves.setdefault(f"{path_key or 'root'}#{objectid}", obj["mesh"])
            return
        for c in obj["components"]:
            walk(c["path"] or path_key, c["objectid"], depth + 1)

    for it in root["build"]:
        if it["printable"] == "0" or (only and str(it["objectid"]) not in only):
            continue
        walk(it["path"], it["objectid"], 0)
    return leaves


def fingerprint_3mf(zf, only=None, max_bytes=MAX_BYTES):
    """The plate's geometry fingerprint, or None when it has no readable mesh."""
    leaves = _plate_mesh_leaves(zf, only, max_bytes)
    sigs = sorted({s for s in (mesh_signature(m["verts"], len(m["tris"])) for m in leaves.values()) if s})
    if not sigs:
        return None
    return {"fp": hashlib.sha1("\n".join(sigs).encode("ascii")).hexdigest()[:20], "meshes": len(sigs),
            "triangles": sum(len(m["tris"]) for m in leaves.values())}


def plate_objects(zf, plate_index=0):
    """The root object ids on one plate, or None for 'every object' (one plate, or no plate list)."""
    names = {i.filename.lstrip("/") for i in zf.infolist()}
    ms = zf.read("Metadata/model_settings.config").decode("utf-8", "replace") if "Metadata/model_settings.config" in names else ""
    plates = plates_from_model_settings(ms)["plates"]
    idx = plate_index if 0 <= plate_index < len(plates) else 0
    plate = plates[idx] if plates else None
    return set(plate["objects"]) if plate and len(plates) > 1 and plate["objects"] else None


def fingerprint_file(path, plate_index=0):
    with zipfile.ZipFile(path) as zf:
        return fingerprint_3mf(zf, only=plate_objects(zf, plate_index))


# =============================================================================
# The optimized library: a folder of 3MF copies with the settings embedded,
# each with a small JSON record of what was decided (no orca calls: testable)
# =============================================================================
LIBRARY_VERSION = 1
LIBRARY_DIRNAME = "Aviator Library"
RECORD_EXT = ".aviator.json"
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])$", re.I)
# Path components Orca's plugin audit refuses whatever the user grants (plugin-permissions.md).
_DENIED_PARTS = {"secret", "secrets", "cert", "certs", "certificate", "certificates", "conf", "config"}


def default_library_dir(home=None, isdir=os.path.isdir):
    """~/Documents/Aviator Library, or ~/Aviator Library where there is no Documents folder."""
    home = home or os.path.expanduser("~")
    docs = os.path.join(home, "Documents")
    return os.path.join(docs if isdir(docs) else home, LIBRARY_DIRNAME)


def library_dir(c, home=None, isdir=os.path.isdir):
    v = str((c or {}).get("libraryDir") or "").strip()
    return os.path.abspath(os.path.expanduser(v)) if v else default_library_dir(home, isdir)


def check_library_dir(path):
    """An error message for a folder the library cannot use, else None."""
    p = str(path or "").strip()
    if not p:
        return None  # blank = the default
    p = os.path.expanduser(p)
    if not os.path.isabs(p):
        return "Give the library folder as a full path, for example C:\\Users\\you\\Documents\\Aviator Library."
    parts = [x.lower() for x in re.split(r"[\\/]+", p) if x]
    bad = next((x for x in parts if x in _DENIED_PARTS), None)
    if bad:
        return f"Orca never lets a plugin write to a folder named \"{bad}\". Pick another folder."
    if os.path.splitext(p)[1].lower() == ".3mf":
        return "That is a file name. Give the folder to keep the optimized copies in."
    return None


def library_permissions(lib):
    """The file permissions the library needs, and nothing more: read and write of the library
    folder and everything in it. OrcaSlicer 2.5's audit matches an exact path only against that
    one path, so a bare folder grant lets Aviator list the folder but blocks every copy and record
    inside it; the "<dir>/*" tree grant (the only wildcard, as the final component) covers the
    folder itself and every path below it (docs/HLSD/plugin-permissions.md, fs_grant_covers in
    PluginAuditManager.cpp, v2.5.4). There is no create permission to declare: making the folder
    asks the person once in Orca's own dialog."""
    lib = os.path.abspath(lib).rstrip("\\/")
    tree = lib + "/*"
    return {"fs_read": [tree], "fs_readwrite": [tree]}


def request_permissions(fn, **kw):
    """Call orca.request_permissions without ever stopping the plugin from loading: a keyword this
    OrcaSlicer does not know (its TypeError) is dropped and the call is made again, network first."""
    tries = [kw, {k: v for k, v in kw.items() if k == "network"}, {}]
    for i, t in enumerate(tries):
        try:
            fn(**t)
            return t
        except TypeError:
            if i == len(tries) - 1:
                raise
    return {}


def safe_name(s, maxlen=80):
    t = _BAD_NAME.sub(" ", str(s or ""))
    t = re.sub(r"\s+", " ", t).strip(" .")
    if not t or _RESERVED.match(t):
        t = (t + " model").strip() if t else "Untitled"
    return t[:maxlen].rstrip(" .") or "Untitled"


def library_file_for(lib, project_name, printer, fp, records, taken=()):
    """Where the optimized copy goes. One copy per model and printer: saving the same model for the
    same printer again replaces that copy; anything else gets a name not yet used in the folder."""
    for r in records or []:
        if r.get("fingerprint") == fp and (r.get("printer") or "") == (printer or "") and r.get("file"):
            return os.path.join(lib, r["file"])
    base = safe_name(project_name)
    if printer:
        base = safe_name(f"{base} - {printer}", 120)
    used = {str(x).lower() for x in taken} | {str(r.get("file") or "").lower() for r in records or []}
    name, n = base + ".3mf", 2
    while name.lower() in used or (name[:-4] + RECORD_EXT).lower() in used:
        name = f"{base} ({n}).3mf"
        n += 1
    return os.path.join(lib, name)


def record_path(file_3mf):
    return os.path.splitext(file_3mf)[0] + RECORD_EXT


def utc_now_iso(now=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now if now is not None else time.time()))


def build_record(file_3mf, project_name, ps, fp, suggestion, applied_rows, provider, model, source,
                 original=None, now=None):
    """What was decided for this model, kept beside its optimized copy."""
    ps = ps or {}
    sug = suggestion or {}
    return {
        "aviator": LIBRARY_VERSION,
        "plugin_version": PLUGIN_VERSION,
        "file": os.path.basename(file_3mf),
        "name": str(project_name or "Untitled"),
        "printer": str(as_list(ps.get("printer_settings_id"))[0] if as_list(ps.get("printer_settings_id")) else ""),
        "process": str(as_list(ps.get("print_settings_id"))[0] if as_list(ps.get("print_settings_id")) else ""),
        "filaments": [str(x) for x in as_list(ps.get("filament_settings_id"))],
        "fingerprint": (fp or {}).get("fp"),
        "meshes": (fp or {}).get("meshes"),
        "saved_at": utc_now_iso(now),
        "provider": provider_of(provider),
        "provider_label": PROVIDERS[provider_of(provider)]["label"],
        "model": model,
        "source": source,   # "ai", "cache" (same answer as before) or "library" (reused)
        "original": original or None,
        "analysis": sug.get("analysis"),
        "summary": sug.get("summary") or "",
        "structural": sug.get("structural"),
        "watch": list(sug.get("watch") or []),
        "orientation": sug.get("orientation"),
        "changed": [{"key": r["key"], "label": r.get("label") or r["key"], "from": r.get("current"),
                     "to": r.get("set"), "why": r.get("why") or ""} for r in applied_rows or []],
        "suggestion": {k: sug.get(k) for k in ("analysis", "summary", "settings", "structural", "watch", "orientation")},
    }


def parse_record(text, path=None):
    """A record read back from disk, or None when it is not one of ours."""
    try:
        j = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(j, dict) or not isinstance(j.get("aviator"), int) or not j.get("fingerprint") or not j.get("file"):
        return None
    if os.path.basename(str(j["file"])) != j["file"]:
        return None  # a record only ever names a file beside it
    sug = j.get("suggestion")
    if not isinstance(sug, dict) or not isinstance(sug.get("settings"), list):
        j["suggestion"] = None
    if path:
        j["_dir"] = os.path.dirname(path)
    return j


def list_library(lib):
    """Every record in the folder whose 3MF is still there, newest first. A missing folder is empty."""
    try:
        names = os.listdir(lib)
    except FileNotFoundError:
        return []
    have = {n.lower() for n in names}
    out = []
    for n in names:
        if not n.lower().endswith(RECORD_EXT):
            continue
        p = os.path.join(lib, n)
        try:
            with open(p, "r", encoding="utf-8") as f:
                r = parse_record(f.read(), p)
        except (OSError, UnicodeDecodeError):
            continue
        if r and r["file"].lower() in have:
            out.append(r)
    out.sort(key=lambda r: str(r.get("saved_at") or ""), reverse=True)
    return out


def write_record(file_3mf, rec):
    """Write the record beside its copy (temp file, then rename, so a reader never sees half)."""
    final = record_path(file_3mf)
    tmp = final + ".tmp"
    body = {k: v for k, v in rec.items() if not k.startswith("_")}
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(body, f, indent=2, ensure_ascii=False)
    os.replace(tmp, final)
    return final


def find_repeats(records, fp, printer=None):
    """Saved copies of this same geometry: the active printer's first, then newest first."""
    if not fp:
        return []
    hits = sorted((r for r in records or [] if r.get("fingerprint") == fp),
                  key=lambda r: str(r.get("saved_at") or ""), reverse=True)
    return sorted(hits, key=lambda r: (r.get("printer") or "") != (printer or ""))  # stable: newest stays first


def in_library(path, lib):
    """True when path is a file inside the library folder."""
    if not path or not lib:
        return False
    try:
        a = os.path.normcase(os.path.abspath(path))
        b = os.path.normcase(os.path.abspath(lib)).rstrip("\\/")
        return os.path.dirname(a) == b
    except (TypeError, ValueError):
        return False


def record_view(r):
    """What the panel shows for one saved copy."""
    return {"file": r.get("file"), "name": r.get("name"), "printer": r.get("printer") or "", "saved_at": r.get("saved_at"),
            "model": model_label(r.get("provider"), r.get("model")) if r.get("model") else None,
            "provider": r.get("provider_label") or r.get("provider"),
            "changed": len(r.get("changed") or []), "summary": r.get("summary") or "",
            "reusable": bool(r.get("suggestion"))}


def reuse_suggestion(rec):
    """The saved answer, in the shape plan_rows and the panel expect, or None."""
    s = (rec or {}).get("suggestion")
    if not isinstance(s, dict) or not isinstance(s.get("settings"), list):
        return None
    st = s.get("structural") if isinstance(s.get("structural"), dict) else {"is": False, "why": None}
    return {"analysis": parse_analysis(s.get("analysis")), "summary": str(s.get("summary") or ""), "settings": [x for x in s["settings"] if isinstance(x, dict)],
            "structural": {"is": bool(st.get("is")), "why": st.get("why")},
            "watch": [str(w) for w in (s.get("watch") or [])][:5], "orientation": s.get("orientation")}


# ---- Settings embedded in a 3MF copy (the companion's Apply; no orca calls) ------------------
# A slicer without a plugin system cannot take preset edits from outside, so the companion writes
# the ticked rows into a copy of the project instead: Metadata/project_settings.config gets the
# new values, and each key is listed in different_settings_to_system ([process, one entry per
# filament, printer], ";"-joined keys) so the slicer opens the copy with those values shown as
# edits to the presets, visible and revertible one by one. Every other member of the archive
# (geometry, painting, thumbnails, plate data) is copied through unchanged.
def embed_settings(ps, rows):
    """ps with the 'apply' rows written in -> (new ps, applied [{key, from, to}]). ps is not changed.

    A key the project stores as a list (per filament, or per nozzle variant in newer slicers) keeps
    its length, every entry set to the new value; a row marked allSlots covers every filament the
    project defines. plan_rows() has already checked each value, so nothing is re-judged here."""
    out = json.loads(json.dumps(ps or {}))
    n_fil = max(len(as_list(out.get("filament_settings_id"))), len([t for t in as_list(out.get("filament_type")) if t.strip()]), 1)
    diff = [str(x) for x in as_list(out.get("different_settings_to_system"))]
    if len(diff) < 2:  # none yet: [process, filament 1..n, printer]; otherwise keep the slicer's own layout
        diff = [""] * (n_fil + 2)

    def mark(i, k):
        keys = {x for x in diff[i].split(";") if x}
        keys.add(k)
        diff[i] = ";".join(sorted(keys))
    applied = []
    for r in rows or []:
        if r.get("status", "apply") != "apply" or not r.get("key") or r.get("set") is None:
            continue
        k, v = r["key"], str(r["set"])
        cur = out.get(k)
        before = ";".join(str(x) for x in cur) if isinstance(cur, list) else (None if cur is None else str(cur))
        is_fil = bool(r.get("filament"))
        if isinstance(cur, list) or is_fil:
            n = len(cur) if isinstance(cur, list) and cur else n_fil
            if is_fil and r.get("allSlots"):
                n = max(n, n_fil)
            out[k] = [v] * n
        else:
            out[k] = v
        if is_fil:
            for i in range(1, len(diff) - 1):
                mark(i, k)
        else:
            mark(0, k)
        applied.append({"key": k, "from": before, "to": v})
    if applied:
        out["different_settings_to_system"] = diff
    return out, applied


def write_settings_3mf(src_path, out_path, ps):
    """Write a copy of the project at src_path to out_path with ps as its project settings.
    Only Metadata/project_settings.config changes; out_path is written whole and then moved into
    place, so a reader never sees half a file. src_path itself is never written."""
    if os.path.normcase(os.path.abspath(src_path)) == os.path.normcase(os.path.abspath(out_path)):
        raise ValueError("the optimized copy cannot replace the file it is made from")
    tmp = out_path + ".tmp"
    wrote = False
    try:
        with zipfile.ZipFile(src_path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                if info.filename.lstrip("/") == _PS:
                    dst.writestr(info, json.dumps(ps, indent=4, ensure_ascii=False).encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
                    wrote = True
                else:
                    dst.writestr(info, src.read(info), compress_type=info.compress_type)
            if not wrote:
                dst.writestr(_PS, json.dumps(ps, indent=4, ensure_ascii=False).encode("utf-8"))
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return out_path


# =============================================================================
# The panel
# =============================================================================
PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><style>
:root{color-scheme:light dark;
  --fg:var(--orca-fg,#1f2328);--muted:var(--orca-muted,#6b7280);--line:var(--orca-border,rgba(127,127,127,.28));
  --bg:var(--orca-bg,#fbfbfa);--soft:rgba(127,127,127,.09);--accent:#0f8b7d;--accent-fg:#fff;
  --go:#1a7f37;--warn:#b26a00;--stop:#c0362c;--r:6px;--s1:4px;--s2:8px;--s3:12px;--s4:16px}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;overflow-y:auto;padding:var(--s3);font:13px/1.45 var(--orca-font,system-ui,-apple-system,"Segoe UI",sans-serif);color:var(--fg);background:var(--bg)}
h1{font-size:15px;font-weight:600;margin:0}
.top{display:flex;align-items:center;gap:var(--s2);margin-bottom:var(--s1)}
.top .sp{flex:1}
.proj{color:var(--muted);font-size:12px;margin-bottom:var(--s3);overflow-wrap:anywhere}
button{font:inherit;color:var(--fg);background:transparent;border:1px solid var(--line);border-radius:var(--r);padding:6px 12px;cursor:pointer}
button.primary{background:var(--accent);border-color:var(--accent);color:var(--accent-fg);font-weight:600}
button.link{border:0!important;padding:2px 4px;color:var(--muted)!important;background:transparent!important;font-weight:400}
button:not(.primary):not(.link){background:transparent!important;color:var(--fg)!important;border:1px solid var(--line)!important}
button:disabled{opacity:.45;cursor:default}
.row{display:flex;gap:var(--s2);flex-wrap:wrap;align-items:center}
.status{margin:var(--s2) 0;color:var(--muted);font-size:12px;min-height:18px}
.status.err{color:var(--stop)}
.card{border:1px solid var(--line);border-radius:var(--r);padding:var(--s3);margin-top:var(--s3)}
.summary{font-size:13px;font-weight:600;margin:0 0 var(--s1)}
.facts{color:var(--muted);font-size:12px}
.badge{display:inline-block;font-size:11px;padding:1px 7px;border-radius:10px;border:1px solid var(--line);color:var(--muted)}
.badge.on{border-color:var(--warn);color:var(--warn)}
table{width:100%;border-collapse:collapse;margin-top:var(--s2)}
td{padding:6px 4px;border-top:1px solid var(--line);vertical-align:top}
td.ck{width:22px}
.lab{font-weight:600}
.key{font:11px ui-monospace,Consolas,monospace;color:var(--muted);overflow-wrap:anywhere}
.val{white-space:nowrap;text-align:right;font-variant-numeric:tabular-nums}
.from{color:var(--muted);text-decoration:line-through;margin-right:4px}
.why{color:var(--muted);font-size:12px}
tr.dim td{opacity:.6}
h2{font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);margin:var(--s4) 0 var(--s1)}
ul{margin:0;padding-left:18px}
li{margin:2px 0}
.foot{margin-top:var(--s3);color:var(--muted);font-size:11px}
.note{margin-top:var(--s2);font-size:12px;padding:var(--s2);border-left:3px solid var(--accent);background:var(--soft);border-radius:4px}
.note.err{border-left-color:var(--stop)}
label.f{display:block;font-size:12px;color:var(--muted);margin:var(--s3) 0 var(--s1)}
input,select,textarea{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:var(--r);padding:6px 8px;width:100%}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:0 var(--s2)}
.hint{font-size:11px;color:var(--muted);margin-top:var(--s1)}
[hidden]{display:none!important}
button.flight{display:flex;align-items:center;justify-content:center;gap:10px;width:100%;padding:12px 16px;font-size:16px;font-weight:700;letter-spacing:.02em;border-radius:8px}
button.flight svg{width:20px;height:20px;fill:currentColor}
.bar{height:3px;border-radius:2px;background:var(--soft);overflow:hidden;margin-top:var(--s2)}
.bar i{display:block;height:100%;width:35%;background:var(--accent);border-radius:2px;animation:slide 1.2s ease-in-out infinite}
@keyframes slide{0%{margin-left:-35%}100%{margin-left:100%}}
.steps{list-style:none;padding:0;margin:var(--s2) 0 0;font-size:12px;color:var(--muted)}
.steps li{margin:2px 0}.steps li.now{color:var(--fg);font-weight:600}.steps li.done:before{content:"\2713  "}.steps li.now:before{content:"\203A  "}.steps li.todo:before{content:"\00B7  "}
.repeat{border:1px solid var(--accent);border-radius:var(--r);padding:var(--s3);margin-top:var(--s3);background:var(--soft)}
.lib{margin-top:var(--s3)}
.lib summary{cursor:pointer;font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.libitem{display:flex;gap:var(--s2);align-items:flex-start;padding:6px 0;border-top:1px solid var(--line)}
.libitem .sp{flex:1;min-width:0}
.libitem .nm{font-weight:600;overflow-wrap:anywhere}
.libitem .meta{font-size:11px;color:var(--muted);overflow-wrap:anywhere}
</style></head><body>
<div class="top"><h1>Aviator</h1><span class="sp"></span><button class="link" id="gear" title="Settings">Settings</button></div>
<div class="proj" id="proj">Open a project, then press Flight.</div>

<section id="main">
  <button class="primary flight" id="go" title="Measure the plate, ask the AI, check the answer against your rules, then show the changes"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5z"/></svg>Flight</button>
  <div class="row" style="margin-top:6px"><button id="again" hidden title="Ignore saved answers and ask the AI again (costs a call)">Fly again with a fresh answer</button></div>
  <div class="status" id="status"></div>
  <div id="progress" hidden><div class="bar"><i></i></div><ul class="steps" id="steps"></ul></div>
  <div id="repeat"></div>
  <div id="result"></div>
  <details class="lib" id="libbox"><summary id="libsum">Library</summary><div id="lib"></div></details>
</section>

<section id="cfg" hidden>
  <label class="f" for="provider">AI provider</label><select id="provider"></select>
  <div class="hint">Your own key is used. Only the plate summary and picture go to this provider, never the model file.</div>
  <label class="f" for="key" id="keylabel">API key</label>
  <input id="key" type="password" autocomplete="off">
  <div class="hint" id="keyhint"></div>
  <div class="row" style="margin-top:8px"><button id="test">Test key</button><button class="link" id="clearkey">Remove saved key</button></div>
  <label class="f" for="model">Model</label><select id="model"></select>
  <input id="custom" autocomplete="off" spellcheck="false" placeholder="Model name, exactly as the provider lists it" style="margin-top:6px" hidden>
  <label class="f" for="target">Target printer</label><select id="target"></select>
  <div class="hint">A project set up for another printer is converted to this one first (a copy, keeping its colors), so the answer is for the machine you print on.</div>
  <div class="row" style="margin-top:6px"><button id="reftpl">Refresh printer template</button></div>
  <h2>Optimized library</h2>
  <label class="f" for="libdir">Library folder</label>
  <input id="libdir" autocomplete="off" spellcheck="false">
  <div class="hint" id="libhint">After you apply settings, a copy of the project with them embedded is saved here, with a note of what changed and why. Your own file is never changed. Leave blank for the default.</div>
  <label class="f" for="autosave">Save to the library after Apply</label>
  <select id="autosave"><option value="1">Yes</option><option value="0">No</option></select>
  <h2>Startup</h2>
  <label class="f" for="openstart">Open Aviator when Orca starts</label>
  <select id="openstart"><option value="1">Yes</option><option value="0">No</option></select>
  <div class="hint">The panel docks beside the 3D view by itself, so you never need the Plugins dialog. Close it to put it away until the next start; the run arrow in the Plugins dialog brings it back.</div>
  <h2>House rules</h2>
  <div class="hint">Your own preferences, enforced in code after the answer. Leave a field blank to turn it off. Safety checks (allowed settings, ranges, painted and flexi supports) always apply.</div>
  <div class="row" style="margin-top:6px"><select id="preset"></select><button id="usepreset">Fill in</button></div>
  <div class="hint">Fills the fields below with a preset. Nothing changes until you press Save.</div>
  <div class="grid">
    <div><label class="f" for="infill">Infill %</label><input id="infill" inputmode="decimal"></div>
    <div><label class="f" for="pattern">Infill pattern</label><select id="pattern"></select></div>
    <div><label class="f" for="minLayer">Min layer height (mm)</label><input id="minLayer" inputmode="decimal"></div>
    <div><label class="f" for="primeVolume">Prime volume (mm3)</label><input id="primeVolume" inputmode="decimal"></div>
    <div><label class="f" for="ribLength">Tower rib length (mm)</label><input id="ribLength" inputmode="decimal"></div>
    <div><label class="f" for="towerBrim">Tower brim (mm)</label><input id="towerBrim" inputmode="decimal"></div>
    <div><label class="f" for="brimGap">Part brim gap (mm)</label><input id="brimGap" inputmode="decimal"></div>
    <div><label class="f" for="primeTower">Prime tower</label><select id="primeTower"><option value="">Not set</option><option value="1">Always on</option><option value="0">Always off</option></select></div>
    <div><label class="f" for="idleTemp">Idle head temp (C)</label><input id="idleTemp" inputmode="numeric"></div>
    <div><label class="f" for="supports">Supports</label><select id="supports"><option value="">AI suggests changes</option><option value="ai">Follow the AI</option></select></div>
  </div>
  <div class="hint">With a brim gap set, every brim is outer only with that gap. Blank keeps the project's brim. Idle temp is what a parked tool head holds while another prints, for every filament. Follow the AI: the AI turns supports on or off, and flexi models get none.</div>
  <details id="forcebox" style="margin-top:8px"><summary>Settings fixed for every file</summary><div id="force"></div></details>
  <label class="f" for="flexi">Flexi designers (one per line)</label>
  <textarea id="flexi" rows="3"></textarea>
  <div class="hint">Models by these designers keep their support settings. A model named Flexi or Articulated always does.</div>
  <div class="row" style="margin-top:12px"><button class="primary" id="save">Save</button><button id="back">Back</button></div>
  <div class="status" id="cfgstatus"></div>
</section>

<script>
(function(){
const $=id=>document.getElementById(id);
let S=null, ticked={}, t0=0, timer=null;
const esc=x=>String(x==null?'':x).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const send=(cmd,extra)=>orca.postMessage(Object.assign({cmd:cmd},extra||{}));

function factsLine(f){
  if(!f||!f.ok) return f&&f.reason?('Geometry not measured: '+f.reason):'';
  const o=f.overhang, b=[f.size_mm.join(' x ')+' mm', o.steep_pct+'% steep overhang'];
  if(o.flat_unsupported_pct) b.push(o.flat_unsupported_pct+'% floating underside');
  if(f.paint&&f.paint.painted_tris) b.push('color-painted');
  if(f.support_paint&&f.support_paint.painted_tris) b.push('painted supports');
  return b.join(' · ');
}
function renderResult(){
  const r=S.result, box=$('result');
  if(!r){box.innerHTML=convNote();return;}
  const applyRows=r.rows.filter(x=>x.status==='apply');
  let h=convNote()+'<div class="card"><p class="summary">'+esc(r.summary)+'</p><div class="facts">'+esc(factsLine(r.facts))+'</div>';
  const an=r.analysis;
  if(an){
    h+='<h2>Analysis</h2>';
    if(an.object||an.use) h+='<div>'+esc([an.object,an.use].filter(Boolean).join(' - '))+'</div>';
    if(an.priorities&&an.priorities.length) h+='<div class="why">Priorities: '+an.priorities.map(esc).join(' · ')+'</div>';
    if(an.risks&&an.risks.length) h+='<div class="why">Risks: '+an.risks.map(esc).join(' · ')+'</div>';
  }
  if(r.structural&&r.structural.is) h+='<div style="margin-top:6px"><span class="badge on">Structural</span> <span class="why">'+esc(r.structural.why||'')+'</span></div>';
  h+='<table>';
  for(const x of r.rows){
    const can=x.status==='apply';
    if(can && !(x.key in ticked)) ticked[x.key]=true;
    const val=(x.from?'<span class="from">'+esc(x.from)+'</span>':'')+esc(x.value);
    const sub=can?esc(x.why):(esc(x.why)+(x.why?' · ':'')+esc(x.reason||''));
    h+='<tr class="'+(can?'':'dim')+'"><td class="ck">'+(can?'<input type="checkbox" data-k="'+esc(x.key)+'"'+(ticked[x.key]?' checked':'')+'>':'')+'</td>'+
       '<td><div class="lab">'+esc(x.label)+'</div><div class="key">'+esc(x.key)+'</div><div class="why">'+sub+'</div></td><td class="val">'+val+'</td></tr>';
  }
  h+='</table>';
  const n=applyRows.filter(x=>ticked[x.key]).length;
  h+='<div class="row" style="margin-top:10px">'+(applyRows.length?'<button class="primary" id="apply"'+(n&&!S.busy?'':' disabled')+'>Apply '+n+' to presets</button>':'')+'<button id="dismiss"'+(S.busy?' disabled':'')+'>'+(S.applied?'Close':'Cancel')+'</button></div>';
  if(!S.applied&&applyRows.length) h+='<div class="hint">Apply makes unsaved edits to your active presets. Nothing is saved until you save the preset in Orca, and you can discard them there.</div>';
  if(S.applied){
    const a=S.applied;
    h+='<div class="note'+(a.failed.length?' err':'')+'">'+(a.applied.length?'Applied '+a.applied.length+': '+a.applied.map(x=>esc(x.key)+' = '+esc(x.to)).join(', ')+'. They are unsaved preset edits - save the preset in Orca to keep them.':'')+
       (a.failed.length?'<br>Not applied: '+a.failed.map(x=>esc(x.key)+' ('+esc(x.reason)+')').join('; '):'')+'</div>';
  }
  if(S.saved) h+='<div class="note'+(S.saved.error?' err':'')+'">'+(S.saved.error?esc(S.saved.error):'Saved to your library as '+esc(S.saved.file)+', with these settings in it and a note of what changed. Your own file was not changed.')+'</div>';
  if(r.watch&&r.watch.length) h+='<h2>Watch</h2><ul>'+r.watch.map(w=>'<li>'+esc(w)+'</li>').join('')+'</ul>';
  if(r.orientation) h+='<h2>Orientation</h2><div>'+esc(r.orientation)+'</div>';
  h+='<div class="foot">'+esc(r.model||'')+(r.library?' · reused from your library ('+esc(when(r.library.saved_at))+'), free':(r.cost!=null?' · about $'+Number(r.cost).toFixed(4):'')+(r.cached?' · from cache, free':''))+'</div></div>';
  box.innerHTML=h;
  box.querySelectorAll('input[type=checkbox]').forEach(c=>c.onchange=()=>{ticked[c.dataset.k]=c.checked;renderResult();});
  const ap=$('apply'); if(ap) ap.onclick=()=>send('apply',{keys:applyRows.filter(x=>ticked[x.key]).map(x=>x.key)});
  const dm=$('dismiss'); if(dm) dm.onclick=()=>send('dismiss');
}
function when(iso){ if(!iso) return ''; const d=new Date(iso); return isNaN(d)?String(iso):d.toLocaleDateString(undefined,{year:'numeric',month:'short',day:'numeric'})+' '+d.toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit'}); }
const STAGES=[['read','Read the plate'],['measure','Measure the model'],['library','Check your library'],['ask','Ask the AI'],['rules','Check the answer against your rules']];
function renderProgress(){
  const on=S.busy&&STAGES.some(x=>x[0]===S.stage); $('progress').hidden=!S.busy;
  if(!on){ $('steps').innerHTML=''; return; }
  const i=STAGES.findIndex(x=>x[0]===S.stage);
  $('steps').innerHTML=STAGES.map((x,k)=>'<li class="'+(k<i?'done':k===i?'now':'todo')+'">'+esc(x[1])+'</li>').join('');
}
function renderRepeat(){
  const r=S.repeat, box=$('repeat');
  if(!r||S.busy||S.result){ box.innerHTML=''; return; }
  let h='<div class="repeat">';
  if(r.is_copy) h+='<div class="lab">This is an optimized copy from your library.</div><div class="why">Saved '+esc(when(r.saved_at))+(r.printer?' for '+esc(r.printer):'')+'. Its settings are already in it'+(r.changed?' ('+r.changed+' changed)':'')+'.</div>';
  else h+='<div class="lab">Already optimized</div><div class="why">You flew this model on '+esc(when(r.saved_at))+(r.printer?' for '+esc(r.printer):'')+' with '+esc(r.model||'the AI')+(r.changed?', '+r.changed+' settings changed':'')+'.'+(r.same_printer?'':' That was for another printer than the one selected now.')+'</div>';
  h+='<div class="row" style="margin-top:8px">'+(r.reusable?'<button class="primary" id="reuse">Reuse its settings</button>':'')+(r.is_copy?'':'<button id="openrep">Open saved copy</button>')+'</div>';
  if(r.reusable) h+='<div class="hint">Reuse shows the saved settings checked against your rules today, with no new AI call. Flight does the same; Fly again asks the AI afresh.</div>';
  box.innerHTML=h+'</div>';
  const ru=$('reuse'); if(ru) ru.onclick=()=>send('analyze',{reuse:r.file});
  const op=$('openrep'); if(op) op.onclick=()=>send('open_lib',{file:r.file});
}
function renderLib(){
  const L=S.library||{items:[]}, items=L.items||[];
  $('libsum').textContent='Library ('+items.length+')';
  let h='<div class="hint">'+esc(L.dir||'')+'</div>';
  if(L.error) h+='<div class="note err">'+esc(L.error)+'</div>';
  if(!items.length&&!L.error) h+='<div class="hint">Nothing saved yet. Optimized copies appear here after you apply settings.</div>';
  for(const it of items){
    h+='<div class="libitem"><div class="sp"><div class="nm">'+esc(it.name)+'</div><div class="meta">'+esc(when(it.saved_at))+(it.printer?' · '+esc(it.printer):'')+(it.changed?' · '+it.changed+' changed':'')+'</div><div class="meta">'+esc(it.file)+'</div></div><button data-open="'+esc(it.file)+'"'+(S.busy?' disabled':'')+'>Open</button></div>';
  }
  $('lib').innerHTML=h;
  $('lib').querySelectorAll('button[data-open]').forEach(b=>b.onclick=()=>send('open_lib',{file:b.dataset.open}));
}
function convNote(){
  const c=S&&S.convert; if(!c||c.already) return '';
  let t='Converted a copy from '+esc(c.printer.from)+' to '+esc(c.printer.to)+(c.colors&&c.colors.length?', keeping the project\'s '+c.colors.length+' slot colors':'')+'.';
  if(c.mismatched&&c.mismatched.length) t+=' Filament type changed: '+c.mismatched.map(x=>'slot '+x.slot+' '+esc(x.was)+' to '+esc(x.now)).join(', ')+'.';
  if(c.over) t+=' <b>It uses '+c.over+' colors and the printer has '+c.heads+' heads.</b> All '+c.over+' came across - in Orca, merge colors that can share a head, reassign parts, or keep them all and print with filament swaps.';
  return '<div class="note">'+t+' It opens as Converted to '+esc(c.printer.to)+'; use Save As to keep it with your models (the next conversion reuses that file).</div>';
}
function tick(){ if(S&&S.busy){ $('status').textContent=(S.status||'Working')+' '+Math.round((Date.now()-t0)/1000)+' s'; } }
function render(){
  const p=S.project;
  $('proj').textContent=p&&p.name?(p.name+(p.of>1?' · plate '+p.plate+' of '+p.of:'')):'Open a project, then press Flight.';
  $('go').disabled=S.busy; $('again').hidden=!S.result; $('again').disabled=S.busy;
  const st=$('status'); st.className='status'+(S.error?' err':'');
  if(S.busy){ if(!timer){t0=Date.now();timer=setInterval(tick,500);} tick(); }
  else { if(timer){clearInterval(timer);timer=null;} st.textContent=S.error||S.status||''; }
  if(!S.settings.key_set && !S.result && !S.busy && !S.error) st.textContent='Add your '+provLabel(S.settings.provider)+' API key in Settings to start.';
  renderProgress(); renderRepeat(); renderResult(); renderLib(); fillCfg();
}
let cfgFilled=false, prov=null;
const OTHER='__other__';
function provOf(id){ return (S.settings.providers||[]).find(p=>p.id===id)||null; }
function provLabel(id){ const p=provOf(id); return p?p.label:'AI'; }
function fillProvider(){
  const p=provOf(prov); if(!p) return;
  $('keylabel').textContent=p.label+' API key';
  $('key').placeholder=p.placeholder;
  $('keyhint').textContent=p.key_set?('Using '+(p.key_source==='env'?p.env+' from the environment':'the saved key')+' ending in '+p.key_tail+'. Kept on this computer only, in the plugin settings file Orca keeps (not encrypted), and never shown again.'):('No key yet. It stays on this computer (in the plugin settings file Orca keeps, not encrypted) and is only sent to '+p.host+'.');
  $('clearkey').hidden=p.key_source!=='saved';
}
function fillModels(){
  const p=provOf(prov); if(!p) return;
  $('model').innerHTML=p.models.map(m=>'<option value="'+esc(m.id)+'">'+esc(m.label)+'</option>').join('')+'<option value="'+OTHER+'">Other model name...</option>';
  $('model').value=p.custom?OTHER:p.model; $('custom').value=p.custom?p.model:''; $('custom').hidden=!p.custom;
}
function chosenModel(){ return $('model').value===OTHER?$('custom').value.trim():$('model').value; }
function fillCfg(){
  const c=S.settings;
  if(!prov) prov=c.provider;
  fillProvider();
  if(cfgFilled) return; cfgFilled=true;
  prov=c.provider;
  $('provider').innerHTML=c.providers.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.label)+'</option>').join(''); $('provider').value=prov;
  fillProvider(); fillModels();
  $('pattern').innerHTML='<option value="">Not set</option>'+c.patterns.map(p=>'<option>'+esc(p)+'</option>').join('');
  $('preset').innerHTML=c.presets.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.label)+'</option>').join('');
  $('force').innerHTML=forceHtml(c.forceMeta);
  fillHouse(c.house, c.flexi);
  $('target').innerHTML='<option value="">Keep the project\'s printer</option>'+c.printers.map(n=>'<option value="'+esc(n)+'">'+esc(n)+'</option>').join(''); $('target').value=c.target||'';
  $('libdir').value=c.libraryDir||''; $('libdir').placeholder=c.libraryDefault||''; $('autosave').value=c.autoSave===false?'0':'1'; $('openstart').value=c.openAtStart===false?'0':'1';
}
const HK=['infill','pattern','minLayer','primeVolume','ribLength','towerBrim','brimGap','primeTower','idleTemp','supports'];
function forceHtml(meta){
  let h='', g=null;
  for(const r of meta){
    if(r.group!==g){ if(g!==null) h+='</div>'; g=r.group; h+='<div class="hint" style="margin-top:6px"><b>'+esc(g)+'</b></div><div class="grid">'; }
    const id='f_'+r.key, lab=esc(r.label)+(r.unit?' ('+esc(r.unit)+')':'');
    let ctl;
    if(r.kind==='bool') ctl='<select id="'+id+'"><option value="">Not set</option><option value="1">On</option><option value="0">Off</option></select>';
    else if(r.kind==='enum') ctl='<select id="'+id+'"><option value="">Not set</option>'+r.vals.map(v=>'<option>'+esc(v)+'</option>').join('')+'</select>';
    else ctl='<input id="'+id+'" inputmode="decimal" placeholder="'+esc(r.lo)+'-'+esc(r.hi)+'">';
    h+='<div><label class="f" for="'+id+'">'+lab+'</label>'+ctl+'</div>';
  }
  return h+(g!==null?'</div>':'');
}
function fillHouse(house, flexi){
  for(const k of HK) $(k).value=house[k]==null?'':house[k];
  const F=house.force||{};
  for(const r of S.settings.forceMeta) $('f_'+r.key).value=F[r.key]==null?'':F[r.key];
  $('forcebox').open=Object.keys(F).length>0;
  $('flexi').value=(flexi||[]).join('\n');
}
function readHouse(){
  const house={}; for(const k of HK) house[k]=$(k).value.trim();
  house.force={}; for(const r of S.settings.forceMeta){ const v=$('f_'+r.key).value.trim(); if(v) house.force[r.key]=v; }
  return house;
}
$('provider').onchange=()=>{ prov=$('provider').value; $('key').value=''; fillProvider(); fillModels(); $('cfgstatus').textContent=''; };
$('model').onchange=()=>{ const o=$('model').value===OTHER; $('custom').hidden=!o; if(o) $('custom').focus(); };
let probeT=null;
orca.onMessage(m=>{
  if(!m) return;
  if(m.type==='state'){ S=m; if(m.fresh) ticked={}; render(); }
  else if(m.type==='open_copy'){ send('open_copy'); }
  else if(m.type==='reanalyze'){ send('analyze',{force:!!m.force,switched:true,capture:!!m.capture,original:m.original||null,name:m.name||null}); }
  else if(m.type==='flight'){ if(!S||!S.busy) send('analyze',{force:false}); }
  else if(m.type==='probe'){ clearTimeout(probeT); probeT=setTimeout(()=>send('probe'),1200); }
  else if(m.type==='save_library'){ send('save_library'); }
  else if(m.type==='cfg'){ $('cfgstatus').className='status'+(m.error?' err':''); $('cfgstatus').textContent=m.error||m.message||''; if(m.reset) cfgFilled=false; }
});
$('go').onclick=()=>send('analyze',{force:false});
$('again').onclick=()=>send('analyze',{force:true});
function showCfg(on){ $('main').hidden=on; $('cfg').hidden=!on; $('gear').textContent=on?'Done':'Settings'; $('cfgstatus').textContent=''; window.scrollTo(0,0); }
$('gear').onclick=()=>showCfg($('cfg').hidden);
$('back').onclick=()=>showCfg(false);
$('save').onclick=()=>{
  const house=readHouse();
  send('save_settings',{provider:prov,key:$('key').value.trim(),model:chosenModel(),target:$('target').value,libraryDir:$('libdir').value.trim(),autoSave:$('autosave').value!=='0',openAtStart:$('openstart').value!=='0',house:house,flexi:$('flexi').value.split('\n').map(s=>s.trim()).filter(Boolean)});
  $('key').value='';
};
$('test').onclick=()=>{ send('test',{provider:prov,key:$('key').value.trim(),model:chosenModel()}); $('cfgstatus').className='status'; $('cfgstatus').textContent='Testing...'; };
$('clearkey').onclick=()=>send('clear_key',{provider:prov});
$('reftpl').onclick=()=>send('refresh_template');
$('usepreset').onclick=()=>{ const p=S.settings.presets.find(x=>x.id===$('preset').value); if(p){ fillHouse(p.house,p.flexi); $('cfgstatus').className='status'; $('cfgstatus').textContent='Preset filled in. Press Save to keep it.'; } };
send('hello');
})();
</script></body></html>"""


# =============================================================================
# Applying rows to Orca's presets (worker thread only)
# =============================================================================
def _commit_rows(begin, rows, applied, failed):
    """One transaction for the batch; if Orca refuses it, retry row by row so one bad value
    does not block the rest (a failed commit leaves nothing applied, per Orca's contract)."""
    try:
        tx = begin()
        for r in rows:
            tx.set(r["key"], r["set"])
        tx.commit()
        applied.extend({"key": r["key"], "to": r["set"]} for r in rows)
        return
    except (ValueError, RuntimeError) as e:
        if len(rows) == 1:
            failed.append({"key": rows[0]["key"], "reason": str(e)})
            return
    for r in rows:
        try:
            tx = begin()
            tx.set(r["key"], r["set"])
            tx.commit()
            applied.append({"key": r["key"], "to": r["set"]})
        except (ValueError, RuntimeError) as e:
            failed.append({"key": r["key"], "reason": str(e)})


def apply_to_presets(rows, ps):
    applied, failed = [], []
    proc = [r for r in rows if not r.get("filament")]
    fil = [r for r in rows if r.get("filament")]
    if proc:
        _commit_rows(lambda: orca.host.preset.process.begin_update(), proc, applied, failed)
    if fil:
        # Filament presets are shared by every slot assigned to them: edit each distinct preset once.
        names = as_list(ps.get("filament_settings_id"))
        done, slots = set(), []
        for i, n in enumerate(names or ["?"]):
            if n not in done:
                done.add(n)
                slots.append(i + 1)
        for slot in slots:
            before = len(failed)
            _commit_rows(lambda s=slot: orca.host.preset.filament.begin_update(s), fil, applied, failed)
            if len(failed) > before:
                break
        # one row per key in the report, however many presets it went into
        seen, uniq = set(), []
        for a in applied:
            if a["key"] not in seen:
                seen.add(a["key"])
                uniq.append(a)
        applied[:] = uniq
    return {"applied": applied, "failed": failed}


# =============================================================================
# Orca capability
# =============================================================================
PERM_RETRY_S = 2.0     # off the UI thread Orca refuses the first blocked call and asks;
PERM_RETRY_MAX = 30    # retry this often (about a minute) so the user's Yes takes effect

_AVIATOR = None        # the panel capability, so the Flight script action can reach it
_LEGACY_CFG = None     # settings saved under the old name, read at load (see migrate_config)

if orca is not None:

    class Aviator(orca.script.ScriptPluginCapabilityBase):
        panel = None
        _q = None
        _cancelled = False
        _auto_fly = False

        def get_name(self):
            return CAPABILITY_NAME   # an identity: Orca keys the saved settings by it

        def on_load(self):
            global _AVIATOR
            _AVIATOR = self
            self._migrate()
            self._open_at_start()

        def _open_at_start(self):
            """Dock the panel as Orca starts and serve it from a thread of the plugin's own, so
            nobody has to open the Plugins dialog. Orca places the pane once the main window is on
            screen. If the thread cannot start (Orca refused it), the panel is closed again and the
            run arrow in the Plugins dialog opens it as before."""
            if not open_at_start(self._cfg()) or (self.panel is not None and self.panel.is_open()):
                return False
            try:
                import threading
                create = orca.host.ui.create_dock_panel
                q = queue.Queue()
                self._setup(q)
                self._auto_fly = False
                self.panel = create(html=PAGE, title="Aviator", width=380, height=640,
                                    on_message=self._on_message, on_close=self._on_close, dock="right")
            except Exception:
                self._q, self.panel = None, None
                return False
            try:
                t = threading.Thread(target=self._serve, args=(q,), name="Aviator panel", daemon=True)
                t.start()
            except Exception:
                panel, self._q, self.panel = self.panel, None, None
                try:
                    panel.close()
                except Exception:
                    pass
                return False
            self._thread = t
            return True

        def _migrate(self):
            """First load after the rename: copy the settings saved under the old name (house rules,
            library folder, provider, keys and models) into this capability's own config, once."""
            if getattr(self, "_migrated", False):
                return
            self._migrated = True
            try:
                stored = json.loads(self.get_config() or "{}")
                version = self.get_config_version() if hasattr(self, "get_config_version") else ""
            except Exception:
                return
            c, moved = migrate_config(stored, _LEGACY_CFG, version)
            if moved:
                self.save_config(json.dumps(c))

        def on_unload(self):
            global _AVIATOR
            if _AVIATOR is self:
                _AVIATOR = None
            if self._q is not None:      # let the panel's worker finish (Orca closes the pane itself)
                self._q.put({"cmd": "close"})

        # ---- config -----------------------------------------------------------
        def _cfg(self):
            self._migrate()
            try:
                c = json.loads(self.get_config() or "{}")
            except ValueError:
                c = {}
            return c if isinstance(c, dict) else {}

        def _provider(self, c=None):
            c = c if c is not None else self._cfg()
            return provider_of(c.get("provider"))

        def _key(self, c=None, provider=None):
            c = c if c is not None else self._cfg()
            return key_for(c, provider or self._provider(c), os.environ)

        def _model(self, c=None, provider=None):
            c = c if c is not None else self._cfg()
            return model_for(c, provider or self._provider(c))

        def _settings_view(self):
            c = self._cfg()
            prov = self._provider(c)
            k, src = self._key(c, prov)
            names = list(getattr(self, "_printer_names", []) or [])
            return {"key_set": bool(k), "key_tail": k[-4:] if k else None, "key_source": src,
                    "provider": prov, "providers": provider_views(c, os.environ),
                    "target": resolve_target(c.get("targetPrinter"), names, legacy_target(c)), "printers": names,
                    "model": self._model(c, prov),
                    "models": [{"id": i, "label": m["label"]} for i, m in PROVIDERS[prov]["models"].items()],
                    "libraryDir": str(c.get("libraryDir") or ""), "libraryDefault": library_dir({}),
                    "autoSave": c.get("autoSave") is not False, "openAtStart": open_at_start(c),
                    **house_view(c)}

        # ---- state pushed to the page ------------------------------------------
        def _post(self, **extra):
            p = self.panel
            if p is not None and p.is_open():
                p.post(extra)

        def _push(self, fresh=False):
            st = self._state
            self._post(type="state", fresh=fresh, busy=st["busy"], status=st["status"], error=st["error"],
                       project=st["project"], result=st["result"], applied=st["applied"], convert=st.get("convert"),
                       stage=st.get("stage"), repeat=st.get("repeat"), saved=st.get("saved"), library=st.get("library"),
                       settings=self._settings_view())

        # ---- the worker ---------------------------------------------------------
        def execute(self):
            return self.run_panel(auto_fly=False)

        def fly(self):
            """The Flight script action: start a flight in the open panel, or open it and fly."""
            if self.panel is not None and self.panel.is_open():
                self.panel.show()
                if self._state.get("busy"):
                    return orca.ExecutionResult.success("A flight is already under way in the panel.")
                self._post(type="flight")
                return orca.ExecutionResult.success("Flight started in the panel.")
            return self.run_panel(auto_fly=True)

        def run_panel(self, auto_fly=False):
            if self.panel is not None and self.panel.is_open():
                self.panel.show()
                return orca.ExecutionResult.success("Aviator is already open.")
            global _AVIATOR
            _AVIATOR = self
            self._auto_fly = bool(auto_fly)
            q = queue.Queue()
            self._setup(q)
            try:
                self.panel = orca.host.ui.create_dock_panel(html=PAGE, title="Aviator", width=380, height=640,
                                                            on_message=self._on_message, on_close=self._on_close, dock="right")
            except Exception as e:
                if self._q is q:
                    self._q = None
                self.panel = None
                return orca.ExecutionResult.failure(orca.PluginResult.RecoverableError, f"Aviator failed: {e}")
            return self._serve(q)

        def _serve(self, q):
            """The panel's worker loop: the Script worker's when opened from the Plugins dialog, the
            plugin's own thread when opened as Orca starts. Returns when the panel closes."""
            try:
                while True:
                    msg = q.get()
                    if self._cancelled or msg.get("cmd") == "close":
                        return orca.ExecutionResult.success("Aviator closed.")
                    try:
                        self._handle(msg)
                    except Exception as e:  # keep the panel alive whatever one command does
                        self._state.update(busy=False, stage=None, error=f"{type(e).__name__}: {e}")
                        self._push()
            except Exception as e:
                return orca.ExecutionResult.failure(orca.PluginResult.RecoverableError, f"Aviator failed: {e}")
            finally:
                if self._q is q:
                    self._q = None
                    self.panel = None

        def _setup(self, q):
            """Fresh state for one panel session (also used by the offline tests)."""
            self._q = q
            self._cancelled = False
            self._state = {"busy": False, "status": "", "error": None, "project": None, "result": None, "applied": None, "ps": None,
                           "stage": None, "repeat": None, "saved": None, "library": None, "fp": None, "convert": None}
            self._records = []
            self._pending_save = None
            self._flight = None
            self._printer_names, self._active_printer, self._process_names = [], None, []
            self._pending_open = None
            self._storage = orca.host.plugin.storage()
            self._work = os.path.join(self._storage, "work")
            os.makedirs(self._work, exist_ok=True)
            self._cache_file = os.path.join(self._storage, "answers.json")

        def on_cancelled(self):
            self._cancelled = True
            if self._q is not None:
                self._q.put({"cmd": "close"})

        def _on_close(self):
            if self._q is not None:
                self._q.put({"cmd": "close"})

        # UI thread: only what must run here, then hand off to the worker.
        def _on_message(self, msg):
            msg = dict(msg) if isinstance(msg, dict) else {}
            cmd = msg.get("cmd")
            if cmd in ("hello", "analyze"):
                self._read_printers()
            if cmd == "hello":
                self._push()
                if self._q is not None:
                    self._q.put({"cmd": "library"})
                if self._auto_fly:
                    self._auto_fly = False
                    msg = {"cmd": "analyze", "force": False}
                    cmd = "analyze"
                else:
                    self._probe_ui()
                    return
            if cmd == "probe":
                self._probe_ui()
                return
            if cmd == "open_lib":
                self._open_library_file(msg.get("file"))
                return
            if cmd == "save_library":
                self._save_library_ui()
                return
            if cmd == "open_copy":
                out = self._pending_open
                if not out:
                    return
                try:
                    import subprocess
                    # --single-instance hands the file to this running Orca instead of a new window.
                    subprocess.Popen([orca_exe(), "--single-instance", out], close_fds=True)
                except Exception as e:
                    self._pending_open = None
                    self._state.update(busy=False, status="", error=f"Converted, but could not open it ({e}). Open it with File > Open: {out}")
                    self._push()
                return
            if cmd == "analyze":
                if self._state["busy"] and not msg.get("switched"):
                    return
                try:
                    plater = orca.host.plater()
                    model = orca.host.model()
                    if not model.object_count():
                        self._state.update(error="The plate is empty. Add a model first.", status="")
                        self._push()
                        return
                    path = plater.project_path()
                    name = os.path.splitext(os.path.basename(path))[0] if path else "Untitled project"
                    plate_index = model.current_plate_index()
                    cfg = self._cfg()
                    target = resolve_target(cfg.get("targetPrinter"), self._printer_names, legacy_target(cfg))
                    tpl = os.path.join(self._storage, template_name(target)) if target else None
                    if msg.get("capture"):
                        # Step 2 of a first conversion: Orca has switched to the target, so this
                        # project is now a clean template for it. The model's own colors were
                        # saved before the switch (msg["original"]) and are converted from there.
                        plater.export_3mf_copy(tpl)
                        self._q.put({"cmd": "convert", "src": msg["original"], "tpl": tpl, "name": msg.get("name") or name, "target": target})
                        return
                    if target and self._active_printer != target and not msg.get("switched"):
                        # Not set up for the target printer. Orca's own switch would reset every slot's
                        # color, so convert a copy instead and open that.
                        original = os.path.join(self._work, "original.3mf")
                        self._state.update(busy=True, error=None, status="Converting a copy to " + target, applied=None)
                        self._push()
                        plater.export_3mf_copy(original)
                        if os.path.exists(tpl) and not self._cfg().get("refreshTemplate"):
                            self._q.put({"cmd": "convert", "src": original, "tpl": tpl, "name": name, "target": target})
                        else:
                            # No template for this printer yet: let Orca switch once (it may ask about
                            # unsaved changes), capture the result as the template, then convert.
                            self._q.put({"cmd": "switch_printer", "target": target, "capture": True, "original": original, "name": name})
                        return
                    self._state.update(busy=True, error=None, status="Reading the plate", stage="read", applied=None, saved=None)
                    self._push()
                    copy = os.path.join(self._work, "plate-copy.3mf")
                    plater.export_3mf_copy(copy)  # UI thread only; renders the plate thumbnail
                except Exception as e:
                    self._state.update(busy=False, error=f"Could not read the project: {e}")
                    self._push()
                    return
                try:
                    # The machine and filaments as Orca has them selected now (UI thread).
                    live = live_config(orca.host.preset_bundle())
                except Exception:
                    live = None  # the copy carries the same full config; machine_context says which was used
                msg.update(copy=copy, name=name, plate_index=plate_index, live=live, path=path)
            if self._q is not None:
                self._q.put(msg)

        def _probe_ui(self):
            """UI thread: export a quiet copy so the worker can tell whether this model is already
            in the library. Skipped while a flight runs (that flight checks the library itself)."""
            if self._state.get("busy") or self._q is None:
                return
            try:
                model = orca.host.model()
                if not model.object_count():
                    self._state["repeat"] = None
                    self._state["project"] = None
                    self._push()
                    return
                plater = orca.host.plater()
                path = plater.project_path()
                self._state["project"] = project_view(path, self._state.get("project"))
                self._push()
                self._read_printers()
                probe = os.path.join(self._work, "probe.3mf")
                plater.export_3mf_copy(probe)
                self._q.put({"cmd": "probe", "copy": probe, "plate_index": model.current_plate_index(), "path": path})
            except Exception:
                pass  # a probe is a courtesy; Flight checks the library anyway

        def _record_by_file(self, file):
            return next((r for r in self._records if r.get("file") == file), None)

        def _open_library_file(self, file):
            """UI thread: open a saved copy in this Orca (Orca asks once before it starts itself)."""
            rec = self._record_by_file(file)
            if not rec:
                return
            path = os.path.join(rec["_dir"], rec["file"])
            try:
                import subprocess
                subprocess.Popen([orca_exe(), "--single-instance", path], close_fds=True)
                self._state.update(status="Opening " + rec["file"], error=None)
            except Exception as e:
                self._state.update(error=f"Could not open it ({e}). Open it with File > Open: {path}")
            self._push()

        def _save_library_ui(self):
            """UI thread: write the optimized copy (export_3mf_copy only runs here, and a permission
            prompt here answers at once), then the record beside it."""
            job, self._pending_save = self._pending_save, None
            if not job:
                return
            st = self._state
            try:
                os.makedirs(os.path.dirname(job["path"]), exist_ok=True)
                orca.host.plater().export_3mf_copy(job["path"])
                write_record(job["path"], job["record"])
                st["saved"] = {"file": os.path.basename(job["path"]), "dir": os.path.dirname(job["path"])}
            except PermissionError:
                st["saved"] = {"error": f"Not saved to the library: Orca did not allow writing to {os.path.dirname(job['path'])}. "
                                        "Allow it in the Plugins dialog's Permissions tab, or pick another folder in Settings."}
            except Exception as e:
                st["saved"] = {"error": f"Not saved to the library: {e}"}
            st.update(busy=False, status="", stage=None)
            self._push()
            if self._q is not None and not st["saved"].get("error"):
                self._q.put({"cmd": "library"})

        def _read_printers(self):
            try:
                b = orca.host.preset_bundle()
                self._printer_names = [n for n in b.printers.preset_names() if n]
                self._active_printer = b.printers.selected_preset_name()
                self._process_names = [n for n in b.prints.preset_names() if n]
                fp = b.current_filament_presets()
                first = next((x for x in fp if x is not None), None)
                if first is not None:
                    self._filament_keys = list(first.config_keys())
            except Exception:
                self._printer_names = getattr(self, "_printer_names", [])
                self._active_printer = getattr(self, "_active_printer", None)

        def _switch_printer(self, msg):
            st = self._state
            try:
                tx = orca.host.preset.printer.begin_update(msg["target"])  # selects it through Orca's normal flow
                try:
                    tx.commit()  # nothing staged; the selection is what we wanted
                except (ValueError, RuntimeError):
                    pass
            except RuntimeError as e:
                st.update(busy=False, status="", error=f"Printer not switched ({e}). Pick the printer in Orca, or clear Target printer in Settings.")
                self._push()
                return
            except ValueError as e:
                st.update(busy=False, status="", error=f"Orca does not offer {msg['target']} here ({e}). Check Target printer in Settings.")
                self._push()
                return
            st.update(status="Switched to " + msg["target"] + ". Saving it as the printer template")
            self._push()
            self._post(type="reanalyze", force=msg.get("force", False), capture=bool(msg.get("capture")),
                       original=msg.get("original"), name=msg.get("name"))

        def _convert(self, msg):
            st = self._state
            out_dir = os.path.join(self._storage, "converted")
            os.makedirs(out_dir, exist_ok=True)
            try:
                model_name = project_printer(msg["tpl"])[0]
                out = os.path.join(out_dir, converted_name(model_name))
                rep = convert_project(msg["src"], msg["tpl"], out, getattr(self, "_process_names", None),
                                      getattr(self, "_filament_keys", None))
            except Exception as e:
                st.update(busy=False, status="", error=f"Could not convert the project: {e}")
                self._push()
                return
            if rep.get("already"):
                st.update(busy=False, status="", error=None)
                self._push()
                return
            c = self._cfg()
            if c.get("refreshTemplate"):
                c.pop("refreshTemplate", None)
                self.save_config(json.dumps(c))
            st["convert"] = rep
            st["status"] = f"Opening the {rep['printer']['to']} copy with the project's colors"
            self._push()
            self._pending_open = out
            # Opening happens on the UI thread (Orca asks there, once, and the answer counts at once;
            # from this worker the first launch would be refused while the question is still open).
            self._post(type="open_copy")

        def on_lifecycle_event(self, event, ctx):
            # The converted copy finished loading: analyze it (it is on the target printer now).
            try:
                if event == orca.LifecycleEvent.ProjectOpened and getattr(self, "_pending_open", None):
                    self._pending_open = None
                    self._state.update(busy=False, status="")
                    self._post(type="reanalyze", force=False)
                    return
                if self.panel is None or not getattr(self, "_state", None):
                    return
                L = orca.LifecycleEvent
                if event in (L.ProjectOpened, L.ObjectAdded, L.ObjectChanged, L.PlateSelected):
                    self._post(type="probe")  # the page waits a moment so a burst of events probes once
                elif event in (L.NewProject, L.ProjectClosed):
                    self._state.update(repeat=None, result=None, applied=None, saved=None, project=None)
                    self._push()
            except Exception:
                pass

        def _handle(self, msg):
            cmd = msg.get("cmd")
            if cmd == "convert":
                self._convert(msg)
            elif cmd == "switch_printer":
                self._switch_printer(msg)
            elif cmd == "analyze":
                self._analyze(msg)
            elif cmd == "apply":
                self._apply(msg)
            elif cmd == "probe":
                self._probe(msg)
            elif cmd == "library":
                self._refresh_library()
            elif cmd == "dismiss":
                self._state.update(result=None, applied=None, saved=None, error=None, status="")
                self._push(fresh=True)
            elif cmd == "save_settings":
                self._save_settings(msg)
            elif cmd == "clear_key":
                c = self._cfg()
                clear_key(c, provider_of(msg.get("provider") or c.get("provider")))
                self.save_config(json.dumps(c))
                self._post(type="cfg", message="Saved key removed.")
                self._push()
            elif cmd == "test":
                self._test(msg)
            elif cmd == "refresh_template":
                c = self._cfg()
                c["refreshTemplate"] = True
                self.save_config(json.dumps(c))
                self._post(type="cfg", message="The next conversion lets Orca switch printers once and saves a fresh template.")

        def _load_cache(self):
            try:
                with open(self._cache_file, "r", encoding="utf-8") as f:
                    j = json.load(f)
                return j if isinstance(j, list) else []
            except (OSError, ValueError):
                return []

        def _save_cache(self, items):
            try:
                with open(self._cache_file, "w", encoding="utf-8") as f:
                    json.dump(items[-CACHE_MAX:], f)
            except OSError:
                pass

        # ---- the optimized library (worker side) ------------------------------
        def _lib(self, c=None):
            return library_dir(c if c is not None else self._cfg())

        def _fs_retry(self, fn, what):
            """Run a file operation in the library from this worker. Off the UI thread Orca refuses
            the first blocked call even when the user then says Yes, so wait and try again."""
            for i in range(PERM_RETRY_MAX):
                try:
                    return fn()
                except PermissionError:
                    if i == 0:
                        self._state["status"] = f"Orca is asking to let this plugin {what}. Answer it to go on"
                        self._push()
                    if self._cancelled:
                        raise
                    time.sleep(PERM_RETRY_S)
            return fn()

        def _refresh_library(self, push=True):
            lib = self._lib()
            try:
                self._records = self._fs_retry(lambda: list_library(lib), "read your library folder")
                err = None
            except PermissionError:
                self._records, err = [], f"Orca did not allow reading {lib}. Allow it in the Plugins dialog's Permissions tab, or pick another folder in Settings."
            except OSError as e:
                self._records, err = [], f"Could not read the library folder: {e}"
            self._state["library"] = {"dir": lib, "items": [record_view(r) for r in self._records], "error": err}
            if push:
                if not self._state.get("busy") and self._state.get("status", "").startswith("Orca is asking"):
                    self._state["status"] = ""
                self._push()

        def _repeat_view(self, fp, printer, path):
            lib = self._lib()
            is_copy = in_library(path, lib)
            hits = find_repeats(self._records, (fp or {}).get("fp"), printer)
            if is_copy:
                mine = next((r for r in self._records if os.path.normcase(os.path.join(r["_dir"], r["file"])) == os.path.normcase(os.path.abspath(path))), None)
                hits = [mine] + [h for h in hits if h is not mine] if mine else hits
            if not hits:
                return None
            r = hits[0]
            return {**record_view(r), "is_copy": bool(is_copy), "same_printer": (r.get("printer") or "") == (printer or ""), "others": len(hits) - 1}

        def _active_printer_name(self):
            return self._active_printer or ""

        def _probe(self, msg):
            if self._state.get("busy"):
                return
            try:
                fp = fingerprint_file(msg["copy"], msg.get("plate_index") or 0)
            except Exception:
                return
            if not self._records:
                self._refresh_library(push=False)
            self._state["fp"] = fp
            self._state["repeat"] = self._repeat_view(fp, self._active_printer_name(), msg.get("path"))
            self._push()

        def _analyze(self, msg):
            st = self._state
            c = self._cfg()
            prov = self._provider(c)
            key, _ = self._key(c, prov)
            st.update(stage="measure", status="Measuring the model")
            self._push()
            g, fp = flight_measure(msg["copy"], msg.get("plate_index") or 0, msg.get("name"), msg.get("live"))
            st["project"] = {"name": msg.get("name"), "plate": g["plate"]["n"], "of": g["plate"]["of"]}
            st["ps"] = g["ps"]
            st.update(fp=fp, stage="library", status="Checking your library")
            self._push()
            self._refresh_library(push=False)
            printer = flight_printer(g, self._active_printer_name())
            st["repeat"] = self._repeat_view(fp, printer, msg.get("path"))

            def asking(label):
                st.update(stage="ask", status="Asking " + label)
                self._push()
            ans = flight_answer(g, fp, c, self._records, printer, self._load_cache(), key,
                                force=bool(msg.get("force")), reuse_file=msg.get("reuse"), on_ask=asking)
            if "error" in ans:
                st.update(busy=False, status="", error=ans["error"])
                self._push()
                return
            if ans["cache"] is not None:
                self._save_cache(ans["cache"])
            st.update(stage="rules", status="Checking the answer against your rules")
            self._push()
            meta = ans["meta"]
            self._flight = {"suggestion": ans["suggestion"], "provider": prov, "name": msg.get("name"), "original": msg.get("path") or None,
                            "fp": fp, "source": meta["source"], "from_file": (meta.get("library") or {}).get("file")}
            st["result"] = flight_result(g, ans)
            st.update(busy=False, error=None, status="", stage=None, saved=None)
            self._push(fresh=True)

        def _apply(self, msg):
            st = self._state
            if not st["result"]:
                return
            keys = set(msg.get("keys") or [])
            rows = [r for r in st["result"]["rows"] if r["status"] == "apply" and r["key"] in keys]
            if not rows:
                return
            st.update(busy=True, status="Applying to presets", error=None)
            self._push()
            rep = apply_to_presets(rows, st["ps"] or {})
            done = [r for r in rows if any(a["key"] == r["key"] for a in rep["applied"])]
            for r in st["result"]["rows"]:
                if r["status"] == "apply" and any(a["key"] == r["key"] for a in rep["applied"]):
                    r.update(status="same", reason="applied")
            st.update(busy=False, applied=rep, status="")
            if done and self._queue_library_save(done):
                st.update(busy=True, status="Saving an optimized copy to your library")
            self._push()
            if self._pending_save:
                self._post(type="save_library")  # the export itself has to run on the UI thread

        def _queue_library_save(self, done_rows):
            """Get the copy's path and record ready; the UI thread writes both."""
            c = self._cfg()
            fl = getattr(self, "_flight", None)
            if c.get("autoSave") is False or not fl or not fl.get("fp"):
                return False
            lib = self._lib(c)
            ps = self._state["ps"] or {}
            printer = (as_list(ps.get("printer_settings_id")) or [""])[0]
            try:
                taken = self._fs_retry(lambda: os.listdir(lib) if os.path.isdir(lib) else [], "read your library folder")
            except OSError:
                taken = []
            records = self._records
            if fl.get("from_file"):  # reused from a saved copy: refresh that same copy
                records = [r for r in records if r.get("file") == fl["from_file"]] + [r for r in records if r.get("file") != fl["from_file"]]
            path = library_file_for(lib, fl.get("name"), printer, fl["fp"]["fp"], records, taken)
            rec = build_record(path, fl.get("name"), ps, fl["fp"], fl["suggestion"], done_rows,
                               fl["provider"], (self._state["result"] or {}).get("model"), fl["source"], fl.get("original"))
            self._pending_save = {"path": path, "record": rec}
            return True

        def _save_settings(self, msg):
            c = self._cfg()
            was = self._provider(c)
            err = apply_ai_settings(c, msg)
            if err:
                self._post(type="cfg", error=err)
                return
            now = self._provider(c)
            house, flexi, err = house_from_message(msg)
            if err:
                self._post(type="cfg", error=err)
                return
            lib_err = check_library_dir(msg.get("libraryDir"))
            if lib_err:
                self._post(type="cfg", error=lib_err)
                return
            lib_was = self._lib(c)
            c["house"], c["flexiDesigners"] = house, flexi
            if "target" in msg:
                c["targetPrinter"] = str(msg.get("target") or "")
            if "libraryDir" in msg:
                c["libraryDir"] = str(msg.get("libraryDir") or "").strip()
            if "autoSave" in msg:
                c["autoSave"] = bool(msg.get("autoSave"))
            start_was = open_at_start(c)
            if "openAtStart" in msg:
                c["openAtStart"] = bool(msg.get("openAtStart"))
            ok = self.save_config(json.dumps(c))
            done = "Saved." + (f" The first time you use {PROVIDERS[now]['label']}, Orca asks once to let the plugin reach {_host_name(now)}." if now != was else "")
            if ok and open_at_start(c) and not start_was:
                done += " Aviator opens by itself from the next time Orca starts (Orca asks once to let it run in the background)."
            if ok and self._lib(c) != lib_was:
                done += " Orca asks once to let the plugin use the new library folder."
                self._records = []
                if self._q is not None:
                    self._q.put({"cmd": "library"})
            self._post(type="cfg", message=done if ok else "", error=None if ok else "Orca could not save the settings.", reset=True)
            self._push()

        def _test(self, msg):
            c = self._cfg()
            prov = provider_of(msg.get("provider") or c.get("provider"))
            k = str(msg.get("key") or "").strip() or self._key(c, prov)[0]
            if not k:
                self._post(type="cfg", error=f"No {PROVIDERS[prov]['label']} key to test.")
                return
            model = str(msg.get("model") or "").strip() or self._model(c, prov)
            if not MODEL_RE.match(model):
                self._post(type="cfg", error="That model name has characters a model name never has.")
                return
            try:
                r = ask_ai(prov, k, model, "Reply with the single word OK.", "Reply with the single word OK.", max_tokens=1024)
                self._post(type="cfg", message=f"Key works ({r['model']} answered {r['text'][:20]!r}).")
            except AIError as e:
                self._post(type="cfg", error=str(e))

    class FlightAction(orca.script.ScriptPluginCapabilityBase):
        """Flight as a script action (Plugins dialog, Speed Dial): flies the open plate in the panel."""

        def get_name(self):
            return "Flight"

        def execute(self):
            adv = _AVIATOR
            if adv is None:
                return orca.ExecutionResult.failure(orca.PluginResult.RecoverableError,
                                                    "Turn on Aviator in the Plugins dialog first.")
            return adv.fly()

        def on_cancelled(self):
            adv = _AVIATOR
            if adv is not None and adv.panel is not None:
                adv.on_cancelled()

    @orca.plugin
    class AviatorPlugin(orca.base):
        def register_capabilities(self):
            # Network: one host, asked for once: the chosen provider's API. Nothing else leaves the
            # computer. Switching provider later makes Orca ask once for the new host at the first call.
            # Files: the library folder and everything in it ("<lib>/*"; a bare folder path would
            # cover only the folder, not the copies and records inside). OrcaSlicer 2.5.4 has no
            # fs_create keyword (passing one stopped the plugin from activating), so creating the
            # folder itself is asked in Orca's dialog. The plugin's own work files live under Orca's data folder,
            # which needs no grant.
            # Settings saved by the old "AI Settings Advisor" plugin are read here too, so a renamed
            # install asks for the same host and folder and keeps its settings (see migrate_config).
            global _LEGACY_CFG
            root = read_plugin_config(__file__)
            _LEGACY_CFG = legacy_settings(root, plugin_key_for(__file__))
            # Threading: only with "Open Aviator when Orca starts" on, for the thread that serves the
            # panel docked at startup (the Plugins dialog's run arrow uses Orca's own worker instead).
            extra = {"threading": True} if saved_open_at_start(__file__, root) else {}
            request_permissions(orca.request_permissions, network=[PROVIDERS[saved_provider(__file__, root)]["host"]],
                                **library_permissions(saved_library_dir(__file__, root)), **extra)
            orca.register_capability(Aviator)
            orca.register_capability(FlightAction)

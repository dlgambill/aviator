"""Mesh measurements, standard library only.

The expected numbers below were produced by the plugin's earlier numpy
implementation (0.3.1) on these exact meshes, so they pin the pure-Python
port to the old outputs. Run with  python3 -m pytest tests
"""
import io, math, os, sys, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aviator as A


def _sphere(cx, cy, cz, r, nu, nv):
    V, T = [], []
    for i in range(nv + 1):
        th = math.pi * i / nv
        for j in range(nu):
            ph = 2 * math.pi * j / nu
            V.append((cx + r * math.sin(th) * math.cos(ph), cy + r * math.sin(th) * math.sin(ph), cz + r * math.cos(th)))
    for i in range(nv):
        for j in range(nu):
            a, b = i * nu + j, i * nu + (j + 1) % nu
            T += [(a, a + nu, b), (b, a + nu, b + nu)]
    return V, T


def _object(oid, V, T, paint=False):
    vs = "".join(f'<vertex x="{x:.6f}" y="{y:.6f}" z="{z:.6f}"/>' for x, y, z in V)
    ts = "".join(
        f'<triangle v1="{a}" v2="{b}" v3="{c}"'
        + (f' paint_color="{4 + k % 3}"' if paint and k % 5 == 0 else "")
        + (' paint_supports="1"' if paint and k % 97 == 0 else "")
        + "/>"
        for k, (a, b, c) in enumerate(T))
    return f'<object id="{oid}" type="model"><mesh><vertices>{vs}</vertices><triangles>{ts}</triangles></mesh></object>'


def sample_3mf():
    """A painted, rotated sphere plus a two-copy component object, one raised off the bed."""
    V, T = _sphere(0, 0, 20, 20, 24, 12)
    V2, T2 = _sphere(0, 0, 5, 5, 40, 20)
    res = (_object(1, V, T, paint=True) + _object(2, V2, T2)
           + '<object id="3" type="model"><components>'
             '<component objectid="2" transform="1 0 0 0 1 0 0 0 1 30 0 0"/>'
             '<component objectid="2" transform="0 1 0 -1 0 0 0 0 1 -30 0 40"/></components></object>')
    xml = ('<?xml version="1.0"?><model unit="millimeter"><metadata name="Title">Gen</metadata>'
           f'<resources>{res}</resources><build>'
           '<item objectid="1" transform="0.7071 0.7071 0 -0.7071 0.7071 0 0 0 1 100 100 0"/>'
           '<item objectid="3" transform="1 0 0 0 1 0 0 0 1 50 50 0"/></build></model>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("3D/3dmodel.model", xml)
    return zipfile.ZipFile(buf)


# A 10 mm cube standing on the bed, plus a spare vertex and two bad triangles
# (an index past the end and a degenerate one) that must be skipped.
CUBE_V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10), (5, 5, -2)]
CUBE_T = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
          (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7), (0, 1, 99), (0, 0, 1)]

# Old numpy output for the cube under the transform below (scale 2, rotate, lift).
CUBE_M = [0, 2, 0, -2, 0, 0, 0, 0, 2, 5, -3, 7]
CUBE_EXPECTED = {
    "minx": -15.0, "miny": -3.0, "minz": 3.0, "maxx": 5.0, "maxy": 17.0, "maxz": 27.0,
    "area": 2400.0, "volume": 8000.0, "steep": 0.0, "flat": 400.0, "flatBed": 0.0,
    "mild": 0.0, "upFlat": 400.0, "shallow": 0.0, "tris": 13,
}

# Old numpy facts_3mf() for sample_3mf(), minus the timing and byte count.
SAMPLE_EXPECTED = {
    "ok": True, "truncated": False, "instances": 3, "meshes": 2, "triangles": 3776,
    "size_mm": [105.0, 75.0, 50.0], "height_mm": 50.0, "footprint_cm2": 78.7,
    "volume_cm3": 33.6, "area_cm2": 55.8, "solid_g_pla": 41.7,
    "overhang": {"steep_pct": 23.6, "flat_unsupported_pct": 1.5, "mild_pct": 24.8,
                 "bed_contact_cm2": 0.0, "bed_contact_pct_of_footprint": 0.0, "floating_instances": 1},
    "surface": {"top_flat_pct": 1.6, "shallow_slope_pct": 13.0},
    "detail": {"tris_per_cm2": 67.7, "surface_to_volume": 0.17, "skin_share_pct": 19.9, "smallest_part_mm": 10.0},
    "tallest": {"height_mm": 40.0, "base_mm": [40.0, 40.0], "aspect": 1.0, "rootId": "1"},
    "paint": {"colors": 3, "painted_tris": 116, "painted_pct": 3.1},
    "support_paint": {"painted_tris": 6},
    "parts": [{"name": None, "copies": 1, "size_mm": [40.0, 40.0, 40.0], "volume_cm3": 32.56},
              {"name": None, "copies": 2, "size_mm": [10.0, 10.0, 10.0], "volume_cm3": 1.04}],
    "metadata": {"Title": "Gen"},
}


def test_no_numpy_needed():
    assert not hasattr(A, "np")
    src = open(A.__file__, encoding="utf-8").read()
    assert "import numpy" not in src and '"numpy"' not in src


def test_cube_measure_matches_old_output():
    s = A.measure({"verts": CUBE_V, "tris": CUBE_T}, CUBE_M)
    assert set(s) == set(CUBE_EXPECTED)
    for k, v in CUBE_EXPECTED.items():
        assert math.isclose(s[k], v, rel_tol=1e-9, abs_tol=1e-9), (k, s[k], v)


def test_cube_on_bed_identity():
    s = A.measure({"verts": CUBE_V, "tris": CUBE_T}, A.IDENTITY)
    assert math.isclose(s["volume"], 1000) and math.isclose(s["area"], 600)
    assert s["minz"] == -2           # an unused vertex still counts for the bounds, as before
    assert s["flatBed"] == 0 and math.isclose(s["flat"], 100)   # bottom is 2 mm above that point: not on the bed
    s = A.measure({"verts": CUBE_V[:8], "tris": CUBE_T}, A.IDENTITY)
    assert math.isclose(s["flatBed"], 100) and s["flat"] == 0 and math.isclose(s["upFlat"], 100)


def test_facts_match_old_output():
    f = A.facts_3mf(sample_3mf())
    f.pop("ms"), f.pop("bytes")
    assert f == SAMPLE_EXPECTED


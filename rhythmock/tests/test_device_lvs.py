"""Transistor-level LVS: device extraction from geometry."""
from collections import Counter

import klayout.db as kdb
import pytest

from rhythmock.api import Session
from rhythmock.layout import Layout
from rhythmock.lvs_devices import run_device_lvs
from rhythmock.schematic import Schematic
from rhythmock.spice import schematic_devices


def test_routed_design_matches_at_transistor_level(pdk, counter_sch, tmp_path):
    S = Session(pdk, tmp_path)
    S._sch["c"] = counter_sch
    S.auto_place("c")
    S.add_power_straps("c")
    S.auto_route("c")
    r = S.run_lvs("c", level="transistor")
    # Yosys versions pick slightly different cells (0.65: 95 pairs, others: 94), so the
    # expected count comes from the cells of this schematic and the library's CDL.
    want = dict(sorted(Counter(m for k, _n, _no, m, _p in schematic_devices(counter_sch) if k == "M").items()))
    assert set(want) == {"NMOS_VTL", "PMOS_VTL"} and min(want.values()) > 80, want
    assert r["match"] and r["layout_devices"] == r["schematic_devices"] == want
    # remove every via of one net: both LVS levels must notice
    vias = [o["id"] for o in S.lay("c").objects.values() if o["type"] == "via" and o.get("net") == "en"]
    S.layout_delete("c", vias)
    assert not S.run_lvs("c", level="transistor")["match"]
    assert S.run_lvs("c")["summary"].get("open") == 1


def test_hand_drawn_inverter(pdk):
    """Freeform layout: redraw the inverter cell polygon by polygon as top-level
    shapes (no library instance) and check it against two primitive devices."""
    lib = pdk.lib_layout
    cell = lib.cell("INV_X1")
    l = Layout(pdk, "inv")
    n = 0
    for li in lib.layer_indexes():
        info = lib.get_info(li)
        lpp = pdk.gds_to_lpp.get((info.layer, info.datatype))
        if not lpp:
            continue
        for poly in kdb.Region(cell.begin_shapes_rec(li)).each():
            pts = [[p.x * pdk.dbu, p.y * pdk.dbu] for p in poly.each_point_hull()]
            l.add({"type": "polygon", "layer": lpp[0], "points": pts})
            n += 1
    assert n > 10 and not l.instances()
    m = pdk.lef.macros["INV_X1"]
    for pin in m.pins.values():
        region = kdb.Region(kdb.DPolygon([kdb.DPoint(x, y) for x, y in pin.shapes[0][1]]).to_itype(pdk.dbu))
        c = next(region.decompose_trapezoids_to_region().each()).bbox().center()     # a point on the pin
        l.add({"type": "label", "layer": "metal1", "x": c.x * pdk.dbu, "y": c.y * pdk.dbu,
               "text": {"A": "in", "ZN": "out"}.get(pin.name, pin.name)})
    s = Schematic(pdk, "inv")
    s.add_port("in", "input")
    s.add_port("out", "output")
    s.add_device("n0", "NMOS_VTL", d="out", g="in", s="VSS", b="VSS", w=0.415, l=0.05)
    s.add_device("p0", "PMOS_VTL", d="out", g="in", s="VDD", b="VDD", w=0.63, l=0.05)
    r = run_device_lvs(l, s)
    assert r["match"], r
    assert r["layout_devices"] == {"NMOS_VTL": 1, "PMOS_VTL": 1} and r["unlabelled_ports"] == []
    # wrong transistor width in the schematic is detected
    s.devices["p0"]["w"] = 0.9
    assert not run_device_lvs(l, s)["match"]
    # cutting the poly gate in two breaks the match as well
    s.devices["p0"]["w"] = 0.63
    assert run_device_lvs(l, s)["match"]
    poly = next(o for o in l.objects.values() if o.get("layer") == "poly")
    l.delete([poly["id"]])
    assert not run_device_lvs(l, s)["match"]


EXTRA_DEVICES = """
[[lvs.devices.diode]]
model   = "NDIO"
anode   = "bulk"
cathode = "nsd !~ gate"
compare = "none"

[[lvs.devices.resistor]]
model = "RPOLY"
on    = "poly"
body  = "poly & resmark"
sheet_resistance = 100.0
compare = "value"
tolerance = 0.05
aliases = ["RES"]
"""


@pytest.fixture(scope="module")
def dpdk(pdk, tmp_path_factory):
    """FreePDK45 with a diode and a poly-resistor recognition rule (and a marker layer for the latter)."""
    import shutil
    from rhythmock.pdk import Pdk
    d = tmp_path_factory.mktemp("dpdk")
    for f in pdk.dir.iterdir():
        if f.is_file():
            shutil.copy(f, d / f.name)
    shutil.copytree(pdk.dir / "models", d / "models")
    with open(d / "layers.map", "a") as f:
        f.write("\nresmark drawing 90 0\n")
    toml = (d / "pdk.toml").read_text()
    k = toml.index("[spice]")
    (d / "pdk.toml").write_text(toml[:k] + EXTRA_DEVICES + "\n" + toml[k:])
    return Pdk(d)


def test_antenna_diode_cell(dpdk):
    """ANTENNA_X1 of the open library is a diode on pin A. Its CDL subcircuit is empty, so the
    schematic states the diode as a primitive element."""
    s = Schematic(dpdk, "t")
    s.add_port("a", "input")
    s.add_instance("d1", "ANTENNA_X1", {"A": "a"})
    s.add_instance("u1", "INV_X1", {"A": "a", "ZN": "y"})
    s.add_port("y", "output")
    l = Layout(dpdk, "t")
    l.add({"type": "inst", "name": "d1", "master": "ANTENNA_X1", "x": 0, "y": 0})
    w = dpdk.lef.macros["ANTENNA_X1"].width
    l.add({"type": "inst", "name": "u1", "master": "INV_X1", "x": w, "y": 0})
    pa = l.instance_pins(l.instance("d1"))["A"][0]["anchor"]
    pi = l.instance_pins(l.instance("u1"))
    xa, ya = pi["A"][0]["anchor"]
    l.add({"type": "path", "layer": "metal1", "width": 0.07, "points": [pa, [xa, pa[1]], [xa, ya]]})
    for port, (x, y) in (("a", pa), ("y", pi["ZN"][0]["anchor"]), ("VDD", pi["VDD"][0]["anchor"]),
                         ("VSS", pi["VSS"][0]["anchor"])):
        l.add({"type": "label", "layer": "metal1", "x": x, "y": y, "text": port})
    r = run_device_lvs(l, s)
    assert r["layout_devices"] == {"NDIO": 1, "NMOS_VTL": 1, "PMOS_VTL": 1}
    assert not r["match"]                                   # the schematic has no diode yet
    s.add_element("dio", "D", "NDIO", ["VSS", "a"])
    r = run_device_lvs(l, s)
    assert r["match"], r["errors"]
    assert r["schematic_devices"] == r["layout_devices"] and r["device_kinds_compared"] == ["D", "M", "R"]
    s.devices["dio"]["nodes"] = ["VSS", "y"]                # diode on the wrong net
    assert not run_device_lvs(l, s)["match"]


def test_poly_resistor(dpdk):
    """Hand-drawn poly resistor: 0.1 um wide, 1.0 um under the marker, 100 ohm/square = 1 kohm."""
    l = Layout(dpdk, "r")
    R = lambda layer, *b: l.add({"type": "rect", "layer": layer, "bbox": list(b)})
    R("poly", 0, 0, 0.1, 2.0)
    R("resmark", -0.1, 0.5, 0.2, 1.5)
    for y0, name in ((0.1, "a"), (1.8, "b")):
        R("contact", 0.0175, y0, 0.0825, y0 + 0.065)
        R("metal1", -0.05, y0 - 0.02, 0.15, y0 + 0.085)
        l.add({"type": "label", "layer": "metal1", "x": 0.05, "y": y0 + 0.03, "text": name})
    s = Schematic(dpdk, "r")
    s.add_port("a", "inout")
    s.add_port("b", "inout")
    s.add_element("r0", "R", "RPOLY", ["a", "b"], 1000.0)
    r = run_device_lvs(l, s)
    assert r["match"], r
    assert r["layout_devices"] == {"RPOLY": 1}
    s.devices["r0"]["value"] = 1030.0                       # within the 5 % tolerance
    assert run_device_lvs(l, s)["match"]
    s.devices["r0"]["value"] = 2000.0
    assert not run_device_lvs(l, s)["match"]
    s.devices["r0"].update(value=1000.0, model="")          # a model-less resistor is class RES: an alias
    assert run_device_lvs(l, s)["match"]
    s.devices["r0"]["nodes"] = ["a", "a"]
    assert not run_device_lvs(l, s)["match"]


def test_region_expressions():
    import klayout.db as kdb
    from rhythmock.lvs_devices import DeviceLvsError, region_expr
    A = kdb.Region(kdb.Box(0, 0, 10, 10)) + kdb.Region(kdb.Box(20, 0, 30, 10))
    B = kdb.Region(kdb.Box(5, 0, 8, 10))
    names = {"a": A, "b": B}
    assert region_expr("a & b", names).area() == 30
    assert region_expr("a - b", names).area() == 170
    assert region_expr("a ~ b", names).bbox() == kdb.Box(0, 0, 10, 10)
    assert region_expr("a !~ b", names).bbox() == kdb.Box(20, 0, 30, 10)
    assert region_expr("a !~ b | b", names).area() == 130
    with pytest.raises(DeviceLvsError, match="unknown layer"):
        region_expr("a & nosuch", names)


def test_bulk_extract_needs_well_taps(tmp_path):
    """[lvs.devices] bulk = "extract" (kits whose cells rely on tap cells): the bulk of every
    transistor must reach its supply through a drawn tap. First exercised 2026-11-15."""
    import shutil
    from test_tasks import INVERTER, R
    from rhythmock import tasks
    from rhythmock.api import Session
    kit = tmp_path / "kit"
    shutil.copytree("../USER-DATA/ProcessDesignKit/freepdk45", kit)
    cfg = (kit / "pdk.toml").read_text()
    assert 'bulk    = "assume_supply"' in cfg
    (kit / "pdk.toml").write_text(cfg.replace('bulk    = "assume_supply"', 'bulk    = "extract"'))
    ptap = [R("pimplant", -0.9, -0.1, -0.5, 0.3), R("active", -0.8, 0.0, -0.6, 0.2),
            R("contact", -0.7325, 0.0675, -0.6675, 0.1325), R("metal1", -0.8, 0.065, -0.6, 0.235),
            R("metal1", -0.6, 0.17, -0.09, 0.235)]                               # p+ in substrate, joined to VSS
    ntap = [R("nwell", -0.9, 0.5, -0.3, 1.45), R("nimplant", -0.9, 0.8, -0.5, 1.2), R("active", -0.8, 0.9, -0.6, 1.1),
            R("contact", -0.7325, 0.9675, -0.6675, 1.0325), R("metal1", -0.8, 0.94, -0.09, 1.005)]   # n+ in the n-well, to VDD

    def lvs(name, shapes):
        s = Session(kit, tmp_path / name)
        tasks.setup(s, "t5_freeform_inverter", design="inv")
        s.layout_add_shapes("inv", shapes)
        return s.run_lvs("inv", "transistor"), s

    r, s = lvs("both", INVERTER + ptap + ntap)
    assert r["match"] and r["bulk_handling"] == "extract"
    assert "draw well taps" in s.pdk_info()["devices"]["mos"]["bulk"]             # agents are told
    r, _ = lvs("none", INVERTER)
    assert not r["match"] and {e["model"] for e in r["errors"] if e["type"] == "bulk_not_tied"} == {"NMOS_VTL", "PMOS_VTL"}
    r, _ = lvs("ntap_only", INVERTER + ntap)
    first = r["errors"][0]
    assert not r["match"] and first["type"] == "bulk_not_tied" and first["model"] == "NMOS_VTL"
    assert "p+ tap: active inside pimplant and outside nwell" in first["hint"] and "VSS" in first["hint"]

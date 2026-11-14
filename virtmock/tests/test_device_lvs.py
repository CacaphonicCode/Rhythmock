"""Transistor-level LVS: device extraction from geometry."""
import klayout.db as kdb

from virtmock.api import Session
from virtmock.layout import Layout
from virtmock.lvs_devices import run_device_lvs
from virtmock.schematic import Schematic


def test_routed_design_matches_at_transistor_level(pdk, counter_sch, tmp_path):
    S = Session(pdk, tmp_path)
    S._sch["c"] = counter_sch
    S.auto_place("c")
    S.add_power_straps("c")
    S.auto_route("c")
    r = S.run_lvs("c", level="transistor")
    assert r["match"] and r["layout_devices"] == r["schematic_devices"] == {"NMOS_VTL": 94, "PMOS_VTL": 94}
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

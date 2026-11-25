"""Devices inside placed cells stay as the kit made them: nothing drawn may change
them unnoticed, and a layout where something does is not "done"."""
import shutil

import klayout.db as kdb
import pytest

from rhythmock.api import ApiError, Session

SRC = ("module inv2(input a, output y); wire n; INV_X1 U1(.A(a),.ZN(n)); INV_X1 U2(.A(n),.ZN(y)); endmodule")


@pytest.fixture(scope="module")
def routed(pdk, tmp_path_factory):
    """A finished two-inverter design, made once; each test works on a copy."""
    d = tmp_path_factory.mktemp("routed")
    s = Session(pdk, d / "ws")
    f = d / "inv2.v"
    f.write_text(SRC)
    s.schematic_import("d", str(f), "verilog", "inv2")
    s.auto_place("d")
    s.add_power_straps("d")
    s.auto_route("d")
    assert s.design_status("d")["done"]
    return d / "ws"


@pytest.fixture()
def S(pdk, routed, tmp_path):
    shutil.copytree(routed, tmp_path / "ws")
    return Session(pdk, tmp_path / "ws")


def gate(S, name="U1", kind="n"):
    """[x1, y1, x2, y2] of a transistor gate of a placed inverter."""
    l = S.lay("d")
    o = l.instance(name)
    regs = l.object_regions(o)
    boxes = sorted((p.bbox() for p in (regs["active"] & regs["poly"]).merged().each()), key=lambda b: b.bottom)
    b = boxes[0 if (kind == "n") == (o.get("orient", "R0") in ("R0", "MY")) else -1]
    return [l._u(v) for v in (b.left, b.bottom, b.right, b.top)]


def put(S, *shapes):
    """Put shapes in without the edit check, as a layout from elsewhere could hold them."""
    l = S.lay("d")
    for k, s in enumerate(shapes):
        l.objects[f"X{k}"] = {"id": f"X{k}", "type": "rect", **s}
    l._touch()
    S._save("d")


def changes(S):
    r = S.run_lvs("d")
    return [e for e in r["errors"] if e["type"] == "cell_device_changed"], r


def wider(S):
    x1, y1, x2, y2 = gate(S)
    return {"layer": "active", "bbox": [round(x1 - 0.14, 4), round(y1 - 0.02, 4), round(x2 + 0.14, 4), y2]}


def test_widening_a_cells_transistor_is_not_done(S):
    """The hole this was written for: DRC clean, cell LVS matched, design "done"."""
    put(S, wider(S))
    ch, r = changes(S)
    assert not r["match"] and {c["instance"] for c in ch} == {"U1"} and "gate" in " ".join(c["change"] for c in ch)
    st = S.design_status("d")
    assert st["drc"]["clean"] and not st["lvs"]["match"] and not st["done"]
    assert any(e["type"] == "cell_device_changed" for e in st["lvs"]["first_errors"])
    t = S.run_lvs("d", "transistor")
    assert not t["match"] and any(e["type"] == "cell_device_changed" for e in t["errors"])
    assert not S.design_summary("d")["designs"][0]["done"]


@pytest.mark.parametrize("what", ["longer gate", "new gate on a cell's active", "diffusion only", "well over nmos",
                                  "implant over nmos", "contact on active"])
def test_other_ways_of_changing_a_cells_devices(S, what):
    x1, y1, x2, y2 = gate(S)
    shape = {
        "longer gate": {"layer": "poly", "bbox": [x1, round(y1 - 0.06, 4), round(x2 + 0.01, 4), round(y2 + 0.06, 4)]},
        "new gate on a cell's active": {"layer": "poly", "bbox": [round(x1 - 0.06, 4), y1, round(x1 - 0.01, 4), y2]},
        "diffusion only": {"layer": "active", "bbox": [round(x1 - 0.2, 4), y1, round(x1 - 0.05, 4), y2]},
        "well over nmos": {"layer": "nwell", "bbox": [round(x1 - 0.2, 4), y1, round(x2 + 0.2, 4), y2]},
        "implant over nmos": {"layer": "pimplant", "bbox": [round(x1 - 0.1, 4), y1, round(x2 + 0.1, 4), y2]},
        "contact on active": {"layer": "contact", "bbox": [round(x1 - 0.1, 4), y1, round(x1 - 0.035, 4),
                                                           round(y1 + 0.065, 4)]},
    }[what]
    put(S, shape)
    ch, r = changes(S)
    assert ch and not r["match"], what
    assert {c["instance"] for c in ch} == {"U1"} and all(c["bbox"] and c["hint"] for c in ch)


def test_poly_joining_two_cells_is_seen_by_cell_lvs(S):
    """Metal is all that cell-level LVS follows, so a poly bridge between two gates was invisible to it."""
    a, b = gate(S, "U1"), gate(S, "U2")
    y = round((a[3] + gate(S, "U1", "p")[1]) / 2, 4)
    put(S, {"layer": "poly", "bbox": [min(a[0], b[0]), y, max(a[2], b[2]), round(y + 0.05, 4)]})
    ch, r = changes(S)
    assert not r["match"] and {"U1", "U2"} <= {c["instance"] for c in ch}


def test_wiring_and_shapes_elsewhere_are_fine(S):
    x1, y1, x2, y2 = gate(S)
    put(S, {"layer": "metal3", "bbox": [x1 - 0.2, y1, x2 + 0.2, y2]},           # a wire over the transistor
        {"layer": "active", "bbox": [x1 + 10, y1, x2 + 11, y2]},               # a device somewhere else
        {"layer": "poly", "bbox": [x1 + 10.2, y1 - 0.1, x1 + 10.3, y2 + 0.1]},
        {"layer": "nwell", "bbox": [x1 - 0.1, gate(S, "U1", "p")[1], x2 + 0.1, gate(S, "U1", "p")[3]]})  # well on well
    ch, _ = changes(S)
    assert not ch


def test_redrawing_exactly_what_the_cell_has_changes_nothing(S):
    l = S.lay("d")
    regs = l.object_regions(l.instance("U1"))
    shapes = []
    for layer in ("active", "poly", "contact"):
        for t in regs[layer].decompose_trapezoids_to_region().each():
            b = t.bbox()
            shapes.append({"layer": layer, "bbox": [l._u(v) for v in (b.left, b.bottom, b.right, b.top)]})
    put(S, *shapes)
    ch, _ = changes(S)
    assert not ch


def test_cells_whose_devices_overlap(S):
    l = S.lay("d")
    u1, u2 = l.instance("U1"), l.instance("U2")
    l.objects[u2["id"]] = {**u2, "x": u1["x"] + 0.1, "y": u1["y"], "orient": u1.get("orient", "R0")}
    l._touch()
    S._save("d")
    ch, r = changes(S)
    assert not r["match"] and any("overlap" in c["change"] for c in ch)


def test_drawing_it_is_refused_and_nothing_is_added(S):
    n = len(S.lay("d").objects)
    with pytest.raises(ApiError, match="U1.*(transistor|device)"):
        S.layout_add_shapes("d", [{"type": "rect", "layer": "metal5", "bbox": [5, 5, 6, 6]},
                                  {"type": "rect", **wider(S)}])
    assert len(S.lay("d").objects) == n and S.design_status("d")["done"]


def test_moving_or_changing_a_shape_into_a_cell_is_refused(S):
    w = wider(S)
    away = {**w, "type": "rect", "bbox": [w["bbox"][0] + 10, w["bbox"][1], w["bbox"][2] + 10, w["bbox"][3]]}
    i = S.layout_add_shapes("d", [away])["added"][0]["id"]
    with pytest.raises(ApiError, match="U1"):
        S.layout_move("d", [i], -10, 0)
    with pytest.raises(ApiError, match="U1"):
        S.layout_modify("d", i, {"bbox": w["bbox"]})
    with pytest.raises(ApiError, match="U1"):                  # the cell onto the shape, not the shape onto the cell
        o = S.lay("d").instance("U1")
        S.layout_place("d", "U1", o["x"] + 10, o["y"], o.get("orient", "R0"))
    assert S.lay("d").objects[i]["bbox"] == away["bbox"]


def test_a_bad_layout_can_still_be_repaired(S):
    """A change that is already there (an import) must not block edits that do not add to it."""
    put(S, wider(S))
    S.layout_add_shapes("d", [{"type": "rect", "layer": "metal5", "bbox": [5, 5, 6, 6]}])
    o = S.lay("d").instance("U2")
    S.layout_move("d", [o["id"]], 5, 0)
    S.layout_move("d", [o["id"]], -5, 0)
    S.layout_delete("d", ["X0"])
    assert S.design_status("d")["done"] or not changes(S)[0]
    assert not changes(S)[0]


def test_import_reports_a_changed_cell(S, tmp_path):
    put(S, wider(S))
    p = S.export_gds("d", str(tmp_path / "x.gds"))["path"]
    r = S.layout_import("e", p)
    assert r["cell_devices_changed"] and "U1" in {c["instance"] for c in r["cell_devices_changed"]}


def test_import_says_when_a_cell_differs_from_the_kits(S, tmp_path, pdk):
    """The kit's copy is used instead, which is right, but saying so in general terms hid the difference."""
    p = S.export_gds("d", str(tmp_path / "x.gds"))["path"]
    L = kdb.Layout()
    L.read(p)
    assert S.layout_import("same", p)["cells_replaced_that_differed"] == []
    L.cell("INV_X1").shapes(L.layer(*pdk.gds_of("poly"))).insert(kdb.Box(0, 0, 500, 500))
    L.write(p)
    assert S.layout_import("other", p)["cells_replaced_that_differed"] == ["INV_X1"]


def test_modify_refuses_fields_that_do_not_apply(S):
    i = S.lay("d").instance("U1")["id"]
    with pytest.raises(ApiError, match="bbox.*inst"):
        S.layout_modify("d", i, {"bbox": [0, 0, 1, 1]})
    assert "bbox" not in S.lay("d").objects[i]


def test_a_kit_without_device_layers_says_it_is_not_checked(minipdk, tmp_path):
    from rhythmock.celldevices import not_checked
    cfg = dict(minipdk.lvs_cfg)
    try:
        minipdk.lvs_cfg = {k: v for k, v in cfg.items() if k != "devices"}
        assert "lvs.devices" in not_checked(minipdk)
    finally:
        minipdk.lvs_cfg = cfg


def test_the_web_ui_shows_the_refusal(S):
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser

    from rhythmock.ui import serve
    n = len(S.lay("d").objects)
    w = wider(S)
    httpd = serve(S, port=0, block=False)
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}")
            page.wait_for_function("st && st.layers")
            page.evaluate("b => {sel=b; $('rlayer').value='active'; $('rnet').value=''; return addRect()}", w["bbox"])
            page.wait_for_function("document.body.innerText.includes('edit rejected')")
            assert "U1 (INV_X1)" in page.inner_text("body")
            browser.close()
    finally:
        httpd.shutdown()
    assert len(S.lay("d").objects) == n

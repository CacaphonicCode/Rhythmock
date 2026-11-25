"""Sizes and models of schematic devices: what cannot exist, or is outside what the
kit's models cover, is refused, with the reason."""
import shutil
from pathlib import Path

import pytest

from rhythmock.api import ApiError, Session
from rhythmock.devicelimits import limits, scan_models
from rhythmock.pdk import Pdk

NETS = {"d": "y", "g": "a", "s": "VSS", "b": "VSS"}


def add(S, w, l, model="NMOS_VTL", name="M1"):
    return S.schematic_edit("t", "add_device", name, model, {**NETS, "w": w, "l": l})


@pytest.fixture()
def S(pdk, tmp_path):
    s = Session(pdk, tmp_path / "ws")
    s.schematic_new("t")
    return s


@pytest.fixture()
def kit(pdk, tmp_path):
    """A copy of the free kit whose settings a test may change. Returns kit(settings, models) -> Pdk."""
    k = tmp_path / "kit"
    shutil.copytree(pdk.dir, k, ignore=shutil.ignore_patterns("*.gds", "*.lib"))

    def make(settings="", models=None):
        toml = k / "pdk.toml"
        toml.write_text((pdk.dir / "pdk.toml").read_text() + "\n" + settings)
        for name, text in (models or {}).items():
            (k / "device_models" / name).write_text(text)
        return Pdk(k)
    return make


@pytest.mark.parametrize("w, l, why", [(-1, 0.05, "W"), (0.2, 0, "L"), (float("nan"), 0.05, "W"), ("x", 0.05, "number"),
                                       (0.2, float("inf"), "L"), (0.2, 0.0513, "grid"), (0.2013, 0.05, "grid"),
                                       (0.2, 0.045, "minWidth"), (0.0875, 0.05, "minWidth")])
def test_sizes_that_cannot_exist_are_refused(S, w, l, why):
    with pytest.raises(ApiError, match=why):
        add(S, w, l)
    assert not S.sch("t").devices


def test_unknown_model_is_refused_and_the_known_ones_are_named(S):
    with pytest.raises(ApiError, match="NOT_A_MODEL.*NMOS_VTL"):
        add(S, 0.2, 0.05, "NOT_A_MODEL")


def test_good_sizes_are_taken(S):
    add(S, 0.09, 0.05)
    add(S, 12.5, 0.0525, name="M2")
    add(S, 0.2, 0.05, "pmos_vtl", "M3")                 # SPICE does not care about case
    assert len(S.sch("t").devices) == 3


def test_two_terminal_values(S):
    for bad in (-5, 0, float("nan")):
        with pytest.raises(ApiError, match="value"):
            S.schematic_edit("t", "add_device", "R1", "", {"kind": "R", "nodes": ["a", "y"], "value": bad})
    S.schematic_edit("t", "add_device", "R1", "", {"kind": "R", "nodes": ["a", "y"], "value": 100})


def test_the_free_kits_limits_come_from_its_own_rules(pdk):
    lim = limits(pdk, "NMOS_VTL")
    assert lim["w_min"] == 0.09 and lim["l_min"] == 0.05 and lim["w_max"] is None
    assert "minWidth(active)" in lim["source"] and "minWidth(poly)" in lim["source"]


def test_limits_from_the_kits_settings(kit, tmp_path):
    p = kit('[devices.NMOS_VTL]\nw = [0.12, 2.0]\nl = [0.05, 0.1]\n')
    S = Session(p, tmp_path / "ws2")
    S.schematic_new("t")
    for w, l in ((0.1, 0.05), (2.5, 0.05), (0.2, 0.2)):
        with pytest.raises(ApiError, match="pdk.toml"):
            add(S, w, l)
    add(S, 0.12, 0.1)


def test_a_fixed_list_of_sizes(kit, tmp_path):
    """Some devices exist only in the measured sizes."""
    p = kit('[devices.NMOS_VTL]\nsizes = [[0.15, 0.05], [0.3, 0.05]]   # [W, L]\n')
    S = Session(p, tmp_path / "ws2")
    S.schematic_new("t")
    with pytest.raises(ApiError, match=r"0\.15.*0\.3"):
        add(S, 0.2, 0.05)
    add(S, 0.3, 0.05)


BINNED = """* binned model: each bin has its own measured range
.model nbin.0 nmos level=54
+ lmin = 4.5e-08 lmax=1.0e-07 wmin=9e-08
+ wmax = 1.0u vth0=0.3
.MODEL nbin.1 NMOS LEVEL=54 lmin=1e-7 lmax=5e-7 wmin=90n wmax=1u vth0=0.4
.subckt nwrap d g s b w=1u l=50n
.model inner.0 nmos level=54 lmin=45n lmax=60n wmin=2.5e-7 wmax=3.5e-7
M1 d g s b inner w={w} l={l}
.ends
"""


def test_ranges_stated_in_model_files(kit, tmp_path):
    p = kit(models={"binned.inc": BINNED})
    m = scan_models(p)
    assert len(m["NBIN"]["bins"]) == 2 and m["NWRAP"]["kind"] == "subckt" and len(m["NWRAP"]["bins"]) == 1
    S = Session(p, tmp_path / "ws2")
    S.schematic_new("t")
    add(S, 0.5, 0.05, "nbin", "A")
    add(S, 0.5, 0.3, "nbin", "B")
    for w, l in ((1.2, 0.05), (0.5, 0.6)):
        with pytest.raises(ApiError, match="model file"):
            add(S, w, l, "nbin", "C")
    add(S, 0.3, 0.05, "nwrap", "D")
    with pytest.raises(ApiError, match="model file"):
        add(S, 0.5, 0.05, "nwrap", "E")


def test_models_in_included_files_and_library_sections(kit):
    p = kit('', {"top.inc": '.include "sub/inner.txt"\n', })
    d = p.dir / "device_models" / "sub"
    d.mkdir()
    (d / "inner.txt").write_text(".model nin nmos level=54 lmin=50n lmax=60n wmin=90n wmax=1u\n")
    (p.dir / "corners.lib").write_text(".lib tt\n.model ntt nmos level=54\n.endl tt\n.lib ff\n.model nff nmos level=54\n.endl\n")
    toml = p.dir / "pdk.toml"
    toml.write_text(toml.read_text().replace("[spice]", '[spice]\nmodels = ["device_models/top.inc"]\n'
                                             'model_libs = [["corners.lib", "tt"]]'))
    m = scan_models(Pdk(p.dir))
    assert "NIN" in m and "NTT" in m and "NFF" not in m


def test_imported_netlists_are_checked_too(S, tmp_path):
    f = tmp_path / "x.sp"
    f.write_text(".subckt x a y VDD VSS\nM1 y a VSS VSS NMOS_VTL W=0.2u L=0.05u\n"
                 "M2 y a VDD VDD PMOS_VTL W=0.01u L=0.05u\nM3 y a VDD VDD OTHER W=0.2u L=0.05u\n.ends\n")
    with pytest.raises(ApiError) as e:
        S.schematic_import("i", str(f))
    assert "M2" in str(e.value) and "M3" in str(e.value) and "M1" not in str(e.value)      # all problems at once
    j = tmp_path / "x.json"
    import json
    j.write_text(json.dumps({"format": "rhythmock-schematic-1", "name": "x", "ports": {}, "instances": {},
                             "devices": {"M9": {"model": "NMOS_VTL", "d": "y", "g": "a", "s": "VSS", "b": "VSS",
                                                "w": -1, "l": 0.05}}}))
    with pytest.raises(ApiError, match="M9"):
        S.schematic_import("i", str(j))


def test_the_kits_own_cells_are_within_its_limits(pdk):
    """The check must not be stricter than the kit's own library."""
    from rhythmock.devicelimits import problem
    from rhythmock.netlist_import import spice_length_um
    bad = []
    for sub in pdk.cdl.values():
        for d in sub.devices:
            par = {k.upper(): v for k, v in d.params.items()}
            if d.kind == "M":
                why = problem(pdk, d.model, spice_length_um(par["W"]), spice_length_um(par["L"]))
                if why:
                    bad.append((sub.name, d.name, why))
    assert not bad, bad[:5]


def test_simulation_says_when_a_device_is_outside_the_models_range(kit, tmp_path):
    """A layout (an import, a hand drawing) can hold a device the model was never made for."""
    p = kit('[devices.NMOS_VTL]\nw = [0.09, 0.3]\n')
    S = Session(p, tmp_path / "ws2")
    S.schematic_new("t")
    for port, d in (("a", "input"), ("y", "output")):
        S.schematic_edit("t", "add_port", port=port, direction=d)
    add(S, 0.2, 0.05)
    S.schematic_edit("t", "add_device", "M2", "PMOS_VTL", {"d": "y", "g": "a", "s": "VDD", "b": "VDD", "w": 0.4, "l": 0.05})
    r = S.simulate("t", {"a": {"bits": "01", "period_ns": 1}}, 2.0)
    assert r["outside_model_range"] == []
    S.sch("t").devices["M1"]["w"] = 0.9                     # as a saved design from before the check could hold
    r = S.simulate("t", {"a": {"bits": "01", "period_ns": 1}}, 2.0)
    assert len(r["outside_model_range"]) == 1 and "M1" in r["outside_model_range"][0]


def test_agents_are_told_the_limits(S):
    d = S.pdk_info()["devices"]["limits"]
    assert d["NMOS_VTL"]["w_min"] == 0.09 and "source" in d["PMOS_VTL"]


WRAPPED = """* as real kits write them: the bins outside, a subcircuit of the same name around them
.LIB typical
 .lib 'top.lib' core
.ENDL
.lib core
.model nw.0 nmos level=54
+lmin = 5e-008
+lmax = 1e-007 wmin=9e-8 wmax=1e-6
.model nw.1 nmos level=54 lmin=1e-7 lmax=1e-6 wmin=9e-8 wmax=1e-6
.subckt nw d g s b w=10u l=0.28u nf=1 as=0 ad=0
m0 d g s b nw w='w' l='l' nf=nf as=as ad=ad
.ends
.subckt nw_sab d g s b w=10u l=0.28u
xr1 d d1 b rr
m0 d1 g s b nw w='w' l='l'
.ends
.endl
"""


def test_bins_outside_the_subcircuit_that_uses_them(kit):
    p = kit()
    (p.dir / "top.lib").write_text(WRAPPED)
    toml = p.dir / "pdk.toml"
    toml.write_text(toml.read_text().replace("[spice]", '[spice]\nmodels = ["device_models/NMOS_VTL.inc"]\n'
                                             'model_libs = [["top.lib", "typical"]]'))
    m = scan_models(Pdk(p.dir))
    assert m["NW"]["kind"] == "subckt" and len(m["NW"]["bins"]) == 2 and m["NW"]["params"] >= {"w", "l", "nf", "as"}
    assert m["NW_SAB"]["kind"] == "subckt" and len(m["NW_SAB"]["bins"]) == 2        # its transistor's ranges are its own
    lim = limits(Pdk(p.dir), "nw_sab")
    assert (lim["l_min"], lim["l_max"], lim["w_max"]) == (0.05, 1.0, 1.0)


BODY_PARAMS = """.subckt nb d g s b
+
.param l = 1 w = 1 ad = 0 as = 0 nf = 1.0
mnb d g s b nb__model l = {l} w = {w} ad = {ad} as = {as}
.model nb__model.0 nmos level=54 lmin=45n lmax=1u wmin=90n wmax=10u vth0=0.4
.ends
.subckt nosize d g s b
m1 d g s b nb__model l=1u w=1u
.ends
"""


def test_parameters_declared_inside_the_subcircuit_reach_the_simulator(kit, tmp_path):
    """Some kits declare a subcircuit's parameters in its body. They were not seen, W and L were left out
    of the netlist without a word, and every size simulated as the default one (found with a real kit)."""
    p = kit(models={"body.inc": BODY_PARAMS})
    assert scan_models(p)["NB"]["params"] >= {"l", "w", "ad", "as", "nf"}
    S = Session(p, tmp_path / "ws2")

    def line(model, w):
        S.schematic_new("t")
        S.schematic_edit("t", "add_port", port="a", direction="input")
        add(S, w, 0.05, model)
        return next(x for x in Path(S.spice_netlist("t")["path"]).read_text().splitlines() if model in x)
    assert "w=0.3" in line("nb", 0.3).lower() and "l=0.05" in line("nb", 0.3).lower()
    with pytest.raises(ApiError, match="nosize.*takes no W or L"):       # never left out without a word
        line("nosize", 0.3)

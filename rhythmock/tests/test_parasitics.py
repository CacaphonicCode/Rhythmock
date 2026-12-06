"""Parasitics of a layout in simulation (parasitics.py), checked against hand calculations on the
GF180MCU inverter (tests/test_gf180mcu.py) and FreePDK45. Each test changes one thing and checks
the difference, so everything else cancels out.

GF180MCU values (pdk.toml [parasitics], from open_pdks): Metal1 0.09 ohm/sq, area 0.029304 fF/um2,
edge 0.040002 fF/um, side 0.033896 fF/(spacing + 0.034 um); Metal2 over Metal1 0.059027 fF/um2 and
0.049021 fF/um of edge; a contact on poly 8 ohm, on n+ diffusion 6.3 ohm, on p+ 5.2 ohm."""
import pytest

from rhythmock import spice
from rhythmock.api import ApiError, Session
from rhythmock.parasitics import KINDS, ParasiticsError, chosen, values

from test_gf180mcu import KIT, R, inverter
from rhythmock.pdk import Pdk


@pytest.fixture(scope="module")
def kit():
    return Pdk(KIT)


@pytest.fixture()
def S(kit, tmp_path):
    return Session(kit, tmp_path / "ws")


def bench(S, kinds=True, d="inv"):
    return spice.Bench(S.pdk, S.sch(d), S.lay(d), "layout", kinds)


def resistance(devices, a, b) -> float:
    """Effective resistance between two nodes of the resistors in a netlist (nodal analysis)."""
    edges = [(n[0], n[1], float(p["value"])) for k, _name, n, _m, p in devices if k == "R"]
    nodes = sorted({x for e in edges for x in e[:2]} | {a, b})
    idx = {n: i for i, n in enumerate(nodes)}
    N = len(nodes)
    G = [[0.0] * N for _ in range(N)]
    for x, y, r in edges:
        i, j = idx[x], idx[y]
        G[i][i] += 1 / r
        G[j][j] += 1 / r
        G[i][j] -= 1 / r
        G[j][i] -= 1 / r
    # inject 1 A at a, take it out at b (b is the reference): solve G' v = e_a
    keep = [i for i in range(N) if i != idx[b]]
    M = [[G[i][j] for j in keep] + [1.0 if i == idx[a] else 0.0] for i in keep]
    n = len(M)
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        if abs(M[c][c]) < 1e-15:
            continue
        for r in range(n):
            if r != c and M[r][c]:
                f = M[r][c] / M[c][c]
                M[r] = [x - f * y for x, y in zip(M[r], M[c])]
    v = {keep[i]: M[i][n] / M[i][i] if abs(M[i][i]) > 1e-15 else 0.0 for i in range(n)}
    return v[idx[a]]


def gate_of(devices, model):
    return next(d[2][1] for d in devices if d[0] == "M" and d[3] == model)


def source_of(devices, model):
    return next(d[2][2] for d in devices if d[0] == "M" and d[3] == model)


def long_input(length):
    return R("Metal1", -length, 2.23, 0.35, 2.57)


def label_at_far_end(S, d, length):
    """The input's label where the wire starts (by default it is near the gate)."""
    lab = next(o for o in S.lay(d).objects.values() if o["type"] == "label" and o["text"] == "a")
    S.layout_modify(d, lab["id"], {"x": -length + 0.1})


# ------------------------------------------------------------------ the switch
def test_the_kinds_can_be_chosen():
    assert chosen(True) == chosen(None) == chosen("all") == frozenset(KINDS)
    assert chosen(False) == chosen("none") == frozenset()
    assert chosen(["wire_r", "ground_c"]) == chosen("wire_r, ground_c") == {"wire_r", "ground_c"}
    assert chosen({"wire_r": True, "via_r": False}) == {"wire_r"}
    with pytest.raises(ParasiticsError, match="unknown parasitics"):
        chosen(["wire_resistance"])


def test_values_come_from_pdk_toml_the_tech_file_and_the_lef(pdk, kit):
    v = values(pdk)                                           # FreePDK45
    assert v.sheet["metal1"] == 0.38 and v.cut["via1"] == 5.69               # tech file (the LEF says 5)
    assert v.area["metal2"] == pytest.approx(0.040896)                       # LEF, pF -> fF
    assert v.over[("metal2", "metal1")] == pytest.approx((0.034, 0.049))     # tech file, aF -> fF
    assert "metal1" not in v.side                                             # neither file has it
    g = values(kit)                                           # GF180MCU: pdk.toml
    assert g.sheet["Metal1"] == 0.09 and g.cut_on[("Contact", "Poly2")] == 8.0
    assert g.side["Metal1"] == pytest.approx((0.033896, 0.034))


# ------------------------------------------------------------------ resistance
def test_wire_resistance_is_squares_times_sheet_resistance(S):
    """50 um more of a 0.34 um wide Metal1 input wire: 50 / 0.34 * 0.09 ohm more to the gates."""
    rs = []
    for length in (100.0, 50.0):
        d = inverter(S, f"inv{length:g}", input=long_input(length))
        label_at_far_end(S, d, length)
        b = bench(S, ["wire_r", "via_r"], d)
        rs.append(resistance(b.devices, "a", gate_of(b.devices, "nmos_3p3")))
    assert rs[0] - rs[1] == pytest.approx(50 / 0.34 * 0.09, rel=1e-3)


def test_contact_and_via_resistance(S):
    """With via_r the input reaches the gates through one contact on poly (8 ohm); the nmos
    source reaches VSS through its two contacts on n+ diffusion in parallel (6.3 / 2 ohm), the
    pmos source VDD through its four on p+ diffusion (5.2 / 4 ohm)."""
    inverter(S, input=long_input(20.0))
    on, off = bench(S, ["wire_r", "via_r"]).devices, bench(S, ["wire_r"]).devices
    g_on, g_off = (resistance(d, "a", gate_of(d, "nmos_3p3")) for d in (on, off))
    assert g_on - g_off == pytest.approx(8.0, abs=0.01)
    s_on, s_off = (resistance(d, "VSS", source_of(d, "nmos_3p3")) for d in (on, off))
    # the two contacts sit at different places along the metal, so they are not quite in parallel
    assert s_on - s_off == pytest.approx(6.3 / 2, rel=0.02)
    p_on, p_off = (resistance(d, "VDD", source_of(d, "pmos_3p3")) for d in (on, off))
    # four contacts 0.5 um apart along a 0.38 um wide Metal1 strip (0.118 ohm between
    # neighbours), fed from one end: a ladder, a little more than 5.2 / 4
    step = 0.5 / 0.38 * 0.09
    ladder = [("R", "", [f"m{k}", "diffusion"], "", {"value": "5.2"}) for k in range(4)]
    ladder += [("R", "", [f"m{k}", f"m{k + 1}"], "", {"value": str(step)}) for k in range(3)]
    assert p_on - p_off == pytest.approx(resistance(ladder, "m0", "diffusion"), rel=0.01)
    assert 5.2 / 4 < p_on - p_off < 6.3 / 4


def test_without_resistance_the_nets_are_single_nodes(S):
    inverter(S)
    d = bench(S, ["ground_c", "coupling_c", "junction_c"]).devices
    assert not [x for x in d if x[0] == "R"]
    assert {x[2][1] for x in d if x[0] == "M"} == {"a"}       # both gates on the net itself


# ------------------------------------------------------------------ capacitance
def test_capacitance_to_ground_is_area_and_edge(S):
    caps = []
    for length in (100.0, 50.0):
        d = inverter(S, f"inv{length:g}", input=long_input(length))
        caps.append(bench(S, ["ground_c"], d).parasitics["ground_ff"]["a"])
    by_hand = 50 * 0.34 * 0.029304 + 2 * 50 * 0.040002
    assert caps[0] - caps[1] == pytest.approx(by_hand, rel=1e-3)


def fringe(near, far, area_ff=0.059027, halo=8.0):
    """Magic's fringe model: the part of an edge's fringe that reaches a shape lying from `near`
    to `far` um out from it (spread 0.02 per aF/um2 of the pair's area value; the 8 um halo = 1)."""
    import math
    a = 0.02 * area_ff * 1e3
    return (math.atan(a * far) - math.atan(a * near)) / math.atan(a * halo)


# the output's Metal2: from a via on its Metal1 up to y 12 (out of reach of the input, 8 um),
# then left along y 12.0 - 12.3
UP_AND_LEFT = [R("Via1", 0.855, 3.37, 1.115, 3.63), R("Metal2", 0.8, 3.36, 1.125, 12.3),
               R("Metal2", -40.0, 12.0, 1.125, 12.3)]


def test_a_wire_over_another_net_couples_to_it(S):
    """The output's Metal2 comes down across the Metal1 input (x -40..-39): 1.0 x 0.34 um of
    overlap (Metal2 over Metal1 0.059027 fF/um2); its two sides see the input beyond them for
    the whole 8 um (0.34 um each, 0.049021 fF/um); and the input's two edges see the Metal2
    above, beside them (Metal1 edge to Metal2 0.032918 fF/um): 0.79 to 9.73 um up from the top
    edge (all of it within reach), 0 to 1.23 um down from the bottom edge."""
    inverter(S, input=long_input(100.0))
    S.layout_add_shapes("inv", UP_AND_LEFT)
    before = bench(S).parasitics["coupling_ff"]["a | y"]
    S.layout_add_shapes("inv", [R("Metal2", -40.0, 1.0, -39.0, 12.3)])
    after = bench(S).parasitics["coupling_ff"]["a | y"]
    by_hand = (1.0 * 0.34 * 0.059027 + 2 * 0.34 * 0.049021
               + 1.0 * 0.032918 * (fringe(0, 0.79) + fringe(0.79, 9.73)) + 1.0 * 0.032918 * fringe(0, 1.23))
    assert after - before == pytest.approx(by_hand, rel=0.01)


def test_wires_on_two_layers_side_by_side_couple_through_their_fringe(S):
    """The output's Metal2 runs along the Metal1 input, 0.79 um above its top edge (y 3.36 -
    3.64 over 2.23 - 2.57), for 40 um instead of 20: 20 um more of the Metal2's lower edge
    reaching down to the input (0.79 to 1.13 um away, 0.049021 fF/um) and of the input's upper
    edge reaching up to the Metal2 (0.79 to 1.07 um, 0.032918 fF/um)."""
    coupling = []
    for x in (40.0, 20.0):
        d = inverter(S, f"along{x:g}", input=long_input(100.0))
        S.layout_add_shapes(d, [R("Via1", 0.855, 3.37, 1.115, 3.63), R("Metal2", -x, 3.36, 1.125, 3.64)])
        coupling.append(bench(S, True, d).parasitics["coupling_ff"]["a | y"])
    by_hand = 20 * (0.049021 * fringe(0.79, 1.13) + 0.032918 * fringe(0.79, 1.07))
    assert coupling[0] - coupling[1] == pytest.approx(by_hand, rel=0.01)


def test_a_neighbour_takes_the_fringe_it_stands_in(S):
    """A wire's edge fringe to the substrate stops at the first shape beside it on its layer: a
    Metal1 wire of the output 0.3 um above the input, 40 um longer, leaves 40 um more of the
    input's upper edge only the first 0.3 um of its fringe (Metal1 to substrate: 0.040002
    fF/um, spread from 0.029304 fF/um2)."""
    ground = []
    for start in (-20.0, -60.0):
        d = inverter(S, f"n{-start:g}", input=long_input(100.0))
        S.layout_add_shapes(d, [R("Metal1", start, 2.87, 1.17, 3.21)])
        ground.append(bench(S, True, d).parasitics["ground_ff"]["a"])
    lost = 40 * 0.040002 * fringe(0.3, 8.0, area_ff=0.029304)
    assert ground[0] - ground[1] == pytest.approx(lost, rel=0.01)


def test_floating_metal_with_coupling_switched_off_is_ground(S):
    """Without coupling, what a net has to a floating strip counts as to ground, like any other
    net's (the usual decoupled extraction)."""
    inverter(S, input=long_input(100.0))
    S.layout_add_shapes("inv", [R("Metal1", -60.0, 2.9, -10.0, 3.2)])
    off = bench(S, ["ground_c"]).parasitics
    assert off["coupling_ff"] == {} and "floating1" not in off["ground_ff"]
    alone = inverter(S, "alone", input=long_input(100.0))
    gained = off["ground_ff"]["a"] - bench(S, ["ground_c"], alone).parasitics["ground_ff"]["a"]
    # the side coupling to the strip, less the fringe of the input's upper edge it stands in
    by_hand = 0.033896 * 50 / (0.33 + 0.034) - 50 * 0.040002 * fringe(0.33, 8.0, 0.029304)
    assert gained == pytest.approx(by_hand, rel=0.01)


def test_wires_side_by_side_couple_and_a_wire_between_shields(S):
    """A Metal1 wire of the output 0.3 um above the input wire, 50.35 um alongside it:
    0.033896 * 50.35 / (0.3 + 0.034) fF."""
    inverter(S, input=long_input(100.0))
    before = bench(S).parasitics["coupling_ff"].get("a | y", 0.0)
    S.layout_add_shapes("inv", [R("Metal1", -50.0, 2.87, 1.17, 3.21)])
    after = bench(S).parasitics["coupling_ff"]["a | y"]
    assert after - before == pytest.approx(0.033896 * 50.35 / (0.3 + 0.034), rel=0.02)
    # 1.0 um away (within the 2 um halo; it stays clear of the pmos source metal at y 3.99),
    # then with a floating Metal1 strip between them: shielded where the strip is
    far = inverter(S, "far", input=long_input(100.0))
    S.layout_add_shapes(far, [R("Metal1", -50.0, 3.57, 1.17, 3.91)])
    open_ = bench(S, True, far).parasitics["coupling_ff"]["a | y"] - before
    assert open_ == pytest.approx(0.033896 * 50.35 / (1.0 + 0.034), rel=0.02)
    S.layout_add_shapes(far, [R("Metal1", -60.0, 2.9, -10.0, 3.2)])
    shielded = bench(S, True, far).parasitics["coupling_ff"]["a | y"] - before
    # 40 of the 50.35 um are behind it (the wire also passes over the input's poly: that part
    # stays). The strip is on no net, so the two wires are coupled through it instead, like
    # capacitors in series: input to strip (50 um, 0.33 um apart), strip to output (40 um,
    # 0.37 um apart), and the strip's own capacitance to the substrate (its area; of its long
    # edges' fringe only what the neighbours leave; its ends and the 10 um with no neighbour above).
    to_input, to_output = 0.033896 * 50 / (0.33 + 0.034), 0.033896 * 40 / (0.37 + 0.034)
    to_substrate = (50 * 0.3 * 0.029304 + 0.040002 * (50 * fringe(0, 0.33, 0.029304) + 40 * fringe(0, 0.37, 0.029304)
                                                      + 10 + 2 * 0.3))
    through = to_input * to_output / (to_input + to_output + to_substrate)
    direct = open_ - 0.033896 * 40 / (1.0 + 0.034)
    assert shielded == pytest.approx(direct + through, rel=0.01)
    assert shielded > open_                # floating metal between two wires couples them more, not less


def test_coupling_switched_off_goes_to_ground(S):
    inverter(S, input=long_input(100.0))
    S.layout_add_shapes("inv", [R("Metal1", -50.0, 2.87, 1.17, 3.21)])
    on = bench(S).parasitics
    off = bench(S, ["ground_c", "wire_r", "via_r", "junction_c"]).parasitics
    assert off["coupling_ff"] == {}
    for net in ("a", "y"):
        coupled = sum(c for pair, c in on["coupling_ff"].items() if net in pair.split(" | "))
        assert off["ground_ff"][net] == pytest.approx(on["ground_ff"][net] + coupled, rel=1e-3)


def test_junctions_can_be_left_out(S):
    inverter(S)
    with_j = [d for d in bench(S, ["junction_c"]).devices if d[0] == "M"]
    without = [d for d in bench(S, []).devices if d[0] == "M"]
    assert all("AS" in d[4] and "PD" in d[4] for d in with_j)
    assert not any("AS" in d[4] or "AD" in d[4] for d in without)


# ------------------------------------------------------------------ in simulation
def test_parasitics_slow_the_inverter_down(S):
    """A 300 um Metal1 wire on the output: about 21 fF of load."""
    inverter(S)
    S.layout_add_shapes("inv", [R("Metal1", 1.17, 2.0, 301.17, 2.34)])
    m = {"d": "trig v(a) val=1.65 rise=1 targ v(y) val=1.65 fall=1"}
    stim = {"a": {"bits": "01", "period_ns": 5}}
    full = S.simulate("inv", stim, 10, source="layout", measures=m)
    none = S.simulate("inv", stim, 10, source="layout", measures=m, parasitics=False)
    assert full["measures"]["d"] > 2 * none["measures"]["d"]
    assert full["parasitics"]["resistors"] > 0 and none["parasitics"]["kinds"] == []
    assert full["wire_capacitance_ff"]["port_nets"]["y"] > 20


def test_every_entry_point_takes_the_switch(S, tmp_path):
    inverter(S)
    r = S.simulate("inv", {"a": 1}, 1, source="layout", parasitics=["ground_c"])
    assert r["parasitics"]["kinds"] == ["ground_c"] and "ground_c" in r["note"]
    with pytest.raises(ApiError, match="unknown parasitics"):
        S.simulate("inv", {"a": 1}, 1, source="schematic", parasitics=["wires"])
    assert S.spice_netlist("inv", "layout", parasitics="none")["parasitics"]["resistors"] == 0
    t = S.simulate_logic("inv", "layout", parasitics=False)["table"]
    assert [row["layout"]["y"] for row in t] == [1, 0]
    info = S.pdk_info()["parasitics"]
    assert info["wire_r"]["missing"] == [] and info["coupling_c"]["side_missing"] == []
    import asyncio
    import json
    import subprocess
    import sys
    from rhythmock.server import build_server
    m = build_server(S)
    out = asyncio.run(m.call_tool("simulate", {"design": "inv", "inputs": {"a": 1}, "tstop_ns": 1, "source": "layout",
                                                "parasitics": ["via_r"]}))
    assert '"kinds"' in str(out) and "via_r" in str(out) and "ground_c" not in str(out).split('"kinds"')[1][:40]
    r = subprocess.run([sys.executable, "-m", "rhythmock", "--pdk", str(KIT), "--workspace", str(S.ws),
                        "sim", "inv", "--source", "layout", "--parasitics", "wire_r,ground_c"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_a_long_wire_carries_half_its_capacitance_at_each_end(S):
    """The pi model: a 200 um input wire between its label and the gate side gets half of its
    capacitance to ground at each end, so its Elmore delay is the distributed wire's."""
    d = inverter(S, input=long_input(200.0))
    label_at_far_end(S, d, 200.0)
    b = bench(S, ["wire_r", "via_r", "ground_c"])
    caps = {}
    for k, _n, nodes, _m, p in b.devices:
        if k == "C" and nodes[1] == "VSS" and nodes[0].split(".")[0] == "a":
            caps[nodes[0]] = caps.get(nodes[0], 0.0) + float(p["value"].rstrip("f"))
    wire = 200 * 0.34 * 0.029304 + 2 * 200 * 0.040002          # the wire alone, roughly
    far, near = caps["a"], max(c for n, c in caps.items() if n != "a")
    assert far == pytest.approx(wire / 2, rel=0.05) and near >= wire / 2 * 0.95


def test_a_resistive_poly_feed_delays_the_input(S):
    """200 um of 0.28 um poly between the input contact and the gates: 714 squares x 7.3 ohm =
    5.2 kohm in front of the gates. Only wire resistance changes between the two runs."""
    feed = {"pad": R("Poly2", -200.0, 2.21, 0.72, 2.59), "contact": R("Contact", -199.93, 2.29, -199.71, 2.51),
            "input": R("Metal1", -201.0, 2.23, -199.65, 2.57)}
    d = inverter(S, **feed)
    lab = next(o for o in S.lay(d).objects.values() if o["type"] == "label" and o["text"] == "a")
    S.layout_modify(d, lab["id"], {"x": -200.5})
    m = {"d": "trig v(a) val=1.65 rise=1 targ v(y) val=1.65 fall=1"}
    stim = {"a": {"bits": "01", "period_ns": 5}}
    with_r = S.simulate(d, stim, 10, source="layout", measures=m)["measures"]["d"]
    without = S.simulate(d, stim, 10, source="layout", measures=m,
                         parasitics=["via_r", "ground_c", "coupling_c", "junction_c"])["measures"]["d"]
    assert with_r - without > 20e-12, (with_r, without)


# ------------------------------------------- an infinite resistance from the extractor
class _Node:
    def __init__(self, i):
        self.i = i

    def object_id(self):
        return self.i


class _Element:
    def __init__(self, a, b, ohm):
        self._a, self._b, self.ohm = _Node(a), _Node(b), ohm

    def a(self):
        return self._a

    def b(self):
        return self._b

    def resistance(self):
        return self.ohm


class _Extracted:
    def __init__(self, *elements):
        self.elements = list(elements)

    def each_element(self):
        return iter(self.elements)


def _joined(*elements):
    import math
    from rhythmock import parasitic_resistance as PR
    from rhythmock.unionfind import UnionFind
    rn = _Extracted(*elements)
    join = UnionFind()
    PR._join_across_open_links(rn, [e for e in elements if math.isfinite(e.ohm)], join)
    return join


def test_an_infinite_resistance_beside_another_path_is_left_out():
    """Found 2026-12-06 in 27 test-battery runs: the extractor gave "inf" ohm where two of its
    pieces of a wire meet along an edge of zero width, and ngspice refused the netlist. A
    resistor that carries no current changes nothing: with another path, it is simply dropped."""
    j = _joined(_Element(1, 2, 0.5), _Element(2, 3, 0.5), _Element(1, 3, float("inf")))
    assert j.find(1) != j.find(3)


def test_an_infinite_resistance_that_is_the_only_link_joins_its_two_sides():
    """Where it was the only link, the shapes are still one piece (the net is one): the two
    parts are joined rather than one being left floating."""
    j = _joined(_Element(1, 2, 0.5), _Element(3, 4, 0.5), _Element(2, 3, float("inf")))
    assert j.find(2) == j.find(3) and j.find(1) != j.find(4)

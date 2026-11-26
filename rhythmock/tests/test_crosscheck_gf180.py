"""Cross-check of the hand-written GF180MCU technology file against the kit's own DRC deck.

technology/gf180mcu.tf was written from the deck (each rule names the deck rule it comes from).
Here the same shapes go to both checkers: for every case, the tech-file rule and the deck rule must
give the same verdict, and both must agree with the rule worked out by hand. A typo in the
transcription would show as a disagreement.

The deck's verdicts are recorded (tests/data/deck_recordings); RHYTHMOCK_DECK_MODE=record records
them again after a change to the deck or to the shapes here."""
import random
from pathlib import Path

import pytest

from rhythmock.drc import run_drc
from rhythmock.layout import Layout
from rhythmock.pdk import Pdk

KIT = Path(__file__).resolve().parents[2] / "USER-DATA" / "ProcessDesignKit" / "gf180mcu"
PITCH = 6.0          # each case in its own column


@pytest.fixture(scope="module")
def kit():
    return Pdk(KIT)


def R(layer, k, x1, y1, x2, y2):
    x0 = k * PITCH + 2.0
    return {"type": "rect", "layer": layer, "bbox": [round(x0 + x1, 4), round(2 + y1, 4), round(x0 + x2, 4), round(2 + y2, 4)]}


def verdicts(layout, tf_rule, deck_rule, n):
    """Per case column: (flagged by the tech-file rule(s), flagged by the deck rule)."""
    r = run_drc(layout, limit=100000)
    assert r["decks"][0]["available"], r["decks"]
    tf, deck = set(), set()
    tf_rules = {tf_rule} if isinstance(tf_rule, str) else set(tf_rule)
    for v in r["violations"]:
        col = int(((v["bbox"][0] + v["bbox"][2]) / 2 - 2.0 + PITCH / 2) // PITCH)
        if v["rule"] in tf_rules:
            tf.add(col)
        if v["rule"] == "GF180MCU:" + deck_rule:
            deck.add(col)
    return [(k in tf, k in deck) for k in range(n)]


def check(kit, tf_rule, deck_rule, cases, draw, expect):
    l = Layout(kit)
    for k, c in enumerate(cases):
        for shape in draw(k, c):
            l.add(shape)
    got = verdicts(l, tf_rule, deck_rule, len(cases))
    want = [expect(c) for c in cases]
    assert [a for a, _ in got] == want, (tf_rule, "tech file", got)
    assert [b for _, b in got] == want, (deck_rule, "deck", got)


METALS = [("Metal1", "M1", 0.23, 0.23, 0.1444), ("Metal2", "M2", 0.28, 0.28, 0.1444), ("Metal3", "M3", 0.28, 0.28, 0.1444)]


@pytest.mark.parametrize("layer, short, width, space, area", METALS)
def test_metal_width_spacing_area(kit, layer, short, width, space, area):
    step = 0.005                                            # the manufacturing grid
    ws = [width - 2 * step, width - step, width, width + step]
    check(kit, f"minWidth({layer})", f"{short}.1", ws,
          lambda k, w: [R(layer, k, 0, 0, w, 2.0)], lambda w: w < width - 1e-9)
    gaps = [space - 2 * step, space - step, space, space + step]
    check(kit, f"minSpacing({layer})", f"{short}.2a", gaps,
          lambda k, g: [R(layer, k, 0, 0, 0.5, 2.0), R(layer, k, 0.5 + g, 0, 1.0 + g, 2.0)], lambda g: g < space - 1e-9)
    sides = [0.36, 0.375, 0.38, 0.40]                       # squares: 0.1296, 0.1406, 0.1444, 0.16 um2
    check(kit, f"minArea({layer})", f"{short}.3", sides,
          lambda k, s: [R(layer, k, 0, 0, s, s)], lambda s: s * s < area - 1e-9)


@pytest.mark.parametrize("cut, short, below, above, size, space", [
    ("Via1", "V1", "Metal1", "Metal2", 0.26, 0.26), ("Via2", "V2", "Metal2", "Metal3", 0.26, 0.26)])
def test_via_size_spacing_and_enclosure(kit, cut, short, below, above, size, space):
    def via(k, x, s=size):
        return [R(cut, k, x, 0, x + s, s), R(below, k, x - 0.06, -0.06, x + s + 0.06, s + 0.06),
                R(above, k, x - 0.06, -0.06, x + s + 0.06, s + 0.06)]
    sizes = [0.25, 0.26, 0.27]                              # min and max are both 0.26: one deck rule, two here
    check(kit, (f"minWidth({cut})", f"maxWidth({cut})"), f"{short}.1", sizes, lambda k, s: via(k, 0, s),
          lambda s: abs(s - size) > 1e-9)
    gaps = [0.25, 0.255, 0.26, 0.27]
    check(kit, f"minSpacing({cut})", f"{short}.2a", gaps,
          lambda k, g: [R(cut, k, 0, 0, size, size), R(cut, k, size + g, 0, 2 * size + g, size),
                        R(below, k, -0.06, -0.06, 2 * size + g + 0.06, size + 0.06),
                        R(above, k, -0.06, -0.06, 2 * size + g + 0.06, size + 0.06)], lambda g: g < space - 1e-9)
    rule = "V1.4a" if cut == "Via1" else "V2.4a"
    encs = [0.0, 0.005, 0.01, 0.02]                         # the upper metal around the cut, all sides
    check(kit, f"minEnclosure({above},{cut})", rule, encs,
          lambda k, e: [R(cut, k, 0, 0, size, size), R(below, k, -0.06, -0.06, size + 0.06, size + 0.06),
                        R(above, k, -e, -e, size + e, size + e)], lambda e: e < 0.01 - 1e-9)


def test_contact_size_and_spacing(kit):
    def on_comp(k, x0, x1, n=1, gap=0.3):
        out = [R("COMP", k, -0.2, -0.2, x1 + 0.2 + (n - 1) * (x1 - x0 + gap), x1 - x0 + 0.2),
               R("Nplus", k, -0.4, -0.4, x1 + 0.4 + (n - 1) * (x1 - x0 + gap), x1 - x0 + 0.4)]
        for i in range(n):
            dx = i * (x1 - x0 + gap)
            out += [R("Contact", k, x0 + dx, 0, x1 + dx, x1 - x0), R("Metal1", k, x0 + dx - 0.06, -0.06, x1 + dx + 0.06, x1 - x0 + 0.06)]
        return out
    sizes = [0.21, 0.22, 0.23]
    check(kit, ("minWidth(Contact)", "maxWidth(Contact)"), "CO.1", sizes, lambda k, s: on_comp(k, 0, s),
          lambda s: abs(s - 0.22) > 1e-9)
    gaps = [0.24, 0.245, 0.25, 0.26]
    check(kit, "minSpacing(Contact)", "CO.2a", gaps, lambda k, g: on_comp(k, 0, 0.22, 2, g), lambda g: g < 0.25 - 1e-9)


def test_randomised_agreement(kit):
    """90 random Metal2 cases (fixed seed): two bars of random width, gap and length. Three verdicts
    per case must coincide: the rule worked out by hand, the tech file and the kit's deck."""
    rng = random.Random(180)
    l = Layout(kit)
    want_w, want_s = [], []
    n = 90
    for k in range(n):
        w1, w2 = (rng.choice([0.27, 0.275, 0.28, 0.285, 0.3]) for _ in range(2))
        gap = rng.choice([0.27, 0.275, 0.28, 0.29, 0.35])
        length = rng.choice([1.0, 2.0])
        l.add(R("Metal2", k, 0, 0, w1, length))
        l.add(R("Metal2", k, w1 + gap, 0, w1 + gap + w2, length))
        want_w.append(min(w1, w2) < 0.28 - 1e-9)
        want_s.append(gap < 0.28 - 1e-9)
    w = verdicts(l, "minWidth(Metal2)", "M2.1", n)
    s = verdicts(l, "minSpacing(Metal2)", "M2.2a", n)
    assert [a for a, _ in w] == want_w == [b for _, b in w]
    assert [a for a, _ in s] == want_s == [b for _, b in s]

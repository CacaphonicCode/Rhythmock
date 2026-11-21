"""Cross-check against an independent rule deck.

USER-DATA/ProcessDesignKit/freepdk45/design_rules/FreePDK45.lydrc was written by other people from the FreePDK45
design-rule manual and runs in the KLayout application.  Where it has a rule
that corresponds to a tech-file constraint kind, the same shapes are given to
both checkers and the verdicts are compared case by case.  The tech-file
side uses a copy of FreePDK45.tf with one extra constraint group that states
the deck's rules in Virtuoso constraint syntax.

The deck's verdicts are recorded in tests/data/deck_recordings/, so these
tests run without the KLayout application. With it, RHYTHMOCK_DECK_MODE=live
checks against the real deck, and =record records again (after a change to
the deck or to a test's shapes).
"""
import shutil

import pytest

from rhythmock.drc import run_drc
from rhythmock.layout import Layout
from rhythmock.pdk import Pdk


EQUIV_GROUP = """
 ( "deck_equiv" nil
   spacings(
    ( minWidth   "metal1" 0.065 )
    ( minSpacing "metal1" 0.065 )
    ( minWidth   "via1"   0.065 )
    ( minSpacing "via1"   0.075 )
    ( minWidth   "poly"   0.05 )
    ( minSpacing "contact" 0.075 )
   )
   orderedSpacings(
    ( minOppExtension      "metal1" "via1"  (0.0 0.035) )
    ( minOppExtension      "metal2" "via1"  (0.0 0.035) )
    ( minExtensionDistance "active" "poly"  0.07 )
   )
   spacingTables(
    ( minSpacing "metal1"
      (( "width" nil nil "length" nil nil ))
      ( (0.09 0.3) 0.09  (0.27 0.9) 0.27 )
    )
   )
   antennaModels(
    ( "default"
      antenna(
       ( areaRatio "metal1" 300.0 )
      )
    )
   )
 )
"""
PITCH = 5.0          # each case is drawn in its own 5 um column


@pytest.fixture(scope="module")
def xpdk(pdk, tmp_path_factory):
    d = tmp_path_factory.mktemp("xpdk")
    shutil.copytree(pdk.dir, d, dirs_exist_ok=True)              # the whole kit, in its folders
    tf = (d / "technology" / "FreePDK45.tf").read_text()
    k = tf.index("constraintGroups(") + len("constraintGroups(")
    (d / "technology" / "FreePDK45.tf").write_text(tf[:k] + EQUIV_GROUP + tf[k:])
    toml = (d / "pdk.toml").read_text().replace('drc_groups = ["foundry"]', 'drc_groups = ["deck_equiv"]')
    (d / "pdk.toml").write_text(toml)
    return Pdk(d)


def verdicts(layout, tf_rule, deck_rule, n_cases):
    """Per case column: (flagged by the tech-file rule, flagged by the deck rule)."""
    r = run_drc(layout, limit=10000)
    assert r["decks"][0]["available"], r["decks"]
    tf, deck = set(), set()
    for v in r["violations"]:
        col = int((v["bbox"][0] + v["bbox"][2]) / 2 // PITCH)
        if v["rule"] == tf_rule:
            tf.add(col)
        if v["rule"] == "FreePDK45:" + deck_rule:
            deck.add(col)
    return [(k in tf, k in deck) for k in range(n_cases)]


def R(layer, k, x1, y1, x2, y2):
    x0 = k * PITCH + 1.0
    return {"type": "rect", "layer": layer, "bbox": [x0 + x1, 1 + y1, x0 + x2, 1 + y2]}


def test_width_and_spacing(xpdk):
    l = Layout(xpdk)
    cases = [  # narrow metal1 bars (so the wide-metal table stays out of it): (width, gap to a second bar or None)
        (0.065, None), (0.060, None), (0.07, 0.065), (0.07, 0.060), (0.08, 0.064)]
    for k, (w, gap) in enumerate(cases):
        l.add(R("metal1", k, 0, 0, w, 1))
        if gap is not None:
            l.add(R("metal1", k, w + gap, 0, w + gap + 0.07, 1))
    assert [v[0] for v in verdicts(l, "minWidth(metal1)", "METAL1.1", 5)] == [False, True, False, False, False]
    for tf_rule, deck_rule in (("minWidth(metal1)", "METAL1.1"), ("minSpacing(metal1)", "METAL1.2")):
        got = verdicts(l, tf_rule, deck_rule, 5)
        assert all(a == b for a, b in got), (tf_rule, got)


def test_two_sided_via_enclosure(xpdk):
    """minOppExtension (0 0.035) against the deck's 'enclosure on two opposite sides'."""
    c = 0.065
    cases = [  # metal1 enclosure of a via1 cut: (left, right, bottom, top)
        (0.1, 0.1, 0.1, 0.1),          # generous
        (0.035, 0.035, 0.0, 0.0),      # two opposite sides (left/right)
        (0.0, 0.0, 0.035, 0.035),      # two opposite sides (bottom/top)
        (0.035, 0.0, 0.0, 0.0),        # one side only
        (0.0, 0.0, 0.0, 0.0),          # none
        (0.035, 0.0, 0.035, 0.0),      # two adjacent sides
        (0.02, 0.02, 0.02, 0.02),      # too little all round
        (0.035, 0.03, 0.0, 0.0),       # one of the two opposite sides short
    ]
    l = Layout(xpdk)
    for k, (el, er, eb, et) in enumerate(cases):
        l.add(R("via1", k, 0, 0, c, c))
        l.add(R("metal1", k, -el, -eb, c + er, c + et))
        l.add(R("metal2", k, -0.1, -0.1, c + 0.1, c + 0.1))
    got = verdicts(l, "minOppExtension(metal1,via1)", "METAL1.4", len(cases))
    assert [a for a, _ in got] == [False, False, False, True, True, True, True, True]
    assert all(a == b for a, b in got), got


def test_extension_past_gate(xpdk):
    """minExtensionDistance(active, poly) against the deck's 'enclosure of active around gate'."""
    l = Layout(xpdk)
    for k, ext in enumerate((0.07, 0.10, 0.069, 0.03)):
        l.add(R("poly", k, 0, -0.1, 0.05, 0.3))                       # vertical gate
        l.add(R("active", k, -ext, 0, 0.05 + ext, 0.2))               # source/drain extension = ext
    got = verdicts(l, "minExtensionDistance(active,poly)", "POLY.4", 4)
    assert [a for a, _ in got] == [False, False, True, True]
    assert all(a == b for a, b in got), got


def test_wide_metal_spacing_table(xpdk):
    """Width/length spacing table against the deck's wide-metal rule (METAL1.5: wider than 90 nm
    and longer than 300 nm needs 90 nm)."""
    l = Layout(xpdk)
    cases = [  # (width of bar A, width of bar B, gap, length)
        (0.2, 0.2, 0.085, 1.0),        # both wide and long, too close
        (0.2, 0.2, 0.095, 1.0),        # both wide and long, enough (at exactly 0.090 the deck flags it:
                                       # its width classification grows shapes by half a database unit)
        (0.2, 0.2, 0.085, 0.2),        # wide but short: table row does not apply
        (0.07, 0.07, 0.085, 1.0),      # both narrow
    ]
    for k, (wa, wb, gap, length) in enumerate(cases):
        l.add(R("metal1", k, 0, 0, wa, length))
        l.add(R("metal1", k, wa + gap, 0, wa + gap + wb, length))
    got = verdicts(l, "minSpacing(metal1)", "METAL1.5", 4)
    assert [a for a, _ in got] == [True, False, False, False]
    assert all(a == b for a, b in got), got
    # Known difference in meaning, kept visible: a wide bar next to a NARROW wire.
    # The tech-file table (like LEF) looks at the width of one shape; the deck needs both wide.
    l = Layout(xpdk)
    l.add(R("metal1", 0, 0, 0, 0.2, 1.0))
    l.add(R("metal1", 0, 0.285, 0, 0.355, 1.0))
    assert verdicts(l, "minSpacing(metal1)", "METAL1.5", 1) == [(True, False)]


def test_antenna_ratio(xpdk):
    """antennaModels areaRatio 300 on metal1 against the deck's METAL1_ANTENNA 300:1.
    One inverter cell with a metal1 plate on its input pin; both checks then see the
    same single-layer connection."""
    def verdict(plate_um2):
        l = Layout(xpdk)
        l.add({"type": "inst", "name": "u", "master": "INV_X1", "x": 10, "y": 10})
        pin = l.instance_pins(l.instance("u"))["A"][0]
        x, y = pin["anchor"]
        side = plate_um2 ** 0.5
        l.add({"type": "rect", "layer": "metal1", "bbox": [x - 0.035, y, x + 0.035, y + 3.0]})   # riser out of the cell
        l.add({"type": "rect", "layer": "metal1", "bbox": [x - side, y + 3.0, x, y + 3.0 + side]})
        r = run_drc(l, limit=1000)
        s = r["summary"]
        return bool(s.get("antennaModel(default)")), bool(s.get("FreePDK45:METAL1_ANTENNA"))
    # INV_X1 gate area is (0.415 + 0.63) x 0.05 = 0.05225 um2, so ratio 300 is about 15.7 um2 of metal1
    assert verdict(9.0) == (False, False)
    assert verdict(25.0) == (True, True)


def test_randomised_agreement(xpdk):
    """120 random cases (fixed seed): width, spacing and two-sided via enclosure.
    Three verdicts per case must coincide: the rule worked out by hand, the tech-file
    check, and the independent deck."""
    import random
    rng = random.Random(45)
    l = Layout(xpdk)
    n_ws, n_via = 60, 60
    expect_w, expect_s, expect_e = [], [], []
    for k in range(n_ws):                               # two narrow metal1 bars
        w1, w2 = (rng.choice([0.055, 0.06, 0.065, 0.07, 0.08]) for _ in range(2))
        gap = rng.choice([0.05, 0.06, 0.0625, 0.065, 0.07, 0.085])
        length = rng.choice([0.2, 0.5, 1.0])
        l.add(R("metal1", k, 0, 0, w1, length))
        l.add(R("metal1", k, w1 + gap, 0, w1 + gap + w2, length))
        expect_w.append(min(w1, w2) < 0.065)
        expect_s.append(gap < 0.065)
    c = 0.065
    for k in range(n_ws, n_ws + n_via):                 # a via1 cut with random metal1 enclosure per side
        el, er, eb, et = (rng.choice([0.0, 0.02, 0.035, 0.05]) for _ in range(4))
        l.add(R("via1", k, 0, 0, c, c))
        l.add(R("metal1", k, -el, -eb, c + er, c + et))
        l.add(R("metal2", k, -0.1, -0.1, c + 0.1, c + 0.1))
        expect_e.append(not ((el >= 0.035 and er >= 0.035) or (eb >= 0.035 and et >= 0.035)))
    n = n_ws + n_via
    for tf_rule, deck_rule, expect, cols in (
            ("minWidth(metal1)", "METAL1.1", expect_w, range(n_ws)),
            ("minSpacing(metal1)", "METAL1.2", expect_s, range(n_ws)),
            ("minOppExtension(metal1,via1)", "METAL1.4", expect_e, range(n_ws, n))):
        got = verdicts(l, tf_rule, deck_rule, n)
        wrong_tf = [k for k, e in zip(cols, expect) if got[k][0] != e]
        wrong_deck = [k for k, e in zip(cols, expect) if got[k][1] != e]
        assert not wrong_tf, (tf_rule, "tech-file check differs from the rule", wrong_tf[:5])
        assert not wrong_deck, (deck_rule, "deck differs from the rule", wrong_deck[:5])
    assert 10 < sum(expect_w) < 50 and 10 < sum(expect_s) < 50 and 10 < sum(expect_e) < 55   # a real mix

"""Tools for bringing up a real kit: `rhythmock doctor`, `via-cells`, `compare` (docs/BACKLOG.md part A).

The Calibre results files used here are written by the test itself in the published
ASCII format; no file from Calibre has been seen (see compare.py).
"""
import json
import shutil
import subprocess
import sys

import pytest

from rhythmock import compare, doctor
from rhythmock.api import Session


def test_doctor_open_kit_is_ready_and_names_the_missing_vias():
    r = doctor.check("../USER-DATA/ProcessDesignKit/freepdk45")
    assert r["n_fail"] == 0, doctor.render(r)
    by_area = {f["area"]: f for f in r["findings"] if f["level"] == "OK"}
    assert "134 LEF macros, 134 with GDS layout" in by_area["library"]["what"]
    assert "0 design violations" in by_area["smoke"]["what"]
    vias = next(f for f in r["findings"] if f["area"] == "vias" and f["level"] == "WARN")
    assert "14 custom vias" in vias["what"] and "via-cells" in vias["do"]
    assert "flow examples/mux2.v" in r["next"]


def test_doctor_explains_a_broken_and_an_incomplete_kit(tmp_path):
    r = doctor.check(tmp_path / "nothing_here")
    assert r["n_fail"] == 1 and "does not load" in r["findings"][0]["what"] and "PDK_GUIDE" in r["findings"][0]["do"]
    r = doctor.check("tests/data/minipdk")                    # tech file only: usable for rule tests, not for flows
    text = doctor.render(r)
    assert "'minNumCut': 1" in text and "tests/test_drc.py" in text       # unsupported kind, and where to add it
    assert "[FAIL] routing" in text and "no LEF macros" in text
    kit = tmp_path / "kit"                                    # a config that names a constraint group that is not there
    shutil.copytree("tests/data/minipdk", kit)
    (kit / "pdk.toml").write_text((kit / "pdk.toml").read_text().replace('"foundry"', '"sign_off"', 1))
    assert "does not have: ['sign_off']" in doctor.render(doctor.check(kit))


def test_via_cells_writes_the_export_kit_and_is_empty_once_the_gds_is_there(tmp_path):
    r = doctor.via_cells("../USER-DATA/ProcessDesignKit/freepdk45", tmp_path / "out")
    assert len(r["without_geometry"]) == 14 and r["without_geometry"][0] == {
        "via": "M2_M1_via", "lib": "NCSU_TechLib_FreePDK45", "cell": "M2_M1_via", "view": "via",
        "layer1": "metal1", "layer2": "metal2"}
    il = (tmp_path / "out" / "via_cells.il").read_text()
    assert 'list("M2_M1_via" "M3_M2_via"' in il and "dbCreateVia" in il and il.count("(") == il.count(")")
    assert "| M2_M1_via | NCSU_TechLib_FreePDK45 |" in (tmp_path / "out" / "README_via_cells.md").read_text()
    # the other half: a GDS with a cell of that name makes the via placeable (what the owner brings back)
    import klayout.db as kdb
    kit = tmp_path / "kit"
    shutil.copytree("tests/data/minipdk", kit)
    todo = doctor.via_cells(kit)["without_geometry"]
    assert [(m["via"], m["cell"]) for m in todo] == [("M1_M2_ring", "ringVia")]   # the GDS cell carries the CELL name
    from rhythmock.pdk import Pdk
    pdk = Pdk(kit)
    lay = kdb.Layout()
    lay.dbu = pdk.dbu
    cell = lay.create_cell(todo[0]["cell"])
    for layer in ("M1", "V1", "M2"):
        g, dt = pdk.gds_of(layer)
        cell.shapes(lay.layer(g, dt)).insert(kdb.Box(-100, -100, 100, 100))
    lay.write(str(kit / "via_cells.gds"))
    cfg = (kit / "pdk.toml").read_text()
    assert "gds" not in cfg
    (kit / "pdk.toml").write_text(cfg.replace("[files]", '[files]\ngds = ["via_cells.gds"]', 1))
    assert doctor.via_cells(kit)["without_geometry"] == []


def _calibre_file(path, top, precision, checks):
    """checks: [(rule, text, [("p"|"e", [(x, y), ...] in microns)])] -> ASCII results database."""
    out = [f"{top} {precision}"]
    for rule, text, results in checks:
        out += [rule, f"{len(results)} {len(results)} 2 Nov 15 12:00:00 2026", "Rule File Pathname: /somewhere/deck", text]
        for n, (kind, pts) in enumerate(results, 1):
            q = [(round(x * precision), round(y * precision)) for x, y in pts]
            if kind == "p":
                out += [f"p {n} {len(q)}"] + [f"{x} {y}" for x, y in q]
            else:
                out += [f"e {n} {len(q) // 2}"] + [f"{q[k][0]} {q[k][1]} {q[k + 1][0]} {q[k + 1][1]}" for k in range(0, len(q), 2)]
    path.write_text("\n".join(out) + "\n")


def test_parse_calibre_results_and_lvs_report(tmp_path):
    f = tmp_path / "x.drc.results"
    _calibre_file(f, "inv", 2000, [
        ("M1.S.1", "M1 spacing < 0.065", [("e", [(0.1, 0.2), (0.1, 0.5), (0.15, 0.2), (0.15, 0.5)])]),
        ("M1.W.1", "M1 width < 0.065", [("p", [(1, 1), (1.05, 1), (1.05, 2), (1, 2)]), ("p", [(3, 3), (3.05, 3), (3.05, 4), (3, 4)])]),
        ("EMPTY.RULE", "nothing found", [])])
    r = compare.parse_calibre_results(f)
    assert r["top"] == "inv" and r["precision"] == 2000 and r["rules"]["EMPTY.RULE"]["count"] == 0
    assert r["rules"]["M1.S.1"]["text"][-1] == "M1 spacing < 0.065"
    assert [(m["rule"], m["kind"], m["bbox"]) for m in r["markers"]] == [
        ("M1.S.1", "edges", [0.1, 0.2, 0.15, 0.5]), ("M1.W.1", "polygon", [1.0, 1.0, 1.05, 2.0]),
        ("M1.W.1", "polygon", [3.0, 3.0, 3.05, 4.0])]
    # property lines and a cell-space line between the header and the coordinates are tolerated
    f.write_text("top 1000\nR1\n1 1 1 Nov 15 2026\nsome text\np 1 4\nCN sub c 1 0 0 1 5000 0\nprop 1.5\n0 0\n100 0\n100 100\n0 100\n")
    r = compare.parse_calibre_results(f)
    assert r["markers"][0]["bbox"] == [5.0, 0.0, 5.1, 0.1] and r["cell_space"] == 1
    f.write_text("this is a summary report, not a database\n")
    with pytest.raises(compare.CompareError, match="ASCII"):
        compare.parse_calibre_results(f)
    rep = tmp_path / "lvs.rep"
    rep.write_text("  #   INCORRECT   #\n")
    assert compare.parse_lvs_report(rep) == {"correct": False}
    rep.write_text("  #   CORRECT   #  \n")
    assert compare.parse_lvs_report(rep) == {"correct": True}


def test_compare_finds_agreement_misses_and_false_alarms(tmp_path):
    """A layout with three defects. 'Calibre' reports two of them plus one rhythmock does not know."""
    S = Session("../USER-DATA/ProcessDesignKit/freepdk45", tmp_path / "ws")
    S.layout_add_shapes("ref", [
        {"type": "rect", "layer": "metal1", "bbox": [0, 0, 0.04, 1]},                    # too narrow
        {"type": "rect", "layer": "metal1", "bbox": [1, 0, 1.2, 1]}, {"type": "rect", "layer": "metal1", "bbox": [1.23, 0, 1.43, 1]},   # too close
        {"type": "rect", "layer": "metal2", "bbox": [3, 0, 3.04, 1]}])                   # too narrow, 'Calibre' silent
    gds = S.export_gds("ref", str(tmp_path / "ref.gds"))["path"]
    cal = tmp_path / "ref.drc.results"
    _calibre_file(cal, "ref", 2000, [
        ("M1.W", "metal1 width", [("e", [(0, 0), (0, 1), (0.04, 0), (0.04, 1)])]),
        ("M1.S", "metal1 spacing", [("e", [(1.2, 0), (1.2, 1), (1.23, 0), (1.23, 1)])]),
        ("LUP.1", "a rule only the deck has", [("p", [(5, 5), (5.2, 5), (5.2, 5.2), (5, 5.2)])])])
    r = compare.compare(S, gds, str(cal))
    d = r["drc"]
    assert not d["agree"] and d["n_matched"] == 2
    assert "minWidth(metal1)" in d["rule_pairs"]["M1.W"] and "minSpacing(metal1)" in d["rule_pairs"]["M1.S"]
    assert list(d["theirs_only"]) == ["LUP.1"]                                    # rhythmock misses this
    assert "minWidth(metal2)" in d["ours_only"]                                   # 'Calibre' did not report this
    text = compare.render(r)
    assert "**DRC: DIFFER**" in text and "| LUP.1 | 1 | a rule only the deck has" in text
    # the command line gives the same report and exit status 1 for 'differ'
    p = subprocess.run([sys.executable, "-m", "rhythmock.cli", "--workspace", str(tmp_path / "ws2"), "compare",
                        "--gds", gds, "--calibre", str(cal), "--json"], capture_output=True, text=True)
    assert p.returncode == 1 and json.loads(p.stdout)["drc"]["n_matched"] == 2
    # full agreement
    _calibre_file(cal, "ref", 2000, [
        ("M1.W", "metal1 width", [("e", [(0, 0), (0, 1), (0.04, 0), (0.04, 1)])]),
        ("M1.S", "metal1 spacing", [("e", [(1.2, 0), (1.2, 1), (1.23, 0), (1.23, 1)])]),
        ("M2.W", "metal2 width", [("e", [(3, 0), (3, 1), (3.04, 0), (3.04, 1)])])])
    assert compare.compare(S, gds, str(cal), design="again")["drc"]["agree"]

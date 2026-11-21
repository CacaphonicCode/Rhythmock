"""The whole design flow from the web UI alone, in a real browser, starting from
an empty workspace: Verilog -> schematic -> layout -> DRC -> LVS -> SPICE.

Needs Playwright with a browser (see test_ui_browser.py); the simulation part
also needs ngspice. Set RHYTHMOCK_SCREENSHOTS=<folder> to keep screenshots.
"""
import os
import shutil
from pathlib import Path

import pytest

from rhythmock.api import Session

pw = pytest.importorskip("playwright.sync_api")
from test_ui_browser import _browser  # noqa: E402

@pytest.fixture(autouse=True)
def _no_rule_deck(monkeypatch):
    # This file is about the web UI, not the rule deck. The page re-checks DRC after
    # every edit; without the deck those checks need no KLayout application and no
    # recorded verdicts (rhythmock/deck.py, "recorded results").
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")


MUX = "module mux2(input a, input b, input s, output y);\n  assign y = s ? b : a;\nendmodule\n"


def test_whole_flow_from_an_empty_workspace(pdk, tmp_path):
    from rhythmock.ui import serve
    httpd = serve(Session(pdk, tmp_path), port=0, block=False)
    url = f"http://127.0.0.1:{httpd.server_address[1]}"
    shots = os.environ.get("RHYTHMOCK_SCREENSHOTS")
    snap = (lambda page, name: page.screenshot(path=str(Path(shots) / f"{name}.png"), full_page=True)) if shots \
        else (lambda page, name: None)
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            # an empty workspace points to the first step instead of elsewhere
            page.wait_for_function("document.getElementById('hint').textContent.includes('New design')")
            assert "no agent attached" in page.inner_text("#agent")
            snap(page, "1-empty")

            # 1. new design from typed Verilog; the top module is taken from the text
            page.fill("#ndname", "m")
            page.fill("#ndtext", MUX)
            page.click("#ndcreate")
            page.wait_for_function("document.getElementById('msg').textContent.startsWith('created')")
            assert "MUX2_X1" in page.inner_text("#msg")
            # 2. the schematic is shown (also in the big picture while there is no layout)
            page.wait_for_selector("#schbox img")
            page.wait_for_function("document.getElementById('img').src.includes('schematic.svg')")
            snap(page, "2-schematic")

            # 3. layout with the helpers (the right-hand panel has a tab per step)
            page.click("#tabs [data-tab=layout]")
            for b in ("Auto place", "Power straps", "Auto route"):
                page.click(f"button:has-text('{b}')")
                page.wait_for_timeout(300)
            page.wait_for_function("document.getElementById('done').textContent.includes('done')", timeout=60000)
            # 4. checks
            page.click("#tabs [data-tab=check]")
            page.click("#bdrc")
            page.wait_for_function("document.getElementById('chkout').textContent.includes('clean')")
            page.select_option("#lvslevel", "transistor")
            page.click("#blvs")
            page.wait_for_function("document.getElementById('chkout').textContent.includes('match')", timeout=60000)
            assert "transistor level" in page.inner_text("#chkout")
            page.locator("#chkout").scroll_into_view_if_needed()
            snap(page, "3-layout-checked")

            # 5. SPICE
            page.click("#tabs [data-tab=sim]")
            page.click("#bnet")
            page.wait_for_function("document.getElementById('simout').textContent.includes('devices')")
            if shutil.which("ngspice"):
                page.check("#simboth")
                page.click("#blogic")
                page.wait_for_selector("#simout table", timeout=120000)
                assert page.locator("#simout table tr").count() == 9          # header + 2^3 input combinations
                page.fill("#siminputs", '{"a": 0, "b": 1, "s": {"clock": {"period_ns": 2}}}')
                page.fill("#simstop", "6")
                page.click("#btran")
                page.wait_for_selector("#simout svg polyline", state="attached", timeout=120000)   # a constant signal is a flat line
                assert "average supply power" in page.inner_text("#simout")
            if shutil.which("iverilog"):              # the design's own Verilog, with a testbench
                page.fill("#vtb", 'module tb; reg a=0, b=1, s=1; wire y; mux2 dut(.a(a), .b(b), .s(s), .y(y));\n'
                                  'initial begin #1 $display("y=%b", y); $finish; end endmodule')
                page.click("#bvsim")
                page.wait_for_function("document.getElementById('vout').innerText.includes('finished')", timeout=60000)
                assert "y=1" in page.inner_text("#vout")
                page.locator("#simout").scroll_into_view_if_needed()
                snap(page, "4-simulated")
            assert errors == []
            browser.close()
    finally:
        httpd.shutdown()
    # everything above went through the tools and is in the activity log, marked as from the UI
    act = Session(pdk, tmp_path).activity("m", limit=100)
    tools = {r["tool"] for r in act["recent"]}
    assert {"synthesize", "auto_place", "auto_route", "run_drc", "run_lvs", "spice_netlist"} <= tools
    assert {r["source"] for r in act["recent"]} == {"ui"}


def test_new_design_from_a_file_and_an_empty_one(pdk, tmp_path):
    from rhythmock.ui import serve
    httpd = serve(Session(pdk, tmp_path), port=0, block=False)
    url = f"http://127.0.0.1:{httpd.server_address[1]}"
    example = Path(__file__).resolve().parents[1] / "examples" / "counter4.v"
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("document.getElementById('hint').textContent.includes('New design')")
            page.fill("#ndname", "c")
            page.select_option("#ndsrc", "vfile")
            assert page.is_hidden("#ndtext") and page.is_visible("#ndpath")
            page.fill("#ndpath", str(example))
            page.fill("#ndtop", "counter4")
            page.click("#ndcreate")
            page.wait_for_function("document.getElementById('msg').textContent.startsWith('created')", timeout=60000)
            assert "DFF_X1" in page.inner_text("#msg")
            page.fill("#ndname", "hand")
            page.select_option("#ndsrc", "empty")
            assert page.is_hidden("#ndpath") and page.is_hidden("#ndtop")
            page.click("#ndcreate")
            page.wait_for_function("document.getElementById('msg').textContent.startsWith('created \"hand\"')")
            assert page.input_value("#design") == "hand"
            assert errors == []
            browser.close()
    finally:
        httpd.shutdown()
    assert Session(pdk, tmp_path).list_designs()["designs"] == ["c", "hand"]

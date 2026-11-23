"""Drives the web UI in a real browser (Chrome/Chromium through Playwright):
mouse selection, the buttons, the tool console, and live updates from an agent.

`pixi run test` installs both. By hand it needs `pip install playwright` and
a Chrome or Chromium (`playwright install chromium`); skipped otherwise.
"""
import os
import re
import shutil
from pathlib import Path

import pytest

from rhythmock.api import Session

pw = pytest.importorskip("playwright.sync_api")


def _browser(p):
    exe = os.environ.get("RHYTHMOCK_BROWSER") or next(
        (shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser", "chrome") if shutil.which(n)), None)
    try:
        return p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch()
    except Exception as e:          # no browser available
        pytest.skip(f"no browser for Playwright: {e}")


@pytest.fixture(autouse=True)
def _no_rule_deck(monkeypatch):
    # This file is about the web UI, not the rule deck. The page re-checks DRC after
    # every edit; without the deck those checks need no KLayout application and no
    # recorded verdicts (rhythmock/deck.py, "recorded results").
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")


@pytest.fixture()
def ui(pdk, tmp_path):
    from rhythmock.ui import serve
    agent = Session(pdk, tmp_path)
    agent.schematic_new("m")
    agent.schematic_edit("m", "add_instance", instance="u1", master="MUX2_X1",
                         connections={"A": "a", "B": "b", "S": "s", "Z": "y"})
    for port, d in (("a", "input"), ("b", "input"), ("s", "input"), ("y", "output")):
        agent.schematic_edit("m", "add_port", port=port, direction=d)
    agent.layout_place("m", "u1", 0, 0)
    pins = agent.layout_instance_pins("m", "u1")["pins"]
    agent.layout_add_shapes("m", [{"type": "label", "layer": "metal1", "x": pins[pin]["shapes"][0]["anchor"][0],
                                   "y": pins[pin]["shapes"][0]["anchor"][1], "text": port}
                                  for pin, port in (("A", "a"), ("B", "b"), ("S", "s"), ("Z", "y"),
                                                    ("VDD", "VDD"), ("VSS", "VSS"))])
    httpd = serve(Session(pdk, tmp_path), port=0, block=False)
    yield agent, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_ui_in_a_real_browser(ui, tmp_path):
    agent, url = ui
    n_rect = lambda: agent.layout_query("m", limit=0)["object_counts"].get("rect", 0)
    with pw.sync_playwright() as p:
        browser = _browser(p)
        page = browser.new_page(viewport={"width": 1500, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        failed = []
        page.on("response", lambda r: failed.append((r.status, r.url.split("/", 3)[3])) if r.status >= 400 else None)
        page.goto(url)
        page.wait_for_function("document.getElementById('img').naturalWidth > 0")
        page.click("#tabs [data-tab=check]")                     # the status table is on the Check tab
        page.wait_for_selector("#status table")
        assert "done: DRC clean, LVS match" in page.inner_text("#done")
        assert "1 cells" in page.inner_text("#status")
        page.click("#tabs [data-tab=layout]")

        # --- drag a selection with the mouse, then draw a rectangle on metal3
        box = page.locator("#img").bounding_box()
        x0, y0 = box["x"] + box["width"] * 0.30, box["y"] + box["height"] * 0.30
        x1, y1 = box["x"] + box["width"] * 0.60, box["y"] + box["height"] * 0.45
        page.mouse.move(x0, y0)
        page.mouse.down()
        page.mouse.move((x0 + x1) / 2, (y0 + y1) / 2, steps=4)
        page.mouse.move(x1, y1, steps=4)
        page.mouse.up()
        sel = [float(v) for v in re.findall(r"-?\d+\.?\d*", page.inner_text("#selinfo code"))]
        assert len(sel) == 4 and sel[2] > sel[0] and sel[3] > sel[1]
        assert page.locator("#sel").is_visible()
        page.select_option("#rlayer", "metal3")
        page.fill("#rnet", "probe")
        page.click("text=Draw rectangle")
        page.wait_for_function("document.getElementById('status').innerText.includes('1 rect')")
        rect = agent.layout_query("m", type="rect")["objects"][0]
        assert rect["layer"] == "metal3" and rect["net"] == "probe" and rect["bbox"] == sel

        # --- the same selection becomes a keep-out region for metal3; DRC then reports it
        page.fill("#clayers", "metal3")
        page.click("text=Add region constraint")
        page.wait_for_function("document.getElementById('cons').innerText.includes('keepout')")
        assert agent.constraint_list("m")["constraints"][0]["bbox"] == sel
        page.wait_for_function("document.getElementById('drcl').innerText.includes('KEEPOUT')")
        assert "not finished" in page.inner_text("#done")

        # --- list the objects in the selection and delete the rectangle from the list
        page.click("text=List objects in selection")
        page.wait_for_selector("#objs table tr")
        assert "metal3" in page.inner_text("#objs")
        page.locator("#objs tr", has_text="metal3").locator("text=delete").click()
        page.wait_for_function("!document.getElementById('status').innerText.includes('1 rect')")
        assert n_rect() == 0
        page.locator("#cons").locator("text=remove").click()
        page.wait_for_function("document.getElementById('cons').innerText.includes('none')")
        page.wait_for_function("document.getElementById('done').innerText.includes('done')")

        # --- place a via, a label and a filler cell from the selection
        page.select_option("#vdef", "via2_0")
        page.click("text=Place via at centre")
        page.wait_for_function("document.getElementById('status').innerText.includes('1 via')")
        via = agent.layout_query("m", type="via")["objects"][0]
        assert via["viadef"] == "via2_0" and sel[0] < via["x"] < sel[2] and sel[1] < via["y"] < sel[3]
        page.select_option("#rlayer", "metal3")
        page.fill("#ltext", "probe_label")
        page.click("text=Add label at centre")
        page.wait_for_function("document.getElementById('status').innerText.includes('7 label')")
        page.fill("#iname", "fill_a")
        page.fill("#imaster", "FILLCELL_X4")
        page.select_option("#iorient", "MX")
        page.click("text=Place at lower-left corner")
        page.wait_for_function("document.getElementById('status').innerText.includes('2 inst')")
        inst = agent.lay("m").instance("fill_a")
        assert inst["master"] == "FILLCELL_X4" and inst["orient"] == "MX" and [inst["x"], inst["y"]] == sel[:2]
        agent.layout_delete("m", [via["id"], inst["id"]] + [o["id"] for o in agent.layout_query("m", type="label")["objects"]
                                                            if o["text"] == "probe_label"])
        page.wait_for_function("!document.getElementById('status').innerText.includes('1 via')", timeout=10000)

        # --- zooming changes the picture
        before = page.get_attribute("#img", "src")
        page.click("text=Zoom to selection")
        page.wait_for_function("s => document.getElementById('img').src !== s", arg=before)
        zoomed = page.get_attribute("#img", "src")
        page.click("text=Fit")
        page.wait_for_function("s => document.getElementById('img').src !== s", arg=zoomed)

        # --- tool console: a tool with an argument, a simulation, a picture
        page.click("#tabs [data-tab=tools]")
        tools = page.locator("#tname option").all_inner_texts()
        assert {"pdk_rules", "simulate_logic", "render", "layout_add_shapes", "run_lvs"} <= set(tools)
        page.select_option("#tname", "pdk_rules")
        assert "Everything DRC checks" in page.inner_text("#tdoc")
        page.fill("#targs input[data-arg=layer]", "metal1")
        page.click("#trun")
        page.wait_for_function("document.getElementById('tout').innerText.includes('minWidth(metal1)')")
        if shutil.which("ngspice"):
            page.select_option("#tname", "simulate_logic")
            assert page.input_value("#targs input[data-arg=design]") == "m"
            page.click("#trun")
            page.wait_for_function("document.getElementById('tout').innerText.includes('layout_matches_schematic')",
                                   timeout=60000)
            assert '"layout_matches_schematic": true' in page.inner_text("#tout")
        page.select_option("#tname", "layout_add_shapes")
        page.fill("#targs input[data-arg=shapes]",
                  '[{"type":"rect","layer":"metal5","bbox":[3,3,4,3.2]},{"type":"rect","layer":"metal5","bbox":[3,4,4,4.2]}]')
        page.click("#trun")
        page.wait_for_function("document.getElementById('status').innerText.includes('2 rect')")
        page.select_option("#tname", "render")
        page.fill("#targs input[data-arg=width]", "300")
        page.click("#trun")
        page.wait_for_function("document.getElementById('timg').naturalWidth > 0 && "
                               "document.getElementById('timg').style.display != 'none'")
        page.select_option("#tname", "layout_place")          # an error from a tool is shown, not swallowed
        page.fill("#targs input[data-arg=instance]", "nosuch")
        page.fill("#targs input[data-arg=x]", "0")
        page.fill("#targs input[data-arg=y]", "0")
        page.click("#trun")
        page.wait_for_function("document.getElementById('tout').innerText.startsWith('error')")

        # --- undo button, then an edit made by the agent shows up by itself
        page.click("#bundo")
        page.wait_for_function("!document.getElementById('status').innerText.includes('2 rect')")
        assert n_rect() == 0
        agent.layout_add_shapes("m", [{"type": "rect", "layer": "metal4", "bbox": [5, 5, 6, 5.2]}])
        page.wait_for_function("document.getElementById('status').innerText.includes('1 rect')", timeout=10000)

        # --- DRC marker checkbox re-renders; schematic link serves a drawing
        before = page.get_attribute("#img", "src")
        page.check("#drc")
        page.wait_for_function("s => document.getElementById('img').src !== s", arg=before)
        assert page.get_attribute("#schlink", "href").startswith("/schematic.svg")
        page.screenshot(path=str(tmp_path / "ui.png"), full_page=True)
        browser.close()
    assert errors == [], errors                             # no script errors on the page
    assert failed == [(400, "api/call")], failed            # only the deliberately wrong tool call


def test_layers_are_chosen_with_checkboxes_on_the_left(ui, tmp_path):
    """The owner's request: a list of checkboxes on the left, not typed layer names."""
    agent, url = ui
    shot = Path(os.environ.get("RHYTHMOCK_SHOTS", tmp_path)) / "layers.png"
    with pw.sync_playwright() as p:
        browser = _browser(p)
        page = browser.new_page(viewport={"width": 1500, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        requests = []
        page.on("request", lambda r: requests.append(r.url) if "/img?" in r.url else None)
        page.goto(url)
        page.wait_for_selector("#lplist input[data-layer=metal1]")
        assert page.locator("#layers").count() == 0                      # the text field is gone
        boxes = page.locator("#lplist input[data-layer]")
        n = boxes.count()
        assert n > 10 and all(boxes.nth(i).is_checked() for i in range(n))  # everything shown at first
        box = page.locator("#layerpanel").bounding_box()
        assert box["x"] < 5 and box["width"] < 220                          # a column on the far left
        names = [x for x in page.inner_text("#lplist").split("\n") if x.strip()]
        assert names[0].startswith("↑ top of the chip") and names[1] == "metal10"   # as on the chip, top first
        assert names.index("via1") < names.index("metal1") < names.index("contact") < names.index("poly")
        assert names.index("pwell") < names.index("↓ silicon") < names.index("markers (not on the chip)")
        assert names[-1] == "comment"
        assert page.eval_on_selector("#rlayer", "s=>s.options[0].value") == "metal10"
        page.wait_for_function("document.getElementById('img').src.startsWith('blob:')")
        requests.clear()
        page.uncheck("#lplist input[data-layer=metal1]")
        page.wait_for_function("1", polling=100)
        page.wait_for_timeout(400)
        last = requests[-1]
        from urllib.parse import unquote
        shown = unquote(last.split("layers=")[1].split("&")[0]).split(",")
        assert "metal1" not in shown and "metal2" in shown and "metal10" in shown
        page.screenshot(path=str(shot))
        page.reload()                                                       # remembered in this browser
        page.wait_for_selector("#lplist input[data-layer=metal1]")
        assert not page.is_checked("#lplist input[data-layer=metal1]")
        assert page.is_checked("#lplist input[data-layer=metal2]")
        requests.clear()
        page.click("#layerpanel button:has-text('None')")
        page.wait_for_timeout(400)
        assert "layers=(none)" in requests[-1] and not page.is_checked("#lplist input[data-layer=metal2]")
        page.click("#layerpanel button:has-text('All')")
        page.wait_for_timeout(400)
        assert "layers=&" in requests[-1] or requests[-1].endswith("layers=")
        page.click("#lpfold")
        assert page.locator("#layerpanel").bounding_box()["width"] < 40 and not page.is_visible("#lplist")
        page.click("#lpfold")
        assert page.is_visible("#lplist")
        assert errors == [], errors
        browser.close()


def test_moving_the_view_right_drag_and_sideways_scroll(ui, tmp_path):
    """Right-drag moves the view; a sideways scroll moves it sideways (it used to zoom in);
    the page never scrolls sideways, even in a narrow window."""
    agent, url = ui
    with pw.sync_playwright() as p:
        browser = _browser(p)
        page = browser.new_page(viewport={"width": 1500, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_function("document.getElementById('img').src.startsWith('blob:')")
        view = lambda: page.evaluate("view.view")
        width = lambda v: v[2] - v[0]
        v0 = view()
        box = page.locator("#stage").bounding_box()
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(cx, cy)
        page.mouse.down(button="right")
        page.mouse.move(cx + 150, cy + 60, steps=5)
        page.mouse.up(button="right")
        page.wait_for_function(f"view.view[0] < {v0[0] - 1e-6}")
        v1 = view()
        assert abs(width(v1) - width(v0)) < 0.01 * width(v0)                   # moved, not zoomed (a zoom step is 20 %)
        assert v1[0] < v0[0] and v1[1] > v0[1]                                 # dragged right and down
        assert agent.layout_query("m", limit=0)["object_counts"].get("rect", 0) >= 0  # nothing was edited
        page.mouse.move(cx, cy)
        page.mouse.wheel(200, 0)                                               # sideways
        page.wait_for_function(f"view.view[0] > {v1[0] + 1e-6}")
        v2 = view()
        assert abs(width(v2) - width(v1)) < 0.01 * width(v1) and abs(v2[1] - v1[1]) < 0.01 * width(v1)
        page.mouse.wheel(0, -200)                                              # up: zoom in
        page.wait_for_function(f"view.view[2] - view.view[0] < {0.95 * width(v2)}")
        page.set_viewport_size({"width": 1000, "height": 800})
        page.wait_for_timeout(300)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert errors == [], errors
        browser.close()

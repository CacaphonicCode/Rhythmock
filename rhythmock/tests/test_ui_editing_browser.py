"""Editing in the web UI, in a real browser: clicking on a drawn shape selects it,
dragging moves it, a corner handle resizes it, keys nudge and delete it, Ctrl+Z /
Ctrl+Y undo and redo, and the header always says whether there are unsaved changes
(Save, Save as, Revert). The owner asked for these after editing the example counter
without knowing the edits were being written.

Needs Playwright with a browser (see test_ui_browser.py).
"""
import pytest

from rhythmock.api import Session

pw = pytest.importorskip("playwright.sync_api")
from test_ui_browser import _browser  # noqa: E402

# microns -> screen pixels, with the page's own view of the picture
TO_PX = """p => {const b=document.getElementById('img').getBoundingClientRect(), v=view.view;
  return [b.left+(p[0]-v[0])/(v[2]-v[0])*b.width, b.top+(v[3]-p[1])/(v[3]-v[1])*b.height]}"""


def test_select_move_resize_undo_and_save_in_the_browser(pdk, tmp_path, monkeypatch):
    from rhythmock.ui import serve
    # The page re-checks DRC after every edit, and dragging makes layouts no recorded deck
    # verdict covers. This test is about editing, not the rule deck, so the deck stays off.
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    owner = Session(pdk, tmp_path)
    owner.layout_add_shapes("e", [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 2, 1]},
                                  {"type": "rect", "layer": "metal2", "bbox": [3, 0, 4, 2]}])
    owner.design_save("e", "start")
    agent = Session(pdk, tmp_path, role="agent")
    bbox = lambda d="e", i="S1": Session(pdk, tmp_path).lay(d).objects[i]["bbox"] if i in Session(pdk, tmp_path).lay(d).objects else None

    httpd = serve(Session(pdk, tmp_path), port=0, block=False)
    answers = []                                   # replies for prompt()/confirm(), in order
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("dialog", lambda d: d.accept(answers.pop(0)) if answers else d.accept())
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}")
            state = lambda: page.inner_text("#savestate")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('saved · version 1')")
            page.wait_for_function("view && document.getElementById('img').complete && document.getElementById('img').naturalWidth > 0")
            px = lambda x, y: page.evaluate(TO_PX, [x, y])

            # click selects the shape under the pointer; the panel shows its fields
            page.mouse.click(*px(1, 0.5))
            page.wait_for_function("document.getElementById('objpanel').innerText.includes('S1')")
            assert "metal1" in page.inner_text("#objpanel") and page.is_visible("#hl")

            # drag moves it (one step, and the header now says there is an unsaved change)
            x0, y0 = px(1, 0.5)
            x1, _ = px(2, 0.5)
            page.mouse.move(x0, y0); page.mouse.down(); page.mouse.move(x1, y0, steps=6); page.mouse.up()
            page.wait_for_function("document.getElementById('savestate').innerText.includes('1 unsaved change')")
            moved = bbox()
            assert abs(moved[0] - 1) < 0.03 and moved[1] == 0 and abs(moved[2] - moved[0] - 2) < 1e-9

            # the north-east corner handle resizes the rectangle
            h = page.locator("#hl .ne").bounding_box()
            hx, hy = h["x"] + h["width"] / 2, h["y"] + h["height"] / 2
            tx, ty = px(moved[2] + 0.5, moved[3] + 0.5)
            page.mouse.move(hx, hy); page.mouse.down(); page.mouse.move(tx, ty, steps=6); page.mouse.up()
            page.wait_for_function("document.getElementById('savestate').innerText.includes('2 unsaved changes')")
            resized = bbox()
            assert resized[:2] == moved[:2] and abs(resized[2] - moved[2] - 0.5) < 0.03 and abs(resized[3] - 1.5) < 0.03

            # Shift+arrow nudges by ten grid steps; Ctrl+Z / Ctrl+Y undo and redo it
            grid = pdk.mfg_grid
            page.keyboard.press("Shift+ArrowRight")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('3 unsaved')")
            assert bbox()[0] == pytest.approx(resized[0] + 10 * grid)
            page.keyboard.press("Control+z")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('2 unsaved')")
            assert bbox() == resized
            assert "layout_move" in page.get_attribute("#bredo", "title")      # the button says what it redoes
            page.keyboard.press("Control+y")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('3 unsaved')")

            # the fields in the panel edit it; Delete removes it and undo brings it back
            page.mouse.click(*px(bbox()[0] + 0.1, 0.1))
            page.wait_for_function("document.getElementById('objpanel').innerText.includes('S1')")
            page.fill("#objpanel input[data-f=y2]", "1.25")
            page.click("#bapply")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('4 unsaved')")
            assert bbox()[3] == 1.25
            page.keyboard.press("Delete")
            page.wait_for_function("document.getElementById('msg').innerText.includes('deleted S1')")
            assert bbox() is None
            page.click("#bundo")
            page.wait_for_function("document.getElementById('msg').innerText.includes('undone')")
            assert bbox()[3] == 1.25

            # Revert goes back to the saved version (after a confirmation) ...
            page.click("#brevert")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('saved · version 1')")
            assert bbox() == [0, 0, 2, 1]
            # ... Save keeps a new version, with a label
            page.mouse.click(*px(3.5, 1))                                   # the metal2 rectangle
            page.wait_for_function("document.getElementById('objpanel').innerText.includes('S2')")
            page.keyboard.press("ArrowUp")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('unsaved')")
            answers.append("nudged")
            page.keyboard.press("Control+s")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('saved · version 2')")
            assert "nudged" in page.inner_text("#histl")
            # ... and Save as copies the design under a new name and switches to it
            answers.append("e_copy")
            page.click("#bsaveas")
            page.wait_for_function("document.getElementById('design').value == 'e_copy'")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('saved · version 1')")

            # an agent's edit shows up as an unsaved change, and the owner can undo it
            agent.layout_add_shapes("e_copy", [{"type": "rect", "layer": "metal3", "bbox": [0, 3, 1, 4]}])
            page.wait_for_function("document.getElementById('savestate').innerText.includes('1 unsaved change')",
                                   timeout=10000)
            assert "agent" in page.get_attribute("#bundo", "title")
            page.click("#bundo")
            page.wait_for_function("document.getElementById('savestate').innerText.includes('saved · version 1')")
            assert errors == [], errors
            browser.close()
    finally:
        httpd.shutdown()

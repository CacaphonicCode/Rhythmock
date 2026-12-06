"""An agent asks the owner (the tool ask_owner, questions.py): the question shows at the top of
the page, the answer goes back; with nobody watching it answers at once, so nothing hangs."""
import threading
import time

import pytest

from rhythmock import questions as Q
from rhythmock.api import Session
from rhythmock.tools import build_tools


def test_nobody_watching_answers_at_once(tmp_path):
    t0 = time.time()
    r = Q.Questions(tmp_path).ask("Favour speed or power?", ["speed", "power"])
    assert r["nobody_watching"] and not r["answered"] and "Choose" in r["note"] and time.time() - t0 < 1
    assert Q.Questions(tmp_path).pending() == []                      # nothing left behind


def test_the_owner_answers_and_the_agent_gets_it(tmp_path):
    qs = Q.Questions(tmp_path)
    qs.seen()                                                          # the page is open
    got = {}
    t = threading.Thread(target=lambda: got.update(qs.ask("Favour speed or power?", ["speed", "power", "area"])))
    t.start()
    for _ in range(50):
        if qs.pending():
            break
        time.sleep(0.1)
    [p] = qs.pending()
    assert p["question"] == "Favour speed or power?" and p["options"] == ["speed", "power", "area"]
    assert qs.answer(p["id"], "power, it runs on a battery") == {"answered": True}
    t.join(5)
    assert got == {"answered": True, "answer": "power, it runs on a battery"} and qs.pending() == []
    assert not qs.answer(p["id"], "again")["answered"]


def test_a_slow_owner_is_waited_for_by_asking_again(tmp_path, monkeypatch):
    qs = Q.Questions(tmp_path)
    qs.seen()
    r = qs.ask("Which width?", ["8", "16"], wait_s=0.5)
    assert not r["answered"] and r["question_id"] and "question_id" in r["note"]
    qs.answer(r["question_id"], "16")
    assert qs.ask("", question_id=r["question_id"], wait_s=0.5) == {"answered": True, "answer": "16"}
    # the page closed while it waited: the agent hears so at once
    monkeypatch.setattr(Q, "SEEN_S", 0.0)
    assert qs.ask("Another?")["nobody_watching"]


def test_ask_owner_is_a_tool_that_changes_nothing(pdk, tmp_path):
    from rhythmock.approvals import Approvals
    tools = {f.__name__: f for f in build_tools(Session(pdk, tmp_path))}
    assert tools["ask_owner"](question="Speed or power?")["nobody_watching"]
    assert not Approvals.needs("ask_owner")                            # never waits for an Allow


def test_the_page_shows_the_question_and_starts_from_words_or_verilog(pdk, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    from rhythmock.ui import serve
    httpd = serve(Session(pdk, tmp_path / "ws"), port=0, block=False)
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}")
            # quick starts fill in the request, with the part to write selected
            page.click("#tabs [data-tab=assist]")
            from rhythmock import testbattery
            page.wait_for_function("document.getElementById('tbpar').value != ''")
            assert page.input_value("#tbpar") == str(testbattery.default_parallel())   # what suits this computer
            page.click("#qsdescribe")
            req = page.input_value("#areq")
            assert req.startswith("Design a module from my description") and "ask_owner" in req
            assert page.evaluate("(t => t.value.substring(t.selectionStart, t.selectionEnd))(document.getElementById('areq'))") == "NAME"
            page.click("#qsimplement")
            assert "PASTE THE VERILOG HERE" in page.input_value("#areq") and "verify_against_verilog" in page.input_value("#areq")
            # an agent's question appears at the top; a click on an option answers it
            qs = Q.Questions(tmp_path / "ws")
            page.wait_for_timeout(2500)                                # the page has looked: the owner is watching
            assert qs.watching()
            got = {}
            t = threading.Thread(target=lambda: got.update(qs.ask("Favour speed or power?", ["speed", "power"])))
            t.start()
            page.wait_for_selector("#qbar .qopt", timeout=10_000)
            assert "Favour speed or power?" in page.inner_text("#qbar")
            page.click("#qbar .qopt[data-i='1']")
            t.join(10)
            assert got == {"answered": True, "answer": "power"}
            page.wait_for_selector("#qbar", state="hidden", timeout=5000)
            assert not errors, errors
            browser.close()
    finally:
        httpd.shutdown()

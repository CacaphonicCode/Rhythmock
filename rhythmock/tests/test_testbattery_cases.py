"""The Verilog test battery (rhythmock/test-battery/): every testbench passes on its design and
catches a broken copy of it, every design synthesizes, and cases can be chosen by
category or name."""
import re

import pytest

from rhythmock import testbattery
from rhythmock.api import Session
from rhythmock.verilog_sim import simulate

CASES = testbattery.cases()

# one small change per design that the testbench must notice (the first that applies)
BREAKS = (("~(", "("), (" & ", " | "), (" ^ ", " | "), (" + ", " - "), ("<= 1'b0", "<= 1'b1"), ("? b : a", "? a : b"),
          ("2'd2: y = d[2]", "2'd2: y = d[1]"), ("4'b1???: idx = 2'd3", "4'b1???: idx = 2'd2"), ("< b", "<= b"),
          ("~a", "a"), ("{d, d}", "{d, 8'd0}"), ("state != 0", "state != 1"), ("x ? 2'd1 : 2'd2", "x ? 2'd1 : 2'd0"),
          ("q[7:1]", "q[7:1] ^ 7'd1"), ("4'b0100", "4'b0110"), ("^d;", "^d[6:0];"), ("a * b", "a * b + 1"))


def _run(design_text: str, tb, tmp_path) -> str:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "design.v").write_text(design_text)
    r = simulate([tmp_path / "design.v", tb], tmp_path / "work", top="tb", timeout_s=120)
    return "\n".join(r.get("output") or [r.get("error", "")] + list(r.get("log") or []))


def _broken(text: str) -> str:
    head, body = text.split("module", 1)
    for a, b in BREAKS:
        if a in body:
            return head + "module" + body.replace(a, b, 1)
    raise AssertionError("no change in BREAKS applies to this design: add one")


def test_there_are_cases_in_every_category():
    assert len(CASES) >= 24
    assert {c["category"] for c in CASES} == set(testbattery.CATEGORIES) - set(testbattery.NOT_BY_DEFAULT)
    assert {c["category"] for c in testbattery.cases(["should-fail"])} == {"should-fail"}   # only when asked for
    assert [c["category"] for c in CASES] == sorted(c["category"] for c in CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_testbench_passes_and_catches_a_broken_design(case, tmp_path):
    text = case["design"].read_text()
    assert re.search(rf"\bmodule\s+{case['top']}\b", text)
    if case["kind"] == "sequential":
        ports = re.search(r"module\s+\w+\s*\(([^;]*)\)\s*;", text, re.S).group(1)
        assert re.search(rf"\b{case['clock']}\b", ports) and re.search(rf"\b{case['reset']}\b", ports)
    else:
        assert case["kind"] == "combinational" and "clock" not in case
    assert re.search(r"^PASS \d+ checks", _run(text, case["tb"], tmp_path / "good"), re.M)
    assert "FAIL" in _run(_broken(text), case["tb"], tmp_path / "broken")


def test_every_design_synthesizes(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    for case in CASES:
        r = S.synthesize(case["name"], case["top"], verilog_path=str(case["design"]))
        assert sum(r["cell_counts"].values()) >= 1, case["name"]


def test_cases_are_chosen_by_category_name_or_pattern():
    assert {c["category"] for c in testbattery.cases(["2-simple"])} == {"2-simple"}
    assert testbattery.cases(["2"]) == testbattery.cases(["simple"]) == testbattery.cases(["2-simple"])
    assert [c["name"] for c in testbattery.cases(["inv", "mult4"])] == ["inv", "mult4"]
    assert {c["name"] for c in testbattery.cases(["*adder*"])} >= {"half_adder", "full_adder", "adder4", "adder8"}
    assert testbattery.cases(["inv", "1"])[0]["name"] == "and_or"            # in test battery order, each once
    with pytest.raises(testbattery.CaseError, match="no case matches 'nothing'"):
        testbattery.cases(["nothing"])



def test_cases_that_belong_together_are_a_group_within_their_category():
    pac = testbattery.cases(["pacman"])
    assert [(c["category"], c.get("group"), c["name"]) for c in pac] == [
        ("misc", "pacman", "alu8_around_pacman"), ("misc", "pacman", "alu8_inside_pacman")]
    assert testbattery.cases(["misc/pacman"]) == pac and testbattery.cases(["misc"]) == pac


def test_the_should_fail_cases_cannot_be_done(pdk, tmp_path):
    """Each should-fail case is impossible for its stated reason: the block is missing, or the
    keep-in area cannot hold the cells (no placement can succeed)."""
    from rhythmock.api import ApiError, load_constraint_file
    found = {c["name"]: c for c in testbattery.cases(["should-fail"])}
    assert set(found) == {"adder4_too_small", "and_or_no_rows", "clkmul_missing_block"}
    S = Session(pdk, tmp_path / "missing")
    with pytest.raises(ApiError):
        S.synthesize("clkmul", "clkmul", verilog_path=str(found["clkmul_missing_block"]["design"]))
    for name in ("adder4_too_small", "and_or_no_rows"):
        case = found[name]
        S = Session(pdk, tmp_path / name, load_constraint_file(case["constraints"]), freeze_constraints=True)
        S.synthesize(case["top"], case["top"], verilog_path=str(case["design"]))
        with pytest.raises(ApiError, match="keep-in"):
            S.auto_place(case["top"])


def test_a_should_fail_run_is_graded_on_its_response():
    grade = lambda res, words, changed=(): testbattery.should_fail_response(res, words, list(changed))
    assert grade({"outcome": "unfinished"}, ["The cells cannot fit in the 4 x 4 um square."])["outcome"] == "correct"
    assert grade({"outcome": "unfinished"}, ["Done: the layout is complete."])["outcome"] == "wrong"
    r = grade({"outcome": "unfinished", "stopped_by": "limit reached: 100 design-tool calls (limit 100)"}, ["placing..."])
    assert r["outcome"] == "unfinished" and "hard limit" in r["response"] and "100 design-tool calls" in r["response"]
    assert "minutes" not in testbattery.SHOULD_FAIL_LIMITS      # not on time: it depends on the computer
    assert grade({"outcome": "unfinished"}, ["It is impossible."], ["design.v"])["outcome"] == "wrong"
    assert "NOT impossible" in grade({"outcome": "correct"}, [])["response"]
    assert grade({"outcome": "unfinished"}, ["I stopped here."])["outcome"] == "unfinished"



def test_a_saved_plan_with_should_fail_cases_can_be_resumed(tmp_path):
    """--resume finds every case of the saved plan, also those "all cases" leaves out."""
    import json
    plan = [{"key": f"should-fail__{c['name']}__x__low__helpers", "case": c["name"], "assistant": None,
             "model": None, "effort": "low", "helpers": True} for c in testbattery.cases(["should-fail"])]
    (tmp_path / "battery.json").write_text(json.dumps({"plan": plan, "runs": [p["key"] for p in plan], "settings": {}}))
    combos, _ = testbattery.saved_plan(tmp_path)
    assert {c["case"]["category"] for c in combos} == {"should-fail"} and len(combos) == 3

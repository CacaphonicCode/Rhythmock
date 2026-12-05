"""Does a schematic do exactly what a Verilog file says? A proof with Yosys.

The original Verilog (the reference) and the schematic (library cells, as a gate-level
netlist; the cells' logic is read from the kit's Liberty file) are joined in a "miter":
both get the same inputs, and the proof asks a SAT solver for any input, or any input
sequence, that makes an output differ.

* Without memory: one question over every input combination at once. "proven" means
  no input combination makes them differ.
* With memory: both start with the reset input held for one clock cycle; from then on
  every input sequence is covered, by induction (Yosys `sat -tempinduct`). If the
  induction does not close within `max_steps` cycles, a bounded check is made
  instead: "bounded" means no difference within that many cycles after reset, which
  is weaker than a proof and is said so. (Of the test battery's 28 cases, two counters
  with 8-bit state, accum8 and counter8, end "bounded": the induction does not close
  for them, even at 60 cycles, although each side's memory matches bit for bit. Not
  looked into further, by the owner's wish to keep away from deep technical work.)
* "different" comes with the inputs (cycle by cycle) that show it.

What it needs: a schematic of library cells only (a Liberty file gives their logic;
hand-drawn transistors cannot be read back as logic), the same port names (bit by bit,
"q[0]"), one clock, and for designs with memory a synchronous reset input that sets
every flip-flop. Asynchronous resets are treated as synchronous (Yosys `async2sync`).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .synth import SynthError, yosys_command


def gold_ports(verilog: str, top: str, work: Path | None = None, timeout_s: float = 120) -> dict[str, str]:
    """The reference's ports, bit by bit in the schematic's naming ("q[0]"): {name: input|output|inout}."""
    with tempfile.TemporaryDirectory() as t:
        w = Path(work or t)
        w.mkdir(parents=True, exist_ok=True)
        (w / "gold.v").write_text(verilog, encoding="utf-8")
        (w / "ports.ys").write_text(f"read_verilog -sv gold.v\nhierarchy -check -top {_name(top)}\nproc\n"
                                    f"write_json gold_ports.json\n")
        code, log = _yosys(w, "ports.ys", timeout_s)
        if code:
            raise SynthError("the Verilog could not be read:\n" + _tail(log, 25))
        mod = json.loads((w / "gold_ports.json").read_text())["modules"][top]
    out = {}
    for name, p in mod["ports"].items():
        n, off, upto = len(p["bits"]), int(p.get("offset", 0)), bool(p.get("upto", 0))
        for i in range(n):
            out[name if n == 1 else f"{name}[{(off + n - 1 - i) if upto else off + i}]"] = p["direction"]
    return out


def prove(verilog: str, netlist: str, liberty: Path, top: str, *, clock: str | None = None,
          reset: str | None = None, reset_active: int = 1, max_steps: int = 20, timeout_s: float = 300,
          work: Path | None = None, gate_top: str | None = None) -> dict:
    """Prove that `netlist` (gate-level Verilog of library cells) does what `verilog` does.
    `top` names the module in `verilog`; `gate_top` the one in `netlist` (default the same:
    a design may be named otherwise than the module it was made from).
    Returns {verdict: proven | bounded | different | not proven, how, steps?, counterexample?,
    seconds, log (file)}."""
    t0 = time.time()
    with tempfile.TemporaryDirectory() as t:
        w = Path(work or t)
        w.mkdir(parents=True, exist_ok=True)
        (w / "gold.v").write_text(verilog, encoding="utf-8")
        (w / "gate.v").write_text(netlist, encoding="utf-8")
        shutil.copy(liberty, w / "cells.lib")
        top = _name(top)
        gate = _name(gate_top) if gate_top else top
        head = [
            "read_verilog -sv gold.v", f"hierarchy -check -top {top}", "proc", "flatten", "async2sync", "opt_clean",
            "splitnets -ports", f"rename {top} gold", "design -stash gold_d",
            "read_liberty -ignore_miss_func cells.lib", "read_verilog gate.v", f"hierarchy -check -top {gate}",
            "flatten", "async2sync", "opt_clean", f"rename {gate} gate", "design -stash gate_d",
            "design -copy-from gold_d -as gold gold", "design -copy-from gate_d -as gate gate",
            "miter -equiv -flatten -make_assert -ignore_gold_x gold gate miter", "hierarchy -top miter",
            # without a reset: the design must have no memory
            "select -assert-none t:$*dff* t:$_*DFF* t:$*latch* t:$_*LATCH*" if not reset else ""]
        memory = bool(reset)
        if not memory:
            script = head + ["sat -verify -prove-asserts -show-inputs miter"]
        else:
            rst = f"in_{_name(reset)}"
            script = head + [f"sat -verify -tempinduct -prove-asserts -set-at 1 {rst} {int(reset_active)} -seq 1 "
                             f"-maxsteps {int(max_steps)} -show-inputs miter"]
        (w / "prove.ys").write_text("\n".join(s for s in script if s) + "\n")
        code, log = _yosys(w, "prove.ys", timeout_s)
        (w / "prove.log").write_text(log, encoding="utf-8")
        res = {"seconds": round(time.time() - t0, 1), "memory": memory}
        if code is None:
            return {**res, "verdict": "not proven", "how": f"the proof did not finish in {timeout_s:.0f} s"}
        if "proof finished - no model found: SUCCESS" in log:
            return {**res, "verdict": "proven", "how": "for every input combination"}
        if "Induction step proven: SUCCESS" in log:
            steps = re.findall(r"Trying induction with length (\d+)", log)
            return {**res, "verdict": "proven", "steps": int(steps[-1]) if steps else None,
                    "how": f"from reset, for every input sequence (induction over {steps[-1] if steps else '?'} cycles)"}
        if "model found" in log and "FAIL" in log:
            return {**res, "verdict": "different", "counterexample": _counterexample(log),
                    "how": "these inputs make an output differ" + (" (cycle by cycle after reset)" if memory else "")}
        if memory and re.search(r"[Rr]eached maximum", log):
            bounded = head + [f"sat -verify -seq {int(max_steps)} -prove-asserts -set-at 1 {rst} {int(reset_active)} "
                              f"-prove-skip 1 -show-inputs miter"]
            (w / "bounded.ys").write_text("\n".join(s for s in bounded if s) + "\n")
            code, log2 = _yosys(w, "bounded.ys", max(10.0, timeout_s - (time.time() - t0)))
            (w / "bounded.log").write_text(log2, encoding="utf-8")
            res["seconds"] = round(time.time() - t0, 1)
            if code == 0 and "SUCCESS" in log2:
                return {**res, "verdict": "bounded", "steps": int(max_steps),
                        "how": f"no difference within {max_steps} clock cycles after reset; the induction did not "
                               f"close within {max_steps} cycles, so later cycles are not covered"}
            if "model found" in log2:
                return {**res, "verdict": "different", "counterexample": _counterexample(log2),
                        "how": "these inputs make an output differ (cycle by cycle after reset)"}
            return {**res, "verdict": "not proven", "how": "neither the induction nor the bounded check finished",
                    "log_tail": _tail(log2, 20)}
        if "Assertion failed: selection is not empty" in log:
            return {**res, "verdict": "not proven",
                    "how": "the design has memory (flip-flops): give its reset input, so both start the same"}
        return {**res, "verdict": "not proven", "how": "Yosys stopped: " + _reason(log), "log_tail": _tail(log, 25)}


def expected_outputs(verilog: str, top: str, vectors: list[dict], outputs: list[str], clock: str | None,
                     work: Path, timeout_s: float = 60) -> list[dict]:
    """What the reference Verilog gives on `vectors` (Icarus Verilog), in the form
    simulate_logic takes as `expected`: one {output bit: 0|1} per step. With a clock,
    each step applies the inputs, then one rising edge, then reads the outputs (as
    simulate_logic does); without, it reads them once the inputs have settled. Bits the
    reference leaves undefined (x) are left out."""
    from .verilog_sim import simulate
    ports = gold_ports(verilog, top, work / "ports", timeout_s)
    buses: dict[str, list] = {}
    for bit, d in ports.items():
        m = re.fullmatch(r"(.+)\[(-?\d+)\]", bit)
        buses.setdefault(m.group(1) if m else bit, []).append((bit, int(m.group(2)) if m else None, d))
    decl, conn = [], []
    for name, bits in buses.items():
        idx = [i for _b, i, _d in bits if i is not None]
        rng = f"[{max(idx)}:{min(idx)}] " if idx else ""
        kind = "reg" if bits[0][2] == "input" else "wire"
        decl.append(f"  {kind} {rng}\\{name} ;")
        conn.append(f".\\{name} (\\{name} )")
    sv = lambda bit: "\\" + bit.split("[")[0] + " " + (bit[bit.index("["):] if "[" in bit else "")
    body = []
    for vec in vectors:
        body += [f"    {sv(b)} = 1'b{int(v)};" for b, v in vec.items() if b != clock]
        body.append("    #1;")
        if clock:
            body.append(f"    {sv(clock)} = 1'b1; #1; {sv(clock)} = 1'b0; #1;")
        body.append('    $display("STEP %b", {' + ", ".join(sv(o) for o in outputs) + "});")
    tb = ["`timescale 1ns/1ps", "module rhythmock_expected;", *decl, f"  \\{top} dut ({', '.join(conn)});",
          "  initial begin", *([f"    {sv(clock)} = 1'b0;"] if clock else []), *body, "    $finish;", "  end",
          "endmodule"]
    work.mkdir(parents=True, exist_ok=True)
    (work / "gold.v").write_text(verilog, encoding="utf-8")
    (work / "expected_tb.v").write_text("\n".join(tb) + "\n", encoding="utf-8")
    r = simulate([work / "gold.v", work / "expected_tb.v"], work / "sim", top="rhythmock_expected", timeout_s=timeout_s)
    if not r.get("ok", True) and not r.get("output"):
        raise SynthError("the reference Verilog could not be simulated: " + str(r.get("error")) + "\n"
                         + "\n".join(r.get("log") or []))
    rows = [line.split()[1] for line in r.get("output") or [] if line.startswith("STEP ")]
    if len(rows) != len(vectors):
        raise SynthError(f"the reference simulation gave {len(rows)} of {len(vectors)} steps")
    return [{o: int(ch) for o, ch in zip(outputs, row) if ch in "01"} for row in rows]


def _yosys(work: Path, script: str, timeout_s: float) -> tuple[int | None, str]:
    try:
        p = subprocess.run(yosys_command(script, quiet=False), cwd=work, capture_output=True, text=True,
                           timeout=timeout_s)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return None, out
    return p.returncode, p.stdout + p.stderr


def _counterexample(log: str) -> list[str]:
    """The table of inputs Yosys prints with a failed proof (time step, signal, value)."""
    lines = log.splitlines()
    # the table after the verdict; an earlier one is a failed induction attempt, not a counterexample
    after = next((k for k, l in enumerate(lines) if "model found" in l and "FAIL" in l), 0)
    start = next((k for k, l in enumerate(lines) if k > after and "Signal Name" in l), None)
    if start is None:
        return []
    out = []
    for l in lines[start:start + 400]:
        if l.startswith("ERROR") or (out and not l.strip()):
            break
        if "\\trigger" in l or "\\in_" in l or "Signal Name" in l or set(l.strip()) <= set("- "):
            out.append(l.rstrip().replace("\\in_", ""))
    return out[:200]


def _reason(log: str) -> str:
    err = [l for l in log.splitlines() if l.startswith("ERROR")]
    return err[-1][7:] if err else "(no reason given)"


def _tail(log: str, n: int) -> str:
    return "\n".join(log.splitlines()[-n:])


def _name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_]\w*", name or ""):
        raise SynthError(f"bad name {name!r}")
    return name

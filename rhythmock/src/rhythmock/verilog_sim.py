"""Verilog simulation with Icarus Verilog (iverilog compiles, vvp runs).

This runs Verilog as written: a testbench with $display / $finish, against the
design's Verilog. It complements the SPICE simulation in spice.py, which runs the
synthesized gates. Icarus comes with pixi (not on Apple-silicon Macs)."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import subprocess
import time
from pathlib import Path

from .synth import _param_value

MAX_LINES = 200


class VerilogSimError(Exception):
    pass


def tools() -> tuple[str, str]:
    iverilog, vvp = shutil.which("iverilog"), shutil.which("vvp")
    if not iverilog or not vvp:
        raise VerilogSimError("Icarus Verilog (iverilog and vvp) is not on PATH. It comes with pixi (start "
                              "rhythmock with `pixi run ...`), except on Apple-silicon Macs; without pixi, "
                              "install it (Debian/Ubuntu/WSL: sudo apt install iverilog).")
    return iverilog, vvp


def _base_args(iverilog: str) -> list[str]:
    """iverilog runs its helpers (ivlpp, ivl) through the shell without quoting their
    folder, so it fails when that folder's path has a space, as in a repository under
    "mock environment files". A space-free link to the folder, passed with -B, avoids
    that (Linux and macOS; untested on Windows, left alone there)."""
    base = Path(iverilog).resolve().parent.parent / "lib" / "ivl"
    if " " not in str(base) or os.name == "nt" or not base.is_dir():
        return []
    link = Path(tempfile.gettempdir()) / f"rhythmock-ivl-{hashlib.sha1(str(base).encode()).hexdigest()[:10]}"
    if " " in str(link):
        return []
    try:
        if not (link.is_symlink() and os.readlink(link) == str(base)):
            if link.is_symlink() or link.exists():
                link.unlink()
            link.symlink_to(base, target_is_directory=True)
    except OSError:
        return []
    return ["-B", str(link)]


def _tail(text: str) -> tuple[list[str], int]:
    lines = text.splitlines()
    return lines[-MAX_LINES:], len(lines)


def simulate(files: list[Path], workdir: Path, top: str | None = None, parameters: dict | None = None,
             timeout_s: float = 60.0) -> dict:
    """Compile `files` (SystemVerilog 2012) and run the result in `workdir`, where
    $dumpfile and other relative paths land. `top` picks the root module (default:
    every module nothing instantiates); `parameters` override the root's."""
    iverilog, vvp = tools()
    workdir.mkdir(parents=True, exist_ok=True)
    cmd = [iverilog, *_base_args(iverilog), "-g2012", "-o", "sim.vvp"]
    if top:
        if not re.fullmatch(r"[A-Za-z_]\w*", top):
            raise VerilogSimError(f"bad module name {top!r}")
        cmd += ["-s", top]
    if parameters:
        if not top:
            raise VerilogSimError("parameters need `top`, the module they belong to")
        try:
            cmd += [f"-P{top}.{k}={_param_value(k, v)}" for k, v in parameters.items()]
        except Exception as e:                      # SynthError: same checks as for synthesis
            raise VerilogSimError(str(e)) from None
    cmd += [str(f) for f in files]
    started = time.time()
    try:
        c = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return {"ok": False, "stage": "compile", "error": "iverilog took longer than 120 s"}
    clog = (c.stdout + c.stderr).strip()
    if c.returncode != 0:
        lines, n = _tail(clog)
        return {"ok": False, "stage": "compile", "error": "the Verilog did not compile", "log": lines}
    out = {"ok": True, "stage": "run", "compile_warnings": _tail(clog)[0] if clog else []}
    try:
        r = subprocess.run([vvp, "-n", "sim.vvp"], cwd=workdir, capture_output=True, text=True, timeout=timeout_s)
        text, code = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        text = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        out.update({"ok": False, "error": f"the simulation ran longer than {timeout_s} s and was stopped "
                                          "(a testbench must end with $finish)"})
        code = None
    lines, n = _tail(text)
    finished = re.search(r"\$finish called at (\d+)", text)
    out.update({
        "output": lines, "output_lines_total": n, "truncated": n > len(lines),
        "finished": bool(finished), "finish_time": int(finished.group(1)) if finished else None,
        # lines a testbench conventionally prints when a check fails (in capitals, so that
        # "done, 0 failures" is not one of them)
        "flagged_lines": [l for l in text.splitlines() if re.search(r"\b(FAIL(ED|URE)?|ERROR|MISMATCH)\b", l)][:20],
        "waveforms": sorted(str(p) for p in workdir.glob("*") if p.suffix in (".vcd", ".fst", ".lxt", ".lx2")
                            and p.stat().st_mtime >= started - 1),
        "workdir": str(workdir), "seconds": round(time.time() - started, 2)})
    if code not in (0, None):
        out["ok"] = False
        out["error"] = f"vvp exited with code {code}"
    elif code == 0 and not finished:
        out["note"] = "the simulation stopped without $finish (nothing left to simulate)"
    return out

"""Owner approval of agent changes, asked in the web UI: the same for every provider.

An agent program (Claude Code, Codex, ...) has its own permission system, and it
cannot show its questions in rhythmock's page. So the agent program is told to
trust the rhythmock tools, and rhythmock asks the owner instead: when "ask" is on,
an agent's call to a tool that changes something waits until the owner clicks
Allow or Deny on the page. Reading tools (looking at designs, checks, pictures)
never wait. A denied or unanswered call returns an error to the agent.

Requests and answers are small files under <workspace>/approvals/, so this works
whether the MCP server and the page run in one process (`pixi run ui`) or two.
Only the page answers: there is no MCP tool for it, so an agent cannot approve
its own request.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from pathlib import Path

# Tools that only read, or that write only rhythmock's own scratch output (pictures,
# simulation folders): they never wait for approval. Every other tool does, including
# tools added later, until someone decides they belong here.
READ_ONLY = frozenset({
    "pdk_info", "pdk_rules", "pdk_via_defs", "pdk_list_cells", "pdk_cell_info", "pdk_pcells",
    "list_designs", "schematic_get", "layout_query", "layout_instance_pins", "layout_net",
    "run_drc", "run_lvs", "design_status", "design_summary", "constraint_list", "design_history",
    "spice_netlist", "simulate", "simulate_logic", "verilog_simulate",
    "activity", "score", "render",
    "ask_owner",                       # only asks the owner a question; changes nothing
})

TIMEOUT_S = 600.0


class Approvals:
    def __init__(self, workspace: Path | str, timeout_s: float = TIMEOUT_S):
        self.dir = Path(workspace) / "approvals"
        self.timeout_s = timeout_s

    # ---------------------------------------------------------------- setting
    def asking(self) -> bool:
        try:
            return bool(json.loads((self.dir / "settings.json").read_text())["ask"])
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def set_asking(self, ask: bool) -> dict:
        self._write(self.dir / "settings.json", {"ask": bool(ask)})
        if not ask:                     # whatever was waiting goes ahead
            for p in self.pending():
                self.answer(p["id"], True, "the owner stopped asking")
        return {"ask": bool(ask)}

    @staticmethod
    def needs(tool: str) -> bool:
        return tool not in READ_ONLY

    # ------------------------------------------------------------ agent side
    def request(self, tool: str, args: dict) -> str:
        rid = uuid.uuid4().hex[:12]
        brief = json.dumps(args, default=str)
        self._write(self.dir / "pending" / f"{rid}.json",
                    {"id": rid, "tool": tool, "design": args.get("design"), "ts": round(time.time(), 3),
                     "args": brief if len(brief) <= 600 else brief[:600] + "..."})
        return rid

    def _poll(self, rid: str) -> dict | None:
        f = self.dir / "answers" / f"{rid}.json"
        try:
            ans = json.loads(f.read_text())
        except (OSError, ValueError):
            return None
        self._forget(rid)
        return ans

    def _expire(self, rid: str) -> dict:
        self._forget(rid)
        return {"allow": False, "note": f"nobody answered in the rhythmock web UI within {self.timeout_s:.0f} s"}

    def wait(self, rid: str) -> dict:
        """Blocks until the owner answers: {"allow": bool, "note": str}."""
        end = time.time() + self.timeout_s
        while time.time() < end:
            ans = self._poll(rid)
            if ans is not None:
                return ans
            time.sleep(0.2)
        return self._expire(rid)

    async def wait_async(self, rid: str) -> dict:
        end = time.time() + self.timeout_s
        while time.time() < end:
            ans = self._poll(rid)
            if ans is not None:
                return ans
            await asyncio.sleep(0.2)
        return self._expire(rid)

    @staticmethod
    def refusal(tool: str, ans: dict) -> str:
        note = f" ({ans['note']})" if ans.get("note") else ""
        return (f"the owner did not approve this {tool} call in the rhythmock web UI{note}. "
                "Nothing was changed. Do not repeat the same call; ask the owner or try another way.")

    # ------------------------------------------------------------ owner side
    def pending(self) -> list[dict]:
        out = []
        for f in sorted((self.dir / "pending").glob("*.json")):
            try:
                rec = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if not (self.dir / "answers" / f.name).exists():
                out.append(rec)
        return sorted(out, key=lambda r: r.get("ts", 0))

    def answer(self, rid: str, allow: bool, note: str = "") -> dict:
        if not (self.dir / "pending" / f"{rid}.json").exists():
            return {"answered": False, "note": "no such request (already answered, or it timed out)"}
        self._write(self.dir / "answers" / f"{rid}.json", {"allow": bool(allow), "note": note})
        return {"answered": True}

    def status(self) -> dict:
        return {"ask": self.asking(), "pending": self.pending(), "timeout_s": self.timeout_s}

    # ----------------------------------------------------------------- files
    def _forget(self, rid: str):
        for sub in ("pending", "answers"):
            try:
                (self.dir / sub / f"{rid}.json").unlink()
            except OSError:
                pass

    @staticmethod
    def _write(path: Path, obj: dict):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(obj))
        os.replace(tmp, path)

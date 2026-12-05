"""An agent's questions to the owner, answered in the web page (the tool ask_owner).

Some requests leave something important open ("should this favour speed or power?").
An agent asks with ask_owner(question, options); the question appears at the top of the
owner's page with a button per option and a box for any other answer, and the answer
goes back to the agent. Nobody watching (a test battery, an unattended run with no page
open): the tool answers at once that nobody is there, so the agent chooses itself and
says what it chose; nothing ever hangs.

Like approvals.py, questions and answers are small files under <workspace>/questions/,
so this works whether the MCP server and the page run in one process or two. The page
notes when it last looked (questions/seen); the owner counts as watching while that is
recent. A call waits at most WAIT_S (agent programs give up on a tool call after a minute
or so); if the owner has not answered by then, the agent gets the question's id and may
call again with it to keep waiting.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

WAIT_S = 45.0           # one call's wait: under the shortest tool-call limits of agent programs (Codex: 60 s)
SEEN_S = 20.0           # the page looked this recently: the owner is watching
KEEP_S = 3600.0         # an unanswered question is dropped after an hour

NOBODY = ("Nobody is watching rhythmock's web page now, so nobody can answer. Choose what seems most "
          "sensible yourself, carry on, and say in your final account what you chose and why.")


class Questions:
    def __init__(self, workspace: Path | str):
        self.dir = Path(workspace) / "questions"

    # ------------------------------------------------------------ agent side
    def watching(self) -> bool:
        try:
            return time.time() - (self.dir / "seen").stat().st_mtime < SEEN_S
        except OSError:
            return False

    def ask(self, question: str, options: list[str] | None = None, question_id: str | None = None,
            wait_s: float = WAIT_S) -> dict:
        """Ask the owner (or, with question_id, keep waiting for an earlier question)."""
        if question_id:
            if not (self.dir / "pending" / f"{question_id}.json").exists():
                ans = self._take(question_id)
                return ans or {"answered": False, "note": f"no question {question_id} is waiting (it was answered "
                                                          "and read already, or dropped)"}
            rid = question_id
        else:
            question = (question or "").strip()
            if not question:
                return {"answered": False, "note": "give the question"}
            if not self.watching():
                return {"answered": False, "nobody_watching": True, "note": NOBODY}
            rid = uuid.uuid4().hex[:12]
            opts = [str(o).strip() for o in options or [] if str(o).strip()][:8]
            self._write(self.dir / "pending" / f"{rid}.json",
                        {"id": rid, "question": question[:2000], "options": opts, "ts": round(time.time(), 3)})
        end = time.time() + wait_s
        while time.time() < end:
            ans = self._take(rid)
            if ans is not None:
                return ans
            if not self.watching():                  # the page was closed meanwhile
                self._forget(rid)
                return {"answered": False, "nobody_watching": True, "note": NOBODY}
            time.sleep(0.3)
        return {"answered": False, "question_id": rid,
                "note": "the owner has not answered yet; the question stays on their page. Call ask_owner again "
                        f'with question_id="{rid}" to keep waiting, or carry on with a sensible choice and say so.'}

    def _take(self, rid: str) -> dict | None:
        try:
            ans = json.loads((self.dir / "answers" / f"{rid}.json").read_text())
        except (OSError, ValueError):
            return None
        self._forget(rid)
        return {"answered": True, "answer": ans.get("answer", "")}

    # ------------------------------------------------------------ owner side
    def seen(self):
        """The page looked (it calls this whenever it asks for the questions)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "seen").touch()

    def pending(self) -> list[dict]:
        out = []
        for f in sorted((self.dir / "pending").glob("*.json")):
            try:
                rec = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if time.time() - rec.get("ts", 0) > KEEP_S:
                self._forget(rec.get("id", f.stem))
                continue
            if not (self.dir / "answers" / f.name).exists():
                out.append(rec)
        return sorted(out, key=lambda r: r.get("ts", 0))

    def answer(self, rid: str, answer: str) -> dict:
        if not (self.dir / "pending" / f"{rid}.json").exists():
            return {"answered": False, "note": "no such question (already answered, or dropped)"}
        self._write(self.dir / "answers" / f"{rid}.json", {"answer": str(answer)[:2000]})
        (self.dir / "pending" / f"{rid}.json").unlink(missing_ok=True)
        return {"answered": True}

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
        tmp.write_text(json.dumps(obj), encoding="utf-8")
        os.replace(tmp, path)

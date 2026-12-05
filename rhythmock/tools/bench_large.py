"""How rhythmock copes with a large layout: times of what agents and the web page do.

    pixi run python rhythmock/tools/bench_large.py 200000          # N rectangles (and 10 placed cells)
    pixi run python rhythmock/tools/bench_large.py 1000000 --no-check

Makes a throw-away workspace (a temporary folder, removed afterwards; --keep DIR keeps
it), a design of N metal2 squares on a grid on the free kit, saves it once, then
times each step in a fresh session and prints the peak memory. Backlog B13 and
HANDOFF.md record the results.
"""
import argparse
import resource
import shutil
import sys
import tempfile
import time
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("n", type=int, help="number of rectangles")
    ap.add_argument("--no-check", action="store_true", help="leave out the full check (DRC, LVS, the rule deck)")
    ap.add_argument("--keep", help="make the workspace here and keep it")
    a = ap.parse_args(argv)
    from rhythmock import kits
    from rhythmock.api import Session
    from rhythmock.history import History
    from rhythmock.pdk import Pdk
    ws = Path(a.keep) if a.keep else Path(tempfile.mkdtemp(prefix="rhythmock-bench-"))
    pdk = Pdk(kits.resolve("freepdk45"))
    rss = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024

    def t(label, f):
        t0 = time.time()
        r = f()
        print(f"{label:44s} {time.time() - t0:8.2f} s   peak {rss():6d} MB", flush=True)
        return r
    side = int(a.n ** 0.5) + 1
    rect = lambda x, y, layer="metal2", w=0.2: {"type": "rect", "layer": layer, "bbox": [x, y, x + w, y + w]}

    def build():
        S0 = Session(pdk, ws)
        S0.schematic_new("big")
        lay = S0.lay("big")
        lay.add_many([{"type": "inst", "name": f"u{i}", "master": "INV_X1", "x": -5.0 - 2 * i, "y": 0} for i in range(10)])
        lay.add_many([rect(i % side * 0.5, i // side * 0.5) for i in range(a.n)], check_devices=False)
        S0._save("big", "build")
    try:
        t(f"make {a.n} rectangles and save once", build)
        print("layout.json:", round((ws / "big" / "layout.json").stat().st_size / 1e6, 1), "MB")
        S = Session(pdk, ws)
        t("open it (a fresh session)", lambda: S.lay("big"))
        t("add one rectangle", lambda: S.layout_add_shapes("big", [rect(0, 0, "metal3", 1)]))
        t("add another", lambda: S.layout_add_shapes("big", [rect(2, 0, "metal3", 1)]))
        t("query a small area (first: builds the index)", lambda: S.layout_query("big", bbox=[0, 0, 2, 2]))
        t("query it again", lambda: S.layout_query("big", bbox=[0, 0, 2, 2]))
        t("add one, then query", lambda: (S.layout_add_shapes("big", [rect(4, 0, "metal3", 1)]),
                                          S.layout_query("big", bbox=[0, 0, 2, 2])))
        t("history for a page refresh", lambda: S._history_brief(History(ws / "big")))
        t("picture of the whole layout", lambda: S.render("big", width=800))
        t("picture of a small area", lambda: S.render("big", width=800, bbox=[0, 0, 5, 5]))
        t("undo", lambda: S.undo("big"))
        if not a.no_check:
            t("full check (DRC, LVS, rule deck)", lambda: S.design_status("big"))
            t("one edit, then the full check again", lambda: (S.layout_add_shapes(
                "big", [{"type": "rect", "layer": "metal2", "bbox": [7, 7.3, 7.1, 7.6]}]), S.design_status("big")))
        print("history folder:", round(sum(f.stat().st_size for f in (ws / "big" / "history").rglob("*")
                                           if f.is_file()) / 1e6, 1), "MB")
    finally:
        if not a.keep:
            shutil.rmtree(ws, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

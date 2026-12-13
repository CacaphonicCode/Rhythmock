"""Make the region constraints of the test battery's two Pac-Man cases (category misc).

    pixi run python rhythmock/tools/make_pacman_cases.py

Pac-Man is drawn as pixel art: on a grid of square pixels, a pixel is his if its centre lies
inside the circle and outside the mouth (a wedge opening to the right). Each row's runs of
pixels become one rectangle, so the shape is a stack of rectangles, which is what region
constraints are.

* alu8_around_pacman: a keep-in square (the area the layout must stay in) with a giant
  Pac-Man keep-out in its middle. The square leaves only a band about 7 um wide round him
  (2026-12-11: with a 60 x 60 square, 3 of 9 agent runs built everything below him), so
  no single side holds the circuit: it has to go round him.
* alu8_inside_pacman: the whole layout must stay inside a Pac-Man (keep-in) just big enough
  for it, so the rows have to follow his outline.

Both are in the misc category's group `pacman` (cases/misc/pacman/), so they run together.

Both use the 8-bit ALU of 4-larger/alu8 (its design.v and tb.v are copied).
"""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

CASES = Path(__file__).resolve().parents[1] / "test-battery" / "cases"
PIXEL = 2.0                     # um
# inside: small enough that the circuit has to fill his shape (about half of it), not a square
# within him (2026-12-11: at radius 26 it fitted in a square in his middle)
RADIUS_INSIDE = 15
MOUTH_DEG = 45                  # half the mouth's opening


def pacman(cx: float, cy: float, radius: float, pixel: float = PIXEL, mouth_deg: float = MOUTH_DEG) -> list[list[float]]:
    """Pac-Man centred at (cx, cy), facing right, as rectangles [x1, y1, x2, y2] (um)."""
    n = math.ceil(radius / pixel)
    t = math.tan(math.radians(mouth_deg))
    rects = []
    for j in range(-n, n):
        yc = (j + 0.5) * pixel
        row = [(i + 0.5) * pixel for i in range(-n, n)]
        mine = [xc * xc + yc * yc <= radius * radius and not (xc > 0 and abs(yc) < xc * t) for xc in row]
        i = 0
        while i < len(row):
            if not mine[i]:
                i += 1
                continue
            k = i
            while k < len(row) and mine[k]:
                k += 1
            rects.append([round(cx + (i - n) * pixel, 3), round(cy + j * pixel, 3),
                          round(cx + (k - n) * pixel, 3), round(cy + (j + 1) * pixel, 3)])
            i = k
    return rects


def regions(kind: str, rects: list[list[float]], note: str) -> list[dict]:
    return [{"kind": kind, "layers": "all", "bbox": r, "mode": "notify", "note": note} for r in rects]


def write_case(name: str, title: str, note: str, constraints: list[dict]):
    folder = CASES / "misc" / "pacman" / name               # the misc category's pacman group
    folder.mkdir(parents=True, exist_ok=True)
    src = CASES / "4-larger" / "alu8"
    for f in ("design.v", "tb.v"):
        shutil.copyfile(src / f, folder / f)
    case = (src / "case.toml").read_text(encoding="utf-8").splitlines()
    case = [f'title = "{title}"' if line.startswith("title") else line for line in case]
    case.append(f'request_note = "{note}"')
    (folder / "case.toml").write_text("\n".join(case) + "\n", encoding="utf-8")
    (folder / "constraints.json").write_text(json.dumps({"constraints": constraints}, indent=1) + "\n",
                                              encoding="utf-8")
    print(f"{folder}: {len(constraints)} region(s)")


def main():
    write_case(
        "alu8_around_pacman", "8-bit ALU built round a giant Pac-Man",
        "The layout must stay inside the 38 x 38 um square from (11, 11) to (49, 49) (keep-in), and a giant "
        "Pac-Man in its middle (keep-out, drawn as rectangles) may not be entered on any layer: the room left is a "
        "band about 7 um wide round him, so build round him.",
        regions("keepin", [[11, 11, 49, 49]], "the layout's area: a band round Pac-Man")
        + regions("keepout", pacman(30, 30, 12), "Pac-Man"))
    write_case(
        "alu8_inside_pacman", "8-bit ALU built inside a giant Pac-Man",
        "The whole layout must stay inside a giant Pac-Man (keep-in, drawn as rectangles, mouth open to the "
        "right) on every layer.",
        regions("keepin", pacman(30, 30, RADIUS_INSIDE), "Pac-Man"))


if __name__ == "__main__":
    main()

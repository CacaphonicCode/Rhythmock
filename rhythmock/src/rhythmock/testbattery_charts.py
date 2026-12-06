"""Simple charts of a test battery's results (matplotlib), written next to RESULTS.md:

    charts/outcomes.png   per setup (agent program, model, effort, helpers): how many runs
                          were correct, wrong or unfinished
    charts/cases.png      every case against every setup: the result of that run
    charts/minutes.png    per setup: the median minutes of a run
    charts/cpu.png        per setup: the median CPU time of a run on this computer
    charts/tokens.png     per setup: the median tokens of a run (when the program reports them)
    charts/price.png      per setup: the median price of a run at API prices (when it is known)

Colours follow their meaning (green correct, red wrong, amber unfinished) and every
mark also has its words or numbers, so nothing depends on colour alone.
"""
from __future__ import annotations

from pathlib import Path

GOOD, BAD, WAIT = "#0aac23", "#dc3c3d", "#fbb315"      # status colours: correct, wrong, unfinished
BLUE = "#2370cd"                                         # one quantity per chart
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def setup_of(r: dict) -> tuple:
    return (r.get("assistant") or "default", r["model"], r["effort"], bool(r["helpers"]))


def setup_label(s: tuple) -> str:
    agent, model, effort, helpers = s
    return f"{agent} · {model} · {effort} · helpers {'on' if helpers else 'off'}"


def kind(outcome: str | None) -> str:
    o = outcome or "unfinished"
    return "correct" if o.startswith("correct") else "wrong" if o == "wrong" else "unfinished"


def write_charts(folder: Path, results: list[dict]) -> list[Path]:
    """The charts for `results` (results.json's rows) in folder/charts; their paths."""
    if not results:
        return []
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10, "text.color": INK, "axes.labelcolor": INK2, "xtick.color": INK2,
                         "ytick.color": INK, "axes.edgecolor": AXIS, "savefig.facecolor": "white",
                         "axes.facecolor": "white"})
    out = folder / "charts"
    out.mkdir(exist_ok=True)
    setups = sorted({setup_of(r) for r in results}, key=lambda s: (s[0], s[1], s[2], not s[3]))
    labels = [setup_label(s) for s in setups]
    by = {s: [r for r in results if setup_of(r) == s] for s in setups}
    written = []

    def axes(n_rows, title, subtitle):
        fig, ax = plt.subplots(figsize=(9, 1.2 + 0.42 * n_rows))
        ax.set_title(title, loc="left", fontsize=12, fontweight="bold", pad=22)
        ax.text(0, 1.02, subtitle, transform=ax.transAxes, color=INK2, fontsize=9, va="bottom")
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.tick_params(axis="y", length=0)
        return fig, ax

    def save(fig, name):
        fig.tight_layout()
        path = out / name
        fig.savefig(path, dpi=150, bbox_inches="tight", pad_inches=0.15)
        plt.close(fig)
        written.append(path)

    # 1. outcomes per setup
    fig, ax = axes(len(setups), "Results per setup", "graded by rhythmock")
    left = [0] * len(setups)
    for name, colour, ink in (("correct", GOOD, "#ffffff"), ("wrong", BAD, "#ffffff"), ("unfinished", WAIT, "#0b0b0b")):
        counts = [sum(kind(r.get("outcome")) == name for r in by[s]) for s in setups]
        bars = ax.barh(labels, counts, left=left, color=colour, edgecolor="white", linewidth=2, height=0.6, label=name)
        for bar, n in zip(bars, counts):
            if n:
                ax.text(bar.get_x() + bar.get_width() / 2, bar.get_y() + bar.get_height() / 2, str(n),
                        ha="center", va="center", color=ink, fontsize=9, fontweight="bold")
        left = [a + b for a, b in zip(left, counts)]
    ax.invert_yaxis()
    ax.set_xlabel("runs")
    ax.xaxis.get_major_locator().set_params(integer=True)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1.0), ncol=3, frameon=False, fontsize=9, borderaxespad=0)
    save(fig, "outcomes.png")

    # 2. every case against every setup
    cases = sorted({(r["category"], r["case"]) for r in results})
    if len(setups) and len(cases):
        fig, ax = plt.subplots(figsize=(2.6 + 1.6 * len(setups), 1.4 + 0.32 * len(cases)))
        ax.set_title("Every case, every setup", loc="left", fontsize=12, fontweight="bold")
        cell = {(r["case"], setup_of(r)): r for r in results}
        mark = {"correct": ("✓", GOOD, "#ffffff"), "wrong": ("✗", BAD, "#ffffff"), "unfinished": ("–", WAIT, "#0b0b0b")}
        for i, (_, case) in enumerate(cases):
            for j, s in enumerate(setups):
                r = cell.get((case, s))
                if not r:
                    ax.add_patch(plt.Rectangle((j, i), 1, 1, facecolor="#f3f3f3", edgecolor="white", linewidth=2))
                    continue
                k = kind(r.get("outcome"))
                sym, colour, ink = mark[k]
                text = sym if not (k == "correct" and r.get("outcome") != "correct") else sym + " bounded"
                ax.add_patch(plt.Rectangle((j, i), 1, 1, facecolor=colour, edgecolor="white", linewidth=2))
                ax.text(j + 0.5, i + 0.5, text, ha="center", va="center", color=ink, fontsize=9, fontweight="bold")
        ax.set_xlim(0, len(setups))
        ax.set_ylim(len(cases), 0)
        ax.set_yticks([i + 0.5 for i in range(len(cases))], [f"{c} ({cat})" for cat, c in cases], fontsize=9)
        ax.set_xticks([j + 0.5 for j in range(len(setups))], [setup_label(s).replace(" · ", "\n") for s in setups],
                      fontsize=8)
        ax.xaxis.tick_top()
        ax.tick_params(length=0)
        for side in ax.spines.values():
            side.set_visible(False)
        ax.text(0, -0.02, "✓ correct   ✗ wrong   – unfinished   (bounded: proven for a number of clock cycles only)",
                transform=ax.transAxes, color=INK2, fontsize=8, va="top")
        save(fig, "cases.png")

    # 3. and 4. medians per setup, one quantity per chart
    def median(xs):
        xs = sorted(x for x in xs if x is not None)
        return xs[len(xs) // 2] if xs else None

    for name, title, unit, value in (
            ("minutes.png", "Minutes per run", "the median run, start to end", lambda r: r.get("minutes")),
            ("cpu.png", "CPU time per run", "the median run, in seconds of processor time on this computer",
             lambda r: r.get("cpu_seconds")),
            ("tokens.png", "Tokens per run", "the median run, in thousands, as the agent program reports them",
             lambda r: r.get("tokens") / 1000 if r.get("tokens") is not None else None),
            ("price.png", "Price per run (USD)", "the median run, at the provider's API prices (see RESULTS.md)",
             lambda r: r.get("price_usd"))):
        values = [median(value(r) for r in by[s]) for s in setups]
        if all(v is None for v in values):
            continue
        fig, ax = axes(len(setups), title, unit)
        shown = [v or 0 for v in values]
        bars = ax.barh(labels, shown, color=BLUE, height=0.6)
        for bar, v in zip(bars, values):
            ax.text(bar.get_width(), bar.get_y() + bar.get_height() / 2,
                    "  no data" if v is None else f"  ${v:.2f}" if name == "price.png"
                    else f"  {v:.0f}" if v >= 10 else f"  {v:.1f}",
                    va="center", color=INK, fontsize=9)
        ax.invert_yaxis()
        ax.grid(axis="x", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.set_xlim(0, max(shown) * 1.15 or 1)
        save(fig, name)
    return written

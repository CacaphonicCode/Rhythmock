"""What an agent run would cost at the provider's API prices.

A program that reports its own price (Claude Code's total_cost_usd, OpenCode's cost per
step) is taken at its word: it knows the exact model and how its cache was written.
Otherwise the run's tokens (agentlog: input, read from and written to the cache, output)
are priced from the price list: USER-DATA/agents/prices.toml when the owner has made one,
else prices.default.toml beside it. A model without a price gives no price, and says so.
"""
from __future__ import annotations

import tomllib
from pathlib import Path


def price_file() -> Path:
    """The owner's own price list (USER-DATA/agents/prices.toml) when it exists, else the
    default one that comes with rhythmock (committed, like assistants.default.toml)."""
    from .userdata import FOLDER, PROJECT, user_data
    own = user_data() / "agents" / "prices.toml"
    return own if own.exists() else PROJECT / FOLDER / "agents" / "prices.default.toml"


def _load(path: Path | None) -> dict:
    try:
        return tomllib.loads((path or price_file()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def table(path: Path | None = None) -> dict[str, dict]:
    """{name: prices}, every name in `also` included."""
    out = {}
    for name, p in _load(path).get("model", {}).items():
        for n in [name, *p.get("also", [])]:
            out[n.lower()] = {**p, "name": name}
    return out


def program_defaults(path: Path | None = None) -> dict[str, dict]:
    """{output format: {"model": ..., "note": ...}}: the model a program uses when the run names
    none and the program does not report it (an estimate, said as such in the price's "how")."""
    return _load(path).get("program_default", {})


def find(names: list[str | None], prices: dict[str, dict]) -> dict | None:
    """The prices of the first name listed: the exact name, else one the name starts with
    (a dated id such as claude-opus-5-5-20261101)."""
    for n in [str(x).lower() for x in names if x and str(x).lower() not in ("default", "auto", "standard")]:
        if n in prices:
            return prices[n]
        longest = max((k for k in prices if n.startswith(k + "-")), key=len, default=None)
        if longest:
            return prices[longest]
    return None


def price(tokens: dict | None, models: list[str | None], output_format: str | None = None,
          prices: dict[str, dict] | None = None, defaults: dict[str, dict] | None = None) -> dict:
    """{"usd": the run's price or None, "how": where it comes from}. `models`: the names
    to look up, the one the program reported first, then the one chosen for the run."""
    t = tokens or {}
    if t.get("cost_usd") is not None:
        return {"usd": round(float(t["cost_usd"]), 4), "how": "reported by the agent program"}
    if not t.get("reported"):
        return {"usd": None, "how": "the program does not report its tokens"}
    from .agentlog import same_basis
    t = same_basis(t)
    prices = table() if prices is None else prices
    estimate = ""
    p = find(models, prices)
    if p is None and not any(m and str(m).lower() not in ("default", "auto", "standard") for m in models):
        d = (program_defaults() if defaults is None else defaults).get(output_format or "")
        if d and find([d.get("model")], prices):
            p = find([d["model"]], prices)
            estimate = f"; an estimate: the run names no model, so {d['model']} is assumed ({d.get('note', '')})"
    if p is None:
        named = next((m for m in models if m), None)
        return {"usd": None, "how": f"no price for the model {named or '(the program default)'!r} in "
                                    f"{price_file().name} (add one to USER-DATA/agents/prices.toml)"}
    read, write = t.get("cache_read") or 0, t.get("cache_write") or 0
    write_1h = ((t.get("raw") or {}).get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0 \
        if isinstance(t.get("raw"), dict) else 0
    fresh = max(0, (t.get("input") or 0) - read - write)
    out = (t.get("output") or 0) + ((t.get("reasoning") or 0) if output_format == "gemini-stream-json" else 0)
    per = lambda k: p.get(k, p["input"]) / 1e6
    usd = (fresh * p["input"] / 1e6 + read * per("cache_read") + (write - write_1h) * per("cache_write")
           + write_1h * p.get("cache_write_1h", p.get("cache_write", p["input"])) / 1e6 + out * p["output"] / 1e6)
    return {"usd": round(usd, 4), "how": f"tokens x the prices of {p['name']} ({price_file().name}){estimate}"}

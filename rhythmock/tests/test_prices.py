"""A run's price at the provider's API prices (prices.py): the program's own figure when it
gives one, else its tokens at the prices in the price list."""
import pytest

from rhythmock import prices

TABLE = {"claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_read": 0.2, "cache_write": 5.0,
                             "cache_write_1h": 8.0, "name": "claude-opus-5-5"},
         "opus": {"input": 4.0, "output": 20.0, "cache_read": 0.2, "cache_write": 5.0, "cache_write_1h": 8.0,
                  "name": "claude-opus-5-5"},
         "gpt-x": {"input": 1.0, "output": 10.0, "name": "gpt-x"}}

# An Opus run of the 2026-12-05 trial, as Claude Code reported it: $0.8192328 for these tokens
OPUS_RUN = {"input": 748611, "cache_read": 692704, "cache_write": 55871, "output": 11679, "reasoning": 1142,
            "total": 760290, "reported": True,
            "raw": {"input_tokens": 36, "cache_creation": {"ephemeral_1h_input_tokens": 55871,
                                                           "ephemeral_5m_input_tokens": 0}}}


def test_the_program_s_own_price_is_taken_at_its_word():
    assert prices.price({**OPUS_RUN, "cost_usd": 0.8192328}, ["opus"], prices=TABLE) == \
        {"usd": 0.8192, "how": "reported by the agent program"}


def test_tokens_are_priced_from_the_list_as_the_provider_does():
    """The same run without the program's figure comes to the same price: fresh input, cache
    reads, the 1-hour cache writes and output, each at its own price."""
    p = prices.price(OPUS_RUN, [None, "opus"], prices=TABLE)
    assert p["usd"] == pytest.approx(0.8192, abs=1e-4) and "claude-opus-5-5" in p["how"]


def test_the_model_the_program_reported_comes_first_and_a_dated_id_finds_its_prices():
    t = {"input": 1_000_000, "cache_read": 0, "output": 100_000, "reported": True}
    assert prices.price(t, ["gpt-x-2026-11-01", "opus"], prices=TABLE)["usd"] == pytest.approx(1.0 + 1.0)
    assert prices.price(t, [None, "gpt-x"], prices=TABLE)["usd"] == pytest.approx(2.0)


def test_no_price_without_tokens_or_without_the_model_in_the_list():
    assert prices.price(None, ["opus"], prices=TABLE)["usd"] is None
    p = prices.price({"input": 10, "output": 10, "reported": True}, [None, "default"], prices=TABLE)
    assert p["usd"] is None and "prices.toml" in p["how"]


def test_the_default_list_has_claude_s_models_under_their_short_names_too():
    t = prices.table(prices.price_file())
    for name in ("fable", "opus", "sonnet", "haiku", "claude-sonnet-5-5"):
        assert t[name]["input"] > 0 and t[name]["output"] > t[name]["input"]


# A Codex run (gpt-6.2-sol, imported battery 2026-12-09) and an Antigravity run (no model named,
# imported battery 2026-12-12), as their programs reported them; Antigravity's record as saved
# before its tokens were put on the same basis as the others.
CODEX_RUN = {"input": 2529973, "cache_read": 2487552, "cache_write": None, "output": 5640, "reasoning": 540,
             "total": 2535613, "reported": True, "how": "sum of Codex's 1 turn.completed record(s)"}
ANTIGRAVITY_RUN = {"input": 73862, "cache_read": 618983, "output": 14786, "reasoning": 6851, "total": 88648,
                   "reported": True, "how": "Antigravity's result record",
                   "raw": {"input_tokens": 73862, "output_tokens": 14786, "thinking_tokens": 6851,
                           "cache_read_tokens": 618983, "total_tokens": 88648}}


def test_a_codex_run_is_priced_from_the_list():
    p = prices.price(CODEX_RUN, [None, "gpt-6.2-sol"], "codex-json")
    assert p["usd"] == pytest.approx(42421 * 2e-6 + 2487552 * 0.1e-6 + 5640 * 10e-6, abs=1e-4)
    assert "estimate" not in p["how"]


def test_antigravity_tokens_are_counted_like_the_other_programs():
    """Its input leaves out the cache reads and its total the thinking: both are added in,
    once (a corrected record is not corrected again)."""
    from rhythmock.agentlog import same_basis
    t = same_basis(ANTIGRAVITY_RUN)
    assert (t["input"], t["output"], t["total"]) == (73862 + 618983, 14786 + 6851, 73862 + 618983 + 14786 + 6851)
    assert same_basis(t) == t and same_basis(CODEX_RUN) is CODEX_RUN


def test_a_run_naming_no_model_is_priced_at_the_program_s_default_as_an_estimate():
    p = prices.price(ANTIGRAVITY_RUN, [None, "default"], "antigravity-stream-json")
    assert p["usd"] == pytest.approx(73862 * 3e-6 + 618983 * 0.15e-6 + (14786 + 6851) * 15e-6, abs=1e-4)
    assert "an estimate" in p["how"] and "gemini-4-neon" in p["how"]
    # a program without a default in the list still gives no price, and says so
    assert prices.price(CODEX_RUN, [None, "default"], "codex-json")["usd"] is None


def test_the_default_list_prices_the_models_other_programs_were_tested_with():
    t = prices.table(prices.price_file())
    for name in ("gpt-6.2-sol", "gpt-5.6-sol", "gemini-4-neon", "gemini-4-hydrogen"):
        assert t[name]["input"] > 0 and t[name]["output"] > t[name]["input"] > t[name]["cache_read"]

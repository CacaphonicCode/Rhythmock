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

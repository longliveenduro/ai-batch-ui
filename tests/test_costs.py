"""Tests der geschätzten Kosten eines Laufs (Issue #39): die Rechnung aus Token und Preisen, die Texte und die Anzeige
im Tab „Jobs und Ergebnisse“. Die Preisdatei conf/prices.toml prüft tests/test_pricefile.py.

Die Preise sind die der Tabelle der App (Stand PRICES_AS_OF). Die erwarteten Beträge sind von Hand nachgerechnet, nicht
mit dem Code der App: Gemini Carbon kostet vor dem 01.12.2026 im Standardtarif 2 USD Eingabe, 10 USD Ausgabe und 0,10
USD Cache je 1 Mio. Token, danach das Doppelte. Ein Beispiel mit 1 Mio. Eingabe-Token (400.000 davon aus dem Cache) und
300.000 Ausgabe-Token (Denken und Antwort): 600.000 × 2 + 400.000 × 0,10 + 300.000 × 10 = 4,24 USD, als Batch die
Hälfte.
"""
from datetime import date
from decimal import Decimal as D

import pytest

from fakes import make_claude_message, make_interaction
from helpers import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    TAB_JOBS,
    background_entry,
    batch_entry,
    captions,
    finished_background,
    finished_batch,
    finished_claude_batch,
    finished_openai_background,
    finished_openai_batch,
    new_app,
    row,
    sync_entry,
    write_history,
)

ui = pytest.mark.ui
BEFORE, CHANGE = date(2026, 11, 20), date(2026, 12, 1)  # Tag vor dem Preiswechsel bei Gemini 4 und sein erster Tag
CREATED_BEFORE = "2026-10-19T14:38:00"  # Start vor dem Preiswechsel (das Datum der Beispiel-Einträge in helpers)
CREATED_AFTER = "2026-12-02T09:00:00"
TOKENS = {"in": 1_000_000, "cached": 400_000, "think": 100_000, "out": 200_000}  # siehe oben: 4,24 USD, Batch 2,12 USD
NO_TOKENS = {"in": 0, "cached": 0, "think": 0, "out": 0}


def with_rows(entry, *rows):
    entry["rows"] = list(rows)
    return entry


@pytest.fixture
def claude_row(app):
    """claude_row(input_tokens=…, …) liefert die Zeile, die der Parser der App aus einer Claude-Antwort baut, mit den
    rohen Nutzungsdaten (die Argumente sind die von fakes.make_claude_message)."""
    def make(**message):
        line = {"custom_id": "prompt-1", "result": {"type": "succeeded", "message": make_claude_message(**message)}}
        return app.parse_claude_line(line, {"prompt-1": "Eins"})
    return make


def cost_captions(at):
    """Die Zeilen zu den Kosten eines Laufs im Tab „Jobs und Ergebnisse“ (die Summe oder der Hinweis ohne Preis)."""
    return [c for c in at.caption if c.value.startswith(("Geschätzte Kosten", "Kosten: "))]


# ---------- Preis einer Stufe, Preistag ----------
def test_the_tier_follows_the_length_of_the_prompt_and_the_day(pricing):
    table = pricing.current_prices().table

    def tier(provider, key, day, tokens):
        return pricing.price_tier(table, provider, key, day, tokens)

    assert tier(PROVIDER_OPENAI, "gpt-6-astra", BEFORE, 0) == (D("10"), D("50"), D("1"))
    assert tier(PROVIDER_OPENAI, "gpt-6-astra", BEFORE, 272_000) == (D("10"), D("50"), D("1"))  # die Grenze gehört dazu
    assert tier(PROVIDER_OPENAI, "gpt-6-astra", BEFORE, 272_001) == (D("20"), D("75"), D("2"))
    assert tier(PROVIDER_CLAUDE, "claude-haiku-5-5", BEFORE, 100_001) == (D("0.50"), D("2.50"), D("0.05"))
    assert tier(PROVIDER_GEMINI, "gemini-4-carbon", BEFORE, 5_000_000) == (D("2"), D("10"), D("0.10"))  # keine Stufen
    assert tier(PROVIDER_GEMINI, "gemini-4-carbon", CHANGE, 10) == (D("4"), D("20"), D("0.20"))


@pytest.mark.parametrize("created, expected", [
    ("2026-10-19T14:38:00", date(2026, 10, 19)), ("2026-11-30T23:59:59", date(2026, 11, 30)),
    ("2026-10-19", date(2026, 10, 19)), (None, date(2026, 12, 15)), ("", date(2026, 12, 15)),
    ("gestern", date(2026, 12, 15)), (5, date(2026, 12, 15)),
])
def test_the_prices_of_the_start_day_apply(pricing, created, expected):
    assert pricing.run_day(created) == expected  # ohne lesbaren Start gilt heute (in den Tests der 15.12.2026)


# ---------- Rechnung ----------
def test_a_gemini_batch_costs_half_the_standard_price_and_is_compared_with_the_background_mode(app):
    costs = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-carbon", CREATED_BEFORE, [row(**TOKENS)])
    assert costs["model"] == "gemini-4-carbon" and costs["day"] == date(2026, 10, 19) and costs["custom"] is False
    assert costs["rows"] == {"prompt-1": D("2.12")} and costs["total"] == D("2.12")
    assert costs["phrase"] == "als Batch" and costs["other"] == ("Im Hintergrund-Modus", D("4.24"))


def test_a_background_run_costs_the_standard_price_and_is_compared_with_the_batch(app):
    costs = app.run_costs(PROVIDER_GEMINI, "background", "gemini-4-carbon", CREATED_BEFORE, [row(**TOKENS)])
    assert costs["total"] == D("4.24") and costs["phrase"] == "im Hintergrund-Modus (Standardpreis)"
    assert costs["other"] == ("Als Batch", D("2.12"))


def test_gemini_helium_run_costs_batch_and_background(app):
    # 600.000 frisch × 1,50 + 400.000 Cache × 0,075 + 300.000 Ausgabe × 7,50 = 3,18 USD Standard, 1,59 USD Batch
    costs = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-helium", CREATED_AFTER, [row(**TOKENS)])
    assert costs["model"] == "gemini-helium" and costs["total"] == D("1.59")
    assert costs["other"] == ("Im Hintergrund-Modus", D("3.18"))


def test_the_older_synchronous_mode_costs_the_standard_price_without_a_comparison(app):
    costs = app.run_costs(PROVIDER_GEMINI, "sync", "gemini-4-carbon", CREATED_BEFORE, [row(**TOKENS)])
    assert costs["total"] == D("4.24") and costs["phrase"] == "zum Standardpreis (älterer synchroner Lauf)"
    assert costs["other"] is None
    unknown = app.run_costs(PROVIDER_GEMINI, "gibt-es-nicht", "gemini-4-carbon", CREATED_BEFORE, [row(**TOKENS)])
    assert unknown["total"] == D("2.12") and unknown["other"] is None  # eine unbekannte Betriebsart: wie ein Batch


def test_the_price_of_the_start_day_applies_also_after_a_price_change(app):
    rows = [row(**TOKENS)]

    def run(created):
        return app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-carbon", created, rows)

    assert run("2026-11-30T23:59:59")["total"] == D("2.12")  # der letzte Tag des alten Preises: auch heute (15.12.)
    assert run("2026-12-01T00:00:00")["total"] == D("4.24") and run("2026-12-01T00:00:00")["other"][1] == D("8.48")
    assert run(CREATED_AFTER)["total"] == D("4.24")
    assert run(None)["total"] == D("4.24") and run("kaputt")["total"] == D("4.24")  # ohne Start gilt heute: neuer Preis


def test_an_openai_batch_has_tiers_and_compares_with_the_background_mode_at_the_standard_price(app):
    short = row(**{"in": 100_000, "cached": 40_000, "think": 10_000, "out": 5_000})
    # 60.000 × 10 + 40.000 × 1 + 15.000 × 50 = 1,39 USD, als Batch 0,695 (Issue #123: Hintergrund ohne Rabatt)
    costs = app.run_costs(PROVIDER_OPENAI, "batch", "gpt-6-astra", CREATED_BEFORE, [short])
    assert costs["total"] == D("0.695") and costs["phrase"] == "als Batch"
    assert costs["other"] == ("Im Hintergrund-Modus", D("1.39"))
    for tokens, expected in [(272_000, D("1.36")), (272_001, D("2.72001"))]:  # 272.000 × 10 / 2, 272.001 × 20 / 2
        long = row(**{"in": tokens, "cached": 0, "think": 0, "out": 0})
        assert app.run_costs(PROVIDER_OPENAI, "batch", "gpt-6-astra", CREATED_BEFORE, [long])["total"] == expected


def test_gpt_6_3_astra_batch_uses_the_lower_frontier_tiers(app):
    short = row(**{"in": 100_000, "cached": 40_000, "think": 10_000, "out": 5_000})
    # 60.000 × 8 + 40.000 × 0,40 + 15.000 × 40 = 1,096 USD, als Batch 0,548
    costs = app.run_costs(PROVIDER_OPENAI, "batch", "gpt-6.3-astra", CREATED_AFTER, [short])
    assert costs["model"] == "gpt-6.3-astra" and costs["total"] == D("0.548")
    assert costs["other"] == ("Im Hintergrund-Modus", D("1.096"))
    for tokens, expected in [(272_000, D("1.088")), (272_001, D("2.176008"))]:  # 272.000 × 8 / 2, 272.001 × 16 / 2
        long = row(**{"in": tokens, "cached": 0, "think": 0, "out": 0})
        assert app.run_costs(PROVIDER_OPENAI, "batch", "gpt-6.3-astra", CREATED_AFTER, [long])["total"] == expected


def test_retired_models_keep_historical_run_costs(app):
    rows = [row(**TOKENS)]
    argon_before = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-argon", "2026-11-30T23:59:59", rows)
    assert argon_before["model"] == "gemini-4-argon" and argon_before["total"] == D("2.12")
    assert argon_before["other"][1] == D("4.24") and argon_before["custom"] is False
    argon_after = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-argon", "2026-12-01T00:00:00", rows)
    assert argon_after["model"] == "gemini-4-argon" and argon_after["total"] == D("4.24")
    assert argon_after["other"][1] == D("8.48") and argon_after["custom"] is False
    short = row(**{"in": 100_000, "cached": 40_000, "think": 10_000, "out": 5_000})
    astra = app.run_costs(PROVIDER_OPENAI, "batch", "gpt-6.2-astra-2026-11-01", CREATED_BEFORE, [short])
    assert astra["model"] == "gpt-6.2-astra" and astra["total"] == D("0.548") and astra["custom"] is False
    for tokens, expected in [(272_000, D("1.088")), (272_001, D("2.176008"))]:
        long = row(**{"in": tokens, "cached": 0, "think": 0, "out": 0})
        assert app.run_costs(PROVIDER_OPENAI, "batch", "gpt-6.2-astra", CREATED_BEFORE, [long])["total"] == expected


def test_a_claude_batch_includes_writing_to_the_cache(app, claude_row):
    # 10.000 neu, 80.000 aus dem Cache, 5.000 in den Cache geschrieben, 30.000 Ausgabe (12.000 davon Denken).
    # Das Schreiben mit einer Stunde Lebensdauer kostet das Doppelte der Eingabe: 10.000 × 2 + 5.000 × 2 × 2
    # + 80.000 × 0,10 + 30.000 × 10 = 0,348 USD, als Batch 0,174
    r = claude_row(input_tokens=10_000, cache_read=80_000, cache_creation=5_000, thinking=12_000, output=30_000)
    assert (r["in"], r["cached"], r["think"], r["out"]) == (95_000, 80_000, 12_000, 18_000)
    costs = app.run_costs(PROVIDER_CLAUDE, "batch", "claude-sonnet-5-5", CREATED_BEFORE, [r])
    assert costs["total"] == D("0.174") and costs["other"] is None
    # ohne das Schreiben in den Cache: 10.000 × 2 + 80.000 × 0,10 + 30.000 × 10 = 0,328, als Batch 0,164
    plain = claude_row(input_tokens=10_000, cache_read=80_000, cache_creation=0, thinking=12_000, output=30_000)
    assert app.run_costs(PROVIDER_CLAUDE, "batch", "claude-sonnet-5-5", CREATED_BEFORE, [plain])["total"] == D("0.164")


def test_claude_splits_the_cache_writes_by_their_lifetime(app, claude_row):
    r = claude_row(input_tokens=10_000, cache_read=80_000, cache_creation=5_000, thinking=12_000, output=30_000)

    def total():
        return app.run_costs(PROVIDER_CLAUDE, "batch", "claude-sonnet-5-5", CREATED_BEFORE, [r])["total"]

    # fünf Minuten kosten das 1,25-fache, eine Stunde das Doppelte der Eingabe:
    # 10.000 × 2 + (2.000 × 1,25 + 3.000 × 2) × 2 + 80.000 × 0,10 + 300.000 = 0,345, als Batch 0,1725
    r["usage"]["cache_creation"] = {"ephemeral_5m_input_tokens": 2_000, "ephemeral_1h_input_tokens": 3_000}
    assert total() == D("0.1725")
    # der Rest zählt mit CLAUDE_CACHE_TTL (1 Stunde)
    r["usage"]["cache_creation"] = {"ephemeral_5m_input_tokens": 2_000}
    assert total() == D("0.1725")
    r["usage"]["cache_creation"] = {"ephemeral_5m_input_tokens": 5_000}  # alles mit fünf Minuten: 6.250 × 2 = 12.500
    assert total() == D("0.17025")  # (20.000 + 12.500 + 8.000 + 300.000) / 1 Mio. / 2


def test_tool_use_tokens_cost_the_full_input_price_without_a_cache_discount(app):
    """Issue #137: Googles Preisseite rechnet die Ergebnisse der Code-Ausführung, die das Modell erneut liest, als
    Eingabe ab. Sie stehen nicht in „Eingabe“ der Zeile und haben keinen Cache-Preis. Carbon vor dem 01.12.2026:
    600.000 × 2 + 100.000 Werkzeug × 2 + 400.000 Cache × 0,10 + 300.000 × 10 = 4,44 USD (4,24 ohne Werkzeug), als
    Batch 2,22."""
    costs = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-carbon", CREATED_BEFORE, [row(tool=100_000, **TOKENS)])
    assert costs["total"] == D("2.22") and costs["other"] == ("Im Hintergrund-Modus", D("4.44"))


def test_the_real_usage_of_issue_131_is_read_and_costs_what_the_tool_tokens_cost(app):
    """Echte Nutzungsdaten aus Issue #131 (gemini-4-hydrogen, 18.12.2026: 1,50 USD Eingabe, 7,50 USD Ausgabe je 1 Mio.).
    Hintergrund: (256 + 2.908) × 1,50 + (152 + 137) × 7,50 = 6.913,50 → 0,0069135 USD zum Standardpreis, Batch die
    Hälfte. Vorher zählten nur die 256: 0,0025515 USD, also gut ein Drittel. Batch (prompt-1, nur die im Issue
    genannten Felder): (215 + 1.660) × 1,50 = 2.812,50 → 0,0028125 USD, als Batch 0,00140625."""
    background = app.parse_interaction(
        make_interaction("Text", model="gemini-4-hydrogen", input_tokens=256, thoughts=152, output=137, tool_use=2908),
        "prompt-1", {})
    costs = app.run_costs(PROVIDER_GEMINI, "background", "gemini-4-hydrogen", CREATED_AFTER, [background])
    assert costs["total"] == D("0.0069135") and costs["other"] == ("Als Batch", D("0.00345675"))
    line = {"key": "prompt-1", "response": {"candidates": [{"content": {"parts": [{"text": "Hier"}]},
                                                            "finishReason": "STOP"}],
                                            "usageMetadata": {"promptTokenCount": 215, "toolUsePromptTokenCount": 1660,
                                                              "toolUsePromptTokensDetails": [
                                                                  {"modality": "TEXT", "tokenCount": 579},
                                                                  {"modality": "IMAGE", "tokenCount": 1081}]},
                                            "modelVersion": "gemini-4-hydrogen"}}
    batch = app.parse_line(line, {})
    assert (batch["in"], batch["tool"]) == (215, 1660)
    costs = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-hydrogen", CREATED_AFTER, [batch])
    assert costs["total"] == D("0.00140625") and costs["other"] == ("Im Hintergrund-Modus", D("0.0028125"))


def test_a_row_with_only_tool_use_tokens_still_costs_and_odd_values_count_nothing(app):
    only_tool = row(**{**NO_TOKENS, "tool": 1_000_000})  # z. B. blockiert, nachdem die Code-Ausführung schon lief
    values = [None, True, -5, "viel", 2.5]
    odd = [row(key=f"prompt-{n}", **{**NO_TOKENS, "tool": value}) for n, value in enumerate(values, 2)]
    costs = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-carbon", CREATED_BEFORE, [only_tool, *odd])
    assert costs["rows"] == {"prompt-1": D("1")}  # 1 Mio. × 2 USD / 2; die Zeilen mit Unsinn zählen nichts


def test_the_price_tier_follows_the_prompt_and_not_the_tool_use_tokens(app):
    # Haiku bis 100.000 Token Prompt: (90.000 + 20.000 Werkzeug) × 0,10 = 0,011 USD, als Batch 0,0055. Zählten die
    # Werkzeug-Token zur Länge des Prompts, gälte die zweite Stufe (0,50).
    r = row(**{"in": 90_000, "cached": 0, "think": 0, "out": 0, "tool": 20_000})
    assert app.run_costs(PROVIDER_CLAUDE, "batch", "claude-haiku-5-5", CREATED_BEFORE, [r])["total"] == D("0.0055")


def test_rows_without_tool_use_tokens_cost_what_they_always_cost(app):
    plain = row(**TOKENS)
    with_zero = row(tool=0, **TOKENS)
    for provider, model in [(PROVIDER_GEMINI, "gemini-4-carbon"), (PROVIDER_CLAUDE, "claude-sonnet-5-5")]:
        assert (app.run_costs(provider, "batch", model, CREATED_BEFORE, [plain])["total"]
                == app.run_costs(provider, "batch", model, CREATED_BEFORE, [with_zero])["total"])
    assert app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-carbon", CREATED_BEFORE, [plain])["total"] == D("2.12")


def test_only_claude_has_a_price_for_writing_to_the_cache(app):
    # Bei Gemini und OpenAI steht das Schreiben nicht in den Nutzungsdaten und zählt dort nicht.
    tokens = {"in": 95_000, "cached": 80_000, "think": 0, "out": 0}
    with_usage = row(usage={"cache_creation_input_tokens": 5_000}, **tokens)
    without_usage = row(usage={}, **tokens)
    for provider, model in [(PROVIDER_GEMINI, "gemini-4-carbon"), (PROVIDER_OPENAI, "gpt-6-astra")]:
        assert (app.run_costs(provider, "batch", model, CREATED_BEFORE, [with_usage])["total"]
                == app.run_costs(provider, "batch", model, CREATED_BEFORE, [without_usage])["total"])
    assert (app.run_costs(PROVIDER_CLAUDE, "batch", "claude-sonnet-5-5", CREATED_BEFORE, [with_usage])["total"]
            != app.run_costs(PROVIDER_CLAUDE, "batch", "claude-sonnet-5-5", CREATED_BEFORE, [without_usage])["total"])


def test_a_claude_model_with_tiers_uses_the_tier_of_the_prompt(app):
    # Haiku über 100.000 Token: 150.000 × 0,50 + 10.000 × 2,50 = 0,10 USD, als Batch 0,05
    r = row(**{"in": 150_000, "cached": 0, "think": 0, "out": 10_000})
    assert app.run_costs(PROVIDER_CLAUDE, "batch", "claude-haiku-5-5", CREATED_BEFORE, [r])["total"] == D("0.05")


def test_the_total_is_the_sum_of_the_rows_and_rows_without_tokens_are_left_out(app):
    rows = [row(**TOKENS),
            row(key="prompt-2", text="", error="Blockiert", **NO_TOKENS),
            row(key="prompt-3", **{"in": 1_000_000, "cached": 0, "think": 0, "out": 0})]
    costs = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-carbon", CREATED_BEFORE, rows)
    assert costs["rows"] == {"prompt-1": D("2.12"), "prompt-3": D("1")}  # der Fehler hat keine Token, also keine Kosten
    assert costs["total"] == sum(costs["rows"].values()) == D("3.12")
    assert costs["other"] == ("Im Hintergrund-Modus", D("6.24"))


def test_rows_of_older_runs_and_odd_values_do_not_break_the_calculation(app):
    minimal = {"key": "prompt-1", "prompt": "Eins", "text": "Alt", "error": None, "in": 1_000_000, "cached": 0,
               "think": 0, "out": 0}  # ohne model, finish, usage
    odd = {"key": "prompt-2", "in": None, "cached": True, "think": -5, "out": "viel", "usage": "kaputt"}
    costs = app.run_costs(PROVIDER_CLAUDE, "batch", "claude-sonnet-5-5", CREATED_BEFORE, [minimal, odd])
    assert costs["rows"] == {"prompt-1": D("1")}  # 1 Mio. × 2 USD / 2; die Zeile mit Unsinn zählt nichts
    wrong_usage = {**minimal, "usage": ["kein", "dict"]}
    assert app.run_costs(PROVIDER_CLAUDE, "batch", "claude-sonnet-5-5", CREATED_BEFORE,
                         [wrong_usage])["total"] == D("1")
    assert app.run_costs(PROVIDER_CLAUDE, "batch", "claude-sonnet-5-5", CREATED_BEFORE, [])["total"] == D("0")


def test_the_model_is_taken_from_the_entry_then_from_what_the_api_reported(app):
    r = row(model="claude-sonnet-5-5", **TOKENS)

    def find(model, api_model=None, rows=(r,)):
        return app.run_costs(PROVIDER_CLAUDE, "batch", model, CREATED_BEFORE, list(rows), api_model)

    assert find("claude-sonnet-5-5")["model"] == "claude-sonnet-5-5"
    assert find("Claude-Sonnet-5-5-2026-09-01")["model"] == "claude-sonnet-5-5"  # Schreibweise und Stand
    assert find("claude-sonnet-latest", "claude-sonnet-5-5")["model"] == "claude-sonnet-5-5"  # Alias: Name der API
    assert find("claude-sonnet-latest", None)["model"] == "claude-sonnet-5-5"  # und sonst der Name in der Zeile
    assert find("claude-sonnet-latest", rows=[row(model="unbekannt", **TOKENS)]) is None
    assert find("", None, rows=[]) is None and find(None, None, rows=[]) is None
    assert app.run_costs(PROVIDER_GEMINI, "batch", "claude-sonnet-5-5", CREATED_BEFORE, [r]) is None  # anderer Anbieter


def test_the_constants_fit_together(app, pricing):
    assert app.CLAUDE_CACHE_TTL in app.CLAUDE_CACHE_WRITE  # ändert sich die Lebensdauer, braucht sie einen Faktor
    assert set(app.KINDS) == {"batch", "background", "sync"}  # die Betriebsarten von providers.entry_mode()
    assert {app.entry_mode(e) for e in (batch_entry(), background_entry(), sync_entry())} == set(app.KINDS)
    assert app.KINDS["batch"][1] == pricing.BATCH_FACTOR and app.KINDS["background"][1] == D(1)
    assert set(app.COMPARISON) == {"batch", "background"} and app.MILLION == 1_000_000


# ---------- Texte ----------
@pytest.mark.parametrize("value, expected", [
    (D("0"), "0,00"), (D("2.12"), "2,12"), (D("0.1725"), "0,1725"), (D("0.0001"), "0,0001"),
    (D("0.00004"), "< 0,0001"), (D("12.34567"), "12,3457"), (D("1000"), "1000,00"), (D("0.695"), "0,695"),
])
def test_amounts_are_written_in_the_german_format(app, value, expected):
    assert app.cost_text(value) == expected


def test_the_sentences_name_the_kind_and_the_comparison(app):
    def run(provider, mode, model, rows=None):
        return app.run_costs(provider, mode, model, CREATED_BEFORE, rows or [row(**TOKENS)])

    short = row(**{"in": 100_000, "cached": 40_000, "think": 10_000, "out": 5_000})
    texts = [
        app.run_cost_text(run(PROVIDER_GEMINI, "batch", "gemini-4-carbon"), 1, 1),
        app.run_cost_text(run(PROVIDER_GEMINI, "background", "gemini-4-carbon"), 1, 1),
        app.run_cost_text(run(PROVIDER_GEMINI, "sync", "gemini-4-carbon"), 1, 1),
        app.run_cost_text(run(PROVIDER_OPENAI, "batch", "gpt-6-astra", [short]), 1, 1),
        app.run_cost_text(run(PROVIDER_OPENAI, "background", "gpt-6-astra", [short]), 1, 1),
        app.run_cost_text(run(PROVIDER_GEMINI, "batch", "gemini-4-carbon"), 1, 3),
    ]
    assert texts == [
        "Geschätzte Kosten: 2,12 USD als Batch. Im Hintergrund-Modus wären es bei gleichen Token 4,24 USD.",
        "Geschätzte Kosten: 4,24 USD im Hintergrund-Modus (Standardpreis). "
        "Als Batch wären es bei gleichen Token 2,12 USD.",
        "Geschätzte Kosten: 4,24 USD zum Standardpreis (älterer synchroner Lauf).",
        "Geschätzte Kosten: 0,695 USD als Batch. Im Hintergrund-Modus wären es bei gleichen Token 1,39 USD.",
        "Geschätzte Kosten: 1,39 USD im Hintergrund-Modus (Standardpreis). "
        "Als Batch wären es bei gleichen Token 0,695 USD.",
        "Geschätzte Kosten der bisher fertigen Prompts (1 von 3): 2,12 USD als Batch. "
        "Im Hintergrund-Modus wären es bei gleichen Token 4,24 USD.",
    ]
    assert not any("$" in t for t in texts)  # ein $ würde Streamlit als Formel lesen


def test_a_row_shows_its_cost_only_when_there_is_one(app):
    costs = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-carbon", CREATED_BEFORE, [row(**TOKENS)])
    assert app.row_cost_text(costs, "prompt-1") == "Kosten ca. 2,12 USD"
    assert app.row_cost_text(costs, "prompt-9") is None and app.row_cost_text(None, "prompt-1") is None
    one_token = row(**{"in": 1, "cached": 0, "think": 0, "out": 0})
    tiny = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-hydrogen", CREATED_BEFORE, [one_token])
    assert app.row_cost_text(tiny, "prompt-1") == "Kosten ca. < 0,0001 USD"  # nicht „0,00“: das sähe kostenlos aus


def test_the_hint_without_a_price_names_the_model_and_the_file(app):
    text = app.no_price_text("gemini-9-`xenon`")
    assert text.startswith("Kosten: Für `gemini-9-xenon` ist kein Preis hinterlegt") and "conf/prices.toml" in text
    assert "`unbekannt`" in app.no_price_text(None) and "`unbekannt`" in app.no_price_text("")
    assert "$" not in text


def test_the_note_explains_what_is_in_and_what_is_not_per_provider(app):
    note = app.costs_note
    for provider in (PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE):
        text = note(provider, "batch")
        assert "Eine Schätzung, keine Abrechnung" in text
        assert "Preisstand des Tages, an dem der Lauf gestartet wurde" in text
        assert "conf/prices.toml" not in text and "$" not in text
    assert "Vergleich nimmt dieselben Token an" in note(PROVIDER_GEMINI, "batch")
    assert "Vergleich nimmt dieselben Token an" in note(PROVIDER_GEMINI, "background")
    assert "Vergleich" not in note(PROVIDER_GEMINI, "sync")  # der ältere synchrone Modus hat keinen
    assert "Vergleich nimmt dieselben Token an" in note(PROVIDER_OPENAI, "batch")  # Issue #123
    assert "kennt keinen Batch-Rabatt" in note(PROVIDER_OPENAI, "background")
    assert "Vergleich" not in note(PROVIDER_CLAUDE, "batch")
    assert "das 2-fache des Eingabepreises bei einer Stunde" in note(PROVIDER_CLAUDE, "batch")  # aus CLAUDE_CACHE_WRITE
    assert "das 1,25-fache bei fünf Minuten" in note(PROVIDER_CLAUDE, "batch")
    assert ("nicht eingerechnet" in note(PROVIDER_OPENAI, "batch")
            and "eingerechnet:" not in note(PROVIDER_OPENAI, "batch"))
    assert "Schreiben in den Cache" not in note(PROVIDER_GEMINI, "batch")
    gemini = note(PROVIDER_GEMINI, "batch")
    assert "Werkzeug-Eingabe" in gemini and "ohne Cache-Rabatt" in gemini
    assert "Werkzeug-Eingabe" not in note(PROVIDER_OPENAI, "batch") + note(PROVIDER_CLAUDE, "batch")  # Issue #137
    assert "Für dieses Modell gelten die Preise aus conf/prices.toml" in note(PROVIDER_CLAUDE, "batch", custom=True)


# ---------- Oberfläche ----------
@ui
def test_a_gemini_batch_shows_its_costs_per_prompt_and_in_total_with_the_comparison(use_all, home):
    write_history(home, [with_rows(finished_batch(), row(**TOKENS))])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.warning
    [total] = cost_captions(at)
    assert total.value == ("Geschätzte Kosten: 2,12 USD als Batch. "
                           "Im Hintergrund-Modus wären es bei gleichen Token 4,24 USD.")
    assert "Eine Schätzung, keine Abrechnung" in total.help and "Vergleich nimmt dieselben Token an" in total.help
    shown = captions(at)
    assert any(c.startswith("Modell gemini-4-carbon, Ende: STOP") and "Ausgabe 200,000 Token, Kosten ca. 2,12 USD" in c
               for c in shown)
    tokens_line = [c for c in shown if c.startswith("Eingabe-Token gesamt")][0]
    assert shown.index(total.value) == shown.index(tokens_line) + 1  # die Kosten stehen unter der Summe der Token


@ui
def test_a_background_run_shows_the_standard_price_and_the_batch_as_comparison(use_all, home):
    write_history(home, [finished_background(rows=[row(**TOKENS), row(key="prompt-2", prompt="Zwei", **TOKENS)])])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    [total] = cost_captions(at)
    assert total.value == ("Geschätzte Kosten: 8,48 USD im Hintergrund-Modus (Standardpreis). "
                           "Als Batch wären es bei gleichen Token 4,24 USD.")
    assert sum("Kosten ca. 4,24 USD" in c for c in captions(at)) == 2


@ui
def test_a_run_that_is_not_complete_says_that_the_sum_covers_only_the_finished_prompts(use_all, home):
    write_history(home, [finished_background(rows=[row(**TOKENS)])])  # zwei Prompts, eine Zeile
    at = new_app(TAB_JOBS)
    at.run()
    [total] = cost_captions(at)
    assert total.value.startswith("Geschätzte Kosten der bisher fertigen Prompts (1 von 2): 4,24 USD im Hintergrund")


@ui
def test_an_openai_batch_shows_the_batch_cost_and_what_the_background_mode_would_cost(use_all, home):
    short = row(model="gpt-6-astra-2026-09-01", **{"in": 100_000, "cached": 40_000, "think": 10_000, "out": 5_000})
    write_history(home, [with_rows(finished_openai_batch(), short)])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    [total] = cost_captions(at)
    assert total.value == ("Geschätzte Kosten: 0,695 USD als Batch. "
                           "Im Hintergrund-Modus wären es bei gleichen Token 1,39 USD.")
    assert "nicht eingerechnet" in total.help and "kennt keinen Batch-Rabatt" in total.help  # Issue #123
    assert any("Kosten ca. 0,695 USD" in c for c in captions(at))


@ui
def test_an_openai_background_run_shows_the_standard_price_and_the_batch_comparison(use_all, home):
    """Issue #123: Der Hintergrund-Modus kennt bei OpenAI keinen Batch-Rabatt, die Kosten sind der Standardpreis."""
    short = row(model="gpt-6-astra-2026-09-01", **{"in": 100_000, "cached": 40_000, "think": 10_000, "out": 5_000})
    entry = finished_openai_background(created=CREATED_BEFORE, rows=[short, {**short, "key": "prompt-2"}])
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    [total] = cost_captions(at)
    assert total.value == ("Geschätzte Kosten: 2,78 USD im Hintergrund-Modus (Standardpreis). "
                           "Als Batch wären es bei gleichen Token 1,39 USD.")
    assert "nicht eingerechnet" in total.help and "kennt keinen Batch-Rabatt" in total.help


@ui
def test_a_claude_batch_includes_the_cache_writes_in_its_costs(use_all, home, claude_row):
    r = claude_row(input_tokens=10_000, cache_read=80_000, cache_creation=5_000, thinking=12_000, output=30_000)
    write_history(home, [with_rows(finished_claude_batch(), r)])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    [total] = cost_captions(at)
    assert total.value == "Geschätzte Kosten: 0,174 USD als Batch."
    assert "Schreiben in den Cache ist eingerechnet" in total.help


@ui
def test_a_model_without_a_price_gets_a_hint_instead_of_costs(use_all, home):
    entry = with_rows(finished_batch(model="gemini-3-pro"), row(model="gemini-3-pro", **TOKENS))
    entry["api_model"] = "models/gemini-3-pro"  # auch der Name, den die API gemeldet hat, steht nicht in der Tabelle
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    [hint] = cost_captions(at)
    assert hint.value.startswith("Kosten: Für `gemini-3-pro` ist kein Preis hinterlegt")
    assert not any("Kosten ca." in c for c in captions(at))


@ui
def test_an_older_synchronous_entry_shows_costs_at_the_standard_price(use_all, home):
    write_history(home, [sync_entry(rows=[row(**TOKENS), row(key="prompt-2", prompt="P2", **TOKENS)])])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    [total] = cost_captions(at)
    assert total.value == "Geschätzte Kosten: 8,48 USD zum Standardpreis (älterer synchroner Lauf)."


@ui
def test_the_costs_of_an_entry_use_the_prices_of_its_start_day(use_all, home):
    write_history(home, [with_rows(finished_batch(created=CREATED_AFTER), row(**TOKENS))])
    at = new_app(TAB_JOBS)
    at.run()
    [total] = cost_captions(at)
    assert total.value.startswith("Geschätzte Kosten: 4,24 USD als Batch") and "8,48 USD" in total.value


@ui
def test_a_gemini_row_with_tool_use_tokens_shows_them_and_their_costs(use_all, home):
    """Issue #137: Die Werkzeug-Eingabe steht unter der Antwort und in der Summe, die Kosten rechnen sie ein."""
    tokens = {"in": 215, "cached": 0, "think": 0, "out": 0, "tool": 1660}  # echte Werte aus Issue #131 (Batch)
    entry = with_rows(finished_batch(model="gemini-4-hydrogen"), row(model="gemini-4-hydrogen", **tokens))
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.warning
    shown = captions(at)
    assert any(c.startswith("Modell gemini-4-hydrogen, Ende: STOP, Eingabe 215 (Cache 0), Werkzeug-Eingabe 1,660, "
                            "Denken 0, Ausgabe 0 Token, Kosten ca. 0,0014 USD") for c in shown)
    assert "Eingabe-Token gesamt: 215, davon aus dem Cache: 0 (0%), dazu Werkzeug-Eingabe: 1,660" in shown
    [total] = cost_captions(at)
    assert total.value == ("Geschätzte Kosten: 0,0014 USD als Batch. "
                           "Im Hintergrund-Modus wären es bei gleichen Token 0,0028 USD.")
    assert "Werkzeug-Eingabe" in total.help and "ohne Cache-Rabatt" in total.help


@ui
def test_rows_without_tool_use_tokens_show_no_tool_input(use_all, home):
    write_history(home, [with_rows(finished_batch(), row(**TOKENS))])  # eine ältere Zeile: ohne das Feld tool
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    assert not any("Werkzeug" in c for c in captions(at))
    assert "Eingabe-Token gesamt: 1,000,000, davon aus dem Cache: 400,000 (40%)" in captions(at)  # ohne Zusatz

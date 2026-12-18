"""Tests der Preisdatei conf/prices.toml (Issue #39, eigenes Modul pricefile.py seit Issue #78, Umzug nach Issue #81):
read_price_file() mit eigenem Pfad, Form und Reihenfolge des Ergebnisses und der Texte, Überlagern der eingebauten
Tabelle über pricing.current_prices(), Fehlerfälle, Auswahl und Rechnung, Warnung in der Seitenleiste und das Beispiel
in der README („Eigene Preise“).
"""
import ast
import re
import sys
import textwrap
from datetime import date
from decimal import Decimal as D

import pytest

from helpers import (
    PACKAGE_DIR,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    TAB_JOBS,
    docs_text,
    finished_batch,
    model_field,
    new_app,
    row,
    type_model,
    write_history,
)

ui = pytest.mark.ui
BEFORE = date(2026, 11, 20)  # Tag vor dem Preiswechsel bei Gemini 4
CREATED_BEFORE = "2026-10-19T14:38:00"  # Start vor dem Preiswechsel (das Datum der Beispiel-Einträge in helpers)
TOKENS = {"in": 1_000_000, "cached": 400_000, "think": 100_000, "out": 200_000}  # 4,24 USD im Standardtarif
PRICES_TEXT = "Eigene Preise aus conf/prices.toml"
GOOD = 'provider = "Claude"\nmodel = "claude-x"\ninput = 1\noutput = 5\ncache = 0.1'  # ein gültiger Eintrag ohne Kopf
NOT_USED = "Die Preise dieses Modells aus der Datei gelten nicht."  # Ende des Texts zu einem ungültigen Modell


@pytest.fixture
def pricefile(app):
    """Das Modul pricefile."""
    return app.modules["pricefile"]


def write(home, text, folder="conf", name="prices.toml"):
    """Schreibt eine Preisdatei in den Ordner der Fixture home (eingerückte Beispiele werden gerade gerückt)."""
    path = home / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), "utf-8")
    return path


def entry_block(body):
    """Ein Eintrag [[price]] aus den Zeilen in body."""
    return "[[price]]\n" + textwrap.dedent(body).strip() + "\n"


def shape(model):
    """Die Preisstände eines Eintrags der Modelltabelle (models.Model) als verschachtelte Tupel: [(ab, [(bis
    Prompt-Länge, Eingabe, Ausgabe, Cache)])]. So lassen sie sich knapp vergleichen, und so beschreibt sie auch die
    Doku."""
    return [(period.since, [(t.up_to, t.input, t.output, t.cache) for t in period.tiers]) for period in model.prices]


def box(at):
    """Text der Infobox mit den Kosten in der Seitenleiste, None wenn es sie nicht gibt."""
    found = [i.value for i in at.sidebar.info if i.value.startswith("**Kosten in USD")]
    assert len(found) <= 1
    return found[0] if found else None


def cost_captions(at):
    """Die Zeilen zu den Kosten eines Laufs im Tab „Jobs und Ergebnisse“ (die Summe oder der Hinweis ohne Preis)."""
    return [c for c in at.caption if c.value.startswith(("Geschätzte Kosten", "Kosten: "))]


# ---------- Aufruf und Ergebnis ----------
def test_a_missing_file_gives_no_prices_and_no_problems(home, pricefile):
    assert pricefile.read_price_file(home / "conf" / "prices.toml") == ({}, [])


def test_the_prices_come_as_periods_per_provider_and_model_in_the_order_of_the_file(home, pricefile, models):
    """Die Reihenfolge der Modelle gilt weiter: Bei gleichem Preis bestimmt sie die der Auswahl (current_prices())."""
    path = write(home, """
        [[price]]
        provider = "OpenAI"
        model = "gpt-9-nova"
        up_to = 272_000
        input = 8
        output = 40
        cache = 0.4

        [[price]]
        provider = "Claude"
        model = "claude-new-1"
        from = 2027-01-01
        input = 2
        output = 10
        cache = 0.2

        [[price]]
        provider = "Claude"
        model = "claude-new-0"
        input = 3
        output = 15
        cache = 0.3

        [[price]]
        provider = "OpenAI"
        model = "gpt-9-nova"
        input = 16
        output = 60
        cache = 0.8

        [[price]]
        provider = "Claude"
        model = "claude-new-1"
        input = 1
        output = 5
        cache = 0.1
    """)
    table, problems = pricefile.read_price_file(path)
    period, tier = models.Period, models.Tier
    assert problems == []
    assert table == {
        "OpenAI": {"gpt-9-nova": (period((tier(D("8"), D("40"), D("0.4"), up_to=272_000),
                                          tier(D("16"), D("60"), D("0.8"))),),)},
        "Claude": {"claude-new-1": (period((tier(D("1"), D("5"), D("0.1")),)),
                                    period((tier(D("2"), D("10"), D("0.2")),), since=date(2027, 1, 1))),
                   "claude-new-0": (period((tier(D("3"), D("15"), D("0.3")),)),)},
    }
    assert list(table) == ["OpenAI", "Claude"] and list(table["Claude"]) == ["claude-new-1", "claude-new-0"]


@pytest.mark.parametrize("text", [
    "[[price]\nprovider = ",  # kein gültiges TOML
    "[settings]\nx = 1\n",  # ein Abschnitt, den es nicht gibt
    "price = 5",  # nicht als [[price]] geschrieben
    entry_block(GOOD.replace('"Claude"', '"Mistral"')),  # ein Eintrag, dessen Anbieter niemand kennt
    entry_block(GOOD + "\nup_to = 1000"),  # die Preisstände eines Modells passen nicht zusammen
])
def test_the_messages_name_the_folder_and_the_file_of_the_path(home, pricefile, text):
    path = write(home, text, folder="eigene", name="preise.toml")
    _, problems = pricefile.read_price_file(path)
    assert problems and all(problem.startswith("eigene/preise.toml") for problem in problems), problems


# ---------- Reihenfolge ----------
def test_the_messages_come_in_a_fixed_order(home, pricefile):
    """Erst die Abschnitte außer [[price]], dann die Einträge ohne erkennbares Modell (in der Reihenfolge der Datei),
    dann je Modell der erste Fehler eines Eintrags und zuletzt die Fehler der Preisstände."""
    path = write(home, """
        [settings]
        x = 1

        [[price]]
        provider = "Mistral"
        model = "m-1"
        input = 1
        output = 5
        cache = 0.1

        [[price]]
        provider = "Claude"
        model = "claude-a"
        output = 5
        cache = 0.1

        [[price]]
        provider = "Claude"
        model = "claude-b"
        from = 2027-01-01
        input = 1
        output = 5
        cache = 0.1

        [[price]]
        provider = "Claude"
        model = "zwei worte"
        input = 1
        output = 5
        cache = 0.1

        [[price]]
        provider = "Claude"
        model = "claude-a"
        input = -1
        output = 5
        cache = 0.1

        [[price]]
        provider = "OpenAI"
        model = "gpt-c"
        up_to = 1000
        input = 1
        output = 5
        cache = 0.1

        [[price]]
        provider = "Claude"
        model = "claude-ok"
        input = 1
        output = 5
        cache = 0.1

        [other]
        y = 2
    """)
    table, problems = pricefile.read_price_file(path)
    assert problems == [
        "conf/prices.toml: Unbekannter Abschnitt „settings“, erlaubt sind nur Einträge [[price]].",
        "conf/prices.toml: Unbekannter Abschnitt „other“, erlaubt sind nur Einträge [[price]].",
        "conf/prices.toml, Eintrag 1: provider muss Gemini, OpenAI oder Claude sein. Der Eintrag gilt nicht.",
        "conf/prices.toml, Eintrag 4: model muss ein Modellname ohne Leerzeichen sein. Der Eintrag gilt nicht.",
        "conf/prices.toml, Claude „claude-a“: Eintrag 2: input fehlt. " + NOT_USED,  # Eintrag 5 bleibt ungenannt
        "conf/prices.toml, Claude „claude-b“: der erste Preisstand muss ohne from stehen (er gilt von jeher). "
        + NOT_USED,
        "conf/prices.toml, OpenAI „gpt-c“: die letzte Stufe braucht einen Eintrag ohne up_to. " + NOT_USED,
    ]
    assert {provider: list(by_name) for provider, by_name in table.items()} == {"Claude": ["claude-ok"]}


def test_a_model_names_only_its_first_faulty_entry_and_a_valid_entry_does_not_save_it(home, pricefile):
    path = write(home, "\n".join([entry_block(GOOD),
                                  entry_block(GOOD.replace("input = 1", "input = -1")),
                                  entry_block(GOOD.replace("output = 5", 'output = "viel"'))]))
    table, problems = pricefile.read_price_file(path)
    assert problems == ["conf/prices.toml, Claude „claude-x“: Eintrag 2: input muss eine Zahl ab 0 sein. " + NOT_USED]
    assert table == {}


# Je Fall zwei Fehler in einem Eintrag: Genannt wird der, der in der Reihenfolge der Prüfungen zuerst kommt (Schlüssel,
# dann input, output, cache, dann from, dann up_to, zuletzt Anbieter und Modell).
ORDER = [
    ("unbekannter Schlüssel: upto",  # vor dem fehlenden input
     'provider = "Claude"\nmodel = "claude-x"\noutput = 5\ncache = 0.1\nupto = 1'),
    ("cache fehlt",  # vor dem falschen input
     'provider = "Claude"\nmodel = "claude-x"\ninput = -1\noutput = 5'),
    ("input muss eine Zahl ab 0 sein",
     GOOD.replace("input = 1", "input = -1").replace("output = 5", 'output = "viel"')),
    ("output muss eine Zahl ab 0 sein",
     GOOD.replace("output = 5", 'output = "viel"').replace("cache = 0.1", "cache = -1")),
    ("cache muss eine Zahl ab 0 sein",  # vor from
     GOOD.replace("cache = 0.1", "cache = true") + '\nfrom = "morgen"'),
    ("from muss ein Datum sein (zum Beispiel 2026-12-01)",  # vor up_to
     GOOD + '\nfrom = "morgen"\nup_to = 0'),
    ("up_to muss eine ganze Zahl über 0 sein (Token)",  # vor dem unbekannten Anbieter
     GOOD.replace('"Claude"', '"Mistral"') + "\nup_to = 0"),
    ("provider muss Gemini, OpenAI oder Claude sein",  # vor dem Modellnamen
     GOOD.replace('"Claude"', '"Mistral"').replace("claude-x", "zwei worte")),
]


@pytest.mark.parametrize("reason, body", ORDER, ids=[reason for reason, _ in ORDER])
def test_an_entry_is_checked_in_a_fixed_order(home, pricefile, reason, body):
    _, problems = pricefile.read_price_file(write(home, entry_block(body)))
    [problem] = problems
    assert f"Eintrag 1: {reason}. " in problem


# ---------- Überlagern und Lesen ----------
def test_without_a_price_file_the_built_in_table_applies(pricing, models):
    book = pricing.current_prices()
    assert book.table == models.built_in() and book.own == {} and book.problems == []
    assert pricing.read_price_file() == ({}, [])


def test_a_price_file_changes_prices_and_adds_models(home, pricing, models):
    write(home, """
        # Kommentare sind erlaubt
        [[price]]
        provider = "Gemini"
        model = "gemini-4-neon"
        input = 3.5
        output = 16
        cache = 0.2

        [[price]]
        provider = "Claude"
        model = "claude-sonnet-5-6"
        input = 2.5
        output = 12
        cache = 0.25
    """)
    book = pricing.current_prices()
    assert book.problems == []
    assert shape(book.table["Gemini"]["gemini-4-neon"]) == [(None, [(None, D("3.5"), D("16"), D("0.2"))])]
    assert shape(book.table["Claude"]["claude-sonnet-5-6"]) == [(None, [(None, D("2.5"), D("12"), D("0.25"))])]
    assert book.own == {"Gemini": {"gemini-4-neon"}, "Claude": {"claude-sonnet-5-6"}}
    built_in = models.built_in()
    assert book.table["Gemini"]["gemini-4-carbon"] is built_in["Gemini"]["gemini-4-carbon"]  # der Rest bleibt
    assert shape(built_in["Gemini"]["gemini-4-neon"]) == [(None, [(None, D("3"), D("15"), D("0.15"))])]  # unverändert
    assert "claude-sonnet-5-6" not in built_in["Claude"]
    assert list(book.table["Claude"])[-1] == "claude-sonnet-5-6"  # neue Modelle stehen hinter den eingebauten


def test_the_file_knows_price_tiers_and_prices_from_a_day_on(home, pricing):
    write(home, """
        [[price]]
        provider = "OpenAI"
        model = "gpt-9-nova"
        input = 16
        output = 60
        cache = 0.8

        [[price]]
        provider = "OpenAI"
        model = "gpt-9-nova"
        up_to = 272_000
        input = 8
        output = 40
        cache = 0.4

        [[price]]
        provider = "Claude"
        model = "claude-new-1"
        from = 2027-01-01
        input = 2
        output = 10
        cache = 0.2

        [[price]]
        provider = "Claude"
        model = "claude-new-1"
        input = 1
        output = 5
        cache = 0.1
    """)
    book = pricing.current_prices()
    assert book.problems == []
    # die Reihenfolge in der Datei spielt keine Rolle: Stufen nach der Grenze (die ohne Grenze zuletzt), Preisstände
    # nach dem Tag
    assert shape(book.table["OpenAI"]["gpt-9-nova"]) == [(None, [(272_000, D("8"), D("40"), D("0.4")),
                                                                 (None, D("16"), D("60"), D("0.8"))])]
    assert shape(book.table["Claude"]["claude-new-1"]) == [(None, [(None, D("1"), D("5"), D("0.1"))]),
                                                           (date(2027, 1, 1), [(None, D("2"), D("10"), D("0.2"))])]


def test_names_and_dates_are_read_leniently(home, pricing):
    write(home, """
        [[price]]
        provider = " claude "
        model = "Models/Claude-Y"
        input = 1
        output = 5
        cache = 0.1

        [[price]]
        provider = "CLAUDE"
        model = "claude-y"
        from = "2027-02-01"
        input = 2
        output = 6
        cache = 0.2

        [[price]]
        provider = "claude"
        model = "claude-y"
        from = 2027-03-01T10:00:00
        input = 3
        output = 7
        cache = 0.3

        [[price]]
        provider = "claude"
        model = "claude-y"
        from = 2027-04-01T00:00:00Z
        input = 4
        output = 8
        cache = 0.4
    """)
    book = pricing.current_prices()
    assert book.problems == []
    assert [period.since for period in book.table["Claude"]["claude-y"].prices] == [
        None, date(2027, 2, 1), date(2027, 3, 1), date(2027, 4, 1)]


def test_a_model_from_the_file_replaces_the_whole_entry_of_the_model(home, pricing):
    assert pricing.model_costs(PROVIDER_GEMINI, "gemini-4-carbon", BEFORE)["later"]  # eingebaut: Preiswechsel am 01.12.
    write(home, entry_block("""
        provider = "Gemini"
        model = "gemini-4-carbon"
        input = 10
        output = 20
        cache = 1
    """))
    costs = pricing.model_costs(PROVIDER_GEMINI, "gemini-4-carbon", BEFORE)
    assert costs["later"] == [] and costs["custom"] is True  # der Preiswechsel gehört zum alten Eintrag und ist weg
    assert costs["rows"][0] == ("Batch", D("5"), D("10"), D("0.5"))
    assert pricing.model_costs(PROVIDER_GEMINI, "gemini-4-neon", BEFORE)["custom"] is False
    assert pricing.model_costs(PROVIDER_GEMINI, "gemini-4-neon", BEFORE)["rows"][0] == (
        "Batch", D("1.50"), D("7.50"), D("0.075"))  # der Nachbar bleibt unverändert


def test_an_edit_of_the_file_applies_without_a_restart(home, pricing):
    path = write(home, entry_block("""
        provider = "Gemini"
        model = "gemini-4-neon"
        input = 4
        output = 20
        cache = 0.2
    """))
    assert pricing.model_costs(PROVIDER_GEMINI, "gemini-4-neon", BEFORE)["rows"][0][2] == D("10")
    path.write_text(path.read_text("utf-8").replace("output = 20", "output = 30"), "utf-8")
    assert pricing.model_costs(PROVIDER_GEMINI, "gemini-4-neon", BEFORE)["rows"][0][2] == D("15")
    path.unlink()
    assert pricing.model_costs(PROVIDER_GEMINI, "gemini-4-neon", BEFORE)["rows"][0][2] == D("7.5")  # eingebaut
    assert pricing.current_prices().own == {}


def test_the_file_changes_only_the_prices_of_a_model_not_its_efforts_nor_its_rank(home, pricing, models, app):
    """Die Preisdatei bleibt eine reine Preisdatei (Issue #64): Sie ersetzt die Preise eines Modells der Tabelle, seine
    Denktiefen und das Kennzeichen „bestes Modell“ bleiben, wie sie sind, ebenso die Voreinstellung im Feld „Modell“."""
    kept = {m.name: (m.efforts, m.best, m.retired) for by_name in models.built_in().values() for m in by_name.values()}
    chosen = [("Claude", "claude-fable-5-2"), ("OpenAI", "gpt-6.3-astra"), ("Gemini", "gemini-4-neon")]
    write(home, "\n".join(
        entry_block(f'provider = "{provider}"\nmodel = "{name}"\ninput = 9\noutput = 90\ncache = 0.9')
        for provider, name in chosen))
    book = pricing.current_prices()
    assert book.problems == []
    assert book.own == {"Claude": {"claude-fable-5-2"}, "OpenAI": {"gpt-6.3-astra"}, "Gemini": {"gemini-4-neon"}}
    for provider, name in chosen:
        # die Preise der Datei
        assert shape(book.table[provider][name]) == [(None, [(None, D("9"), D("90"), D("0.9"))])]
    assert {m.name: (m.efforts, m.best, m.retired) for by_name in book.table.values() for m in by_name.values()} == kept
    assert app.effort_levels("Claude", "claude-fable-5-2") == (["low", "medium", "high", "xhigh", "max"], True)
    assert [app.default_model(p) for p in ("Gemini", "OpenAI", "Claude")] == [
        "gemini-4-carbon", "gpt-6.3-astra", "claude-fable-5-2"]


def test_a_model_only_the_file_knows_has_no_efforts_and_is_never_the_default(home, pricing, app):
    write(home, entry_block("""
        provider = "Gemini"
        model = "gemini-4-xenon"
        input = 50
        output = 100
        cache = 5
    """))
    model = pricing.current_prices().table["Gemini"]["gemini-4-xenon"]
    assert (model.efforts, model.best) == ((), False)
    assert app.model_choices("Gemini")[0] == "gemini-4-xenon"  # das teuerste Modell steht vorn
    assert app.default_model("Gemini") == "gemini-4-carbon"  # aber das beste Modell bleibt vorausgewählt
    assert app.effort_levels("Gemini", "gemini-4-xenon") == (app.all_levels("Gemini"), False)  # unbekannt: alle Stufen


def test_reading_the_file_never_changes_the_built_in_table(home, pricing, models):
    before = models.built_in()
    write(home, entry_block("""
        provider = "Gemini"
        model = "gemini-4-carbon"
        input = 10
        output = 20
        cache = 1
    """) + "\n" + entry_block(GOOD))
    assert pricing.current_prices().own == {"Gemini": {"gemini-4-carbon"}, "Claude": {"claude-x"}}
    assert models.built_in() == before  # die Preise der Datei ersetzen Einträge in der Kopie, nicht in der Tabelle
    assert shape(models.built_in()["Gemini"]["gemini-4-carbon"])[0] == (None, [(None, D("2"), D("10"), D("0.10"))])


# ---------- Fehler über current_prices() ----------
BAD_ENTRIES = [
    ("input fehlt", 'provider = "Claude"\nmodel = "claude-x"\noutput = 5\ncache = 0.1'),
    ("input, cache fehlen", 'provider = "Claude"\nmodel = "claude-x"\noutput = 5'),
    ("unbekannter Schlüssel: upto", GOOD + "\nupto = 100"),
    ("output muss eine Zahl ab 0 sein", GOOD.replace("output = 5", 'output = "viel"')),
    ("input muss eine Zahl ab 0 sein", GOOD.replace("input = 1", "input = -1")),
    ("input muss eine Zahl ab 0 sein", GOOD.replace("input = 1", "input = true")),
    ("input muss eine Zahl ab 0 sein", GOOD.replace("input = 1", "input = nan")),
    ("input muss eine Zahl ab 0 sein", GOOD.replace("input = 1", "input = inf")),
    ("cache muss eine Zahl ab 0 sein", GOOD.replace("cache = 0.1", "cache = 2027-01-01")),
    ("up_to muss eine ganze Zahl über 0 sein", GOOD + "\nup_to = 0"),
    ("up_to muss eine ganze Zahl über 0 sein", GOOD + "\nup_to = 1.5"),
    ("up_to muss eine ganze Zahl über 0 sein", GOOD + "\nup_to = true"),
    ("from muss ein Datum sein", GOOD + '\nfrom = "morgen"'),
    ("from muss ein Datum sein", GOOD + "\nfrom = 7"),
    ("der erste Preisstand muss ohne from stehen", GOOD + "\nfrom = 2027-01-01"),
    ("die letzte Stufe braucht einen Eintrag ohne up_to", GOOD + "\nup_to = 1000"),
]


@pytest.mark.parametrize("reason, body", BAD_ENTRIES)
def test_a_faulty_entry_invalidates_only_its_model(home, pricing, reason, body):
    write(home, entry_block(body) + "\n" + entry_block("""
        provider = "Claude"
        model = "claude-ok"
        input = 1
        output = 5
        cache = 0.1
    """))
    book = pricing.current_prices()
    [problem] = book.problems
    assert reason in problem and problem.startswith("conf/prices.toml, Claude „claude-x“")
    assert "Die Preise dieses Modells aus der Datei gelten nicht" in problem
    assert "claude-x" not in book.table["Claude"] and "claude-ok" in book.table["Claude"]  # das andere Modell gilt
    assert book.own == {"Claude": {"claude-ok"}}


@pytest.mark.parametrize("reason, body", [
    ("provider muss Gemini, OpenAI oder Claude sein", GOOD.replace('"Claude"', '"Mistral"')),
    ("provider muss Gemini, OpenAI oder Claude sein", GOOD.replace('provider = "Claude"', "provider = 5")),
    ("model muss ein Modellname ohne Leerzeichen sein", GOOD.replace("claude-x", "zwei worte")),
    ("model muss ein Modellname ohne Leerzeichen sein", GOOD.replace('"claude-x"', '""')),
    ("model muss ein Modellname ohne Leerzeichen sein", GOOD.replace('"claude-x"', "5")),
    ("provider, model fehlen", "input = 1\noutput = 5\ncache = 0.1"),
])
def test_an_entry_without_a_usable_model_is_skipped_on_its_own(home, pricing, models, reason, body):
    write(home, entry_block(body))
    book = pricing.current_prices()
    [problem] = book.problems
    assert problem.startswith("conf/prices.toml, Eintrag 1: ") and reason in problem
    assert problem.endswith("Der Eintrag gilt nicht.")
    assert book.table == models.built_in() and book.own == {}


def test_two_entries_with_the_same_day_and_limit_are_an_error(home, pricing):
    write(home, entry_block(GOOD) + "\n" + entry_block(GOOD.replace("input = 1", "input = 2")))
    [problem] = pricing.current_prices().problems
    assert "Eintrag 2: zwei Einträge mit demselben from und up_to" in problem
    assert "claude-x" not in pricing.current_prices().table["Claude"]


def test_the_error_names_the_day_of_a_period_without_a_last_tier(home, pricing):
    write(home, entry_block(GOOD) + "\n" + entry_block(GOOD + "\nfrom = 2027-01-01\nup_to = 5"))
    [problem] = pricing.current_prices().problems
    assert "die letzte Stufe braucht einen Eintrag ohne up_to (Preisstand ab 01.01.2027)" in problem


def test_a_file_that_is_not_valid_toml_leaves_the_built_in_table(home, pricing, models):
    path = write(home, "[[price]\nprovider = ")
    book = pricing.current_prices()
    [problem] = book.problems
    assert problem.startswith("conf/prices.toml lässt sich nicht lesen")
    assert "Es gelten die eingebauten Preise" in problem
    assert book.table == models.built_in() and book.own == {}
    path.write_bytes(b"\xff\xfe[[price]]")  # kein UTF-8
    [problem] = pricing.current_prices().problems
    assert "lässt sich nicht lesen" in problem
    path.unlink()
    path.mkdir()  # ein Ordner statt einer Datei
    [problem] = pricing.current_prices().problems
    assert "lässt sich nicht lesen" in problem and pricing.current_prices().table == models.built_in()


def test_a_file_that_may_not_be_read_is_reported_and_does_not_stop_the_app(home, pricing, models, monkeypatch):
    path = write(home, entry_block(GOOD))

    def denied(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(type(path), "open", denied)
    book = pricing.current_prices()
    [problem] = book.problems
    assert problem.startswith("conf/prices.toml lässt sich nicht lesen") and "Permission denied" in problem
    assert book.table == models.built_in() and book.own == {}


def test_unknown_sections_are_reported_but_the_valid_prices_still_apply(home, pricing):
    write(home, entry_block(GOOD) + "\n[settings]\nx = 1\n")
    book = pricing.current_prices()
    assert book.problems == ["conf/prices.toml: Unbekannter Abschnitt „settings“, erlaubt sind nur Einträge [[price]]."]
    assert "claude-x" in book.table["Claude"]


@pytest.mark.parametrize("text", ["price = 5", "[price]\nprovider = 'Claude'"])
def test_a_price_section_of_the_wrong_shape_is_reported(home, pricing, models, text):
    write(home, text)
    book = pricing.current_prices()
    assert len(book.problems) == 1 and "[[price]]" in book.problems[0]
    assert book.table == models.built_in()


def test_entries_that_are_no_tables_are_reported_one_by_one(home, pricing, models):
    write(home, "price = [1, 'zwei']")
    book = pricing.current_prices()
    assert book.problems == ["conf/prices.toml, Eintrag 1: kein Eintrag [[price]]. Der Eintrag gilt nicht.",
                             "conf/prices.toml, Eintrag 2: kein Eintrag [[price]]. Der Eintrag gilt nicht."]
    assert book.table == models.built_in()


def test_an_empty_file_is_fine(home, pricing, models):
    write(home, "")
    assert pricing.current_prices().problems == [] and pricing.current_prices().table == models.built_in()


# ---------- Auswahl und Rechnung ----------
def test_models_from_the_file_are_found_like_the_built_in_ones(home, pricing):
    write(home, entry_block(GOOD))
    assert pricing.find_model(PROVIDER_CLAUDE, "Claude-X") == "claude-x"
    # ein angehängter Stand ändert nichts
    assert pricing.find_model(PROVIDER_CLAUDE, "claude-x-2027-01-01") == "claude-x"
    assert pricing.find_model(PROVIDER_CLAUDE, "claude-x-pro") is None  # eine andere Fassung ist ein anderes Modell
    assert pricing.find_model(PROVIDER_GEMINI, "claude-x") is None  # und gilt nur beim eigenen Anbieter
    table = {PROVIDER_CLAUDE: {"claude-q": []}}
    assert pricing.find_model(PROVIDER_CLAUDE, "claude-q", table) == "claude-q"  # mit einer fertigen Tabelle


def test_added_models_join_the_selection_sorted_by_price_and_may_exceed_the_limit(home, pricing, models):
    write(home, "\n".join(entry_block(f"""
        provider = "Gemini"
        model = "gemini-4-{name}"
        input = 1
        output = {output}
        cache = 0.1
    """) for name, output in [("xenon", 10), ("radon", 30), ("argon-pro", 1)]))
    names = pricing.model_choices(PROVIDER_GEMINI, BEFORE)
    # Radon mit 30 steht vorn, dann Neon mit 15. Bei gleichem Preis (10) gilt die Reihenfolge der Tabelle: Carbon
    # (eingebaut) vor Xenon (aus der Datei). Dann Helium und Hydrogen mit 7,50 und das billigste neue Modell.
    assert names == ["gemini-4-radon", "gemini-4-neon", "gemini-4-carbon", "gemini-4-xenon",
                     "gemini-helium", "gemini-4-hydrogen", "gemini-4-argon-pro"]
    assert len(names) > models.MAX_MODELS  # die Grenze gilt für MODELS, nicht für die Datei
    assert sum(not m.retired for m in models.built_in()[PROVIDER_GEMINI].values()) <= models.MAX_MODELS
    assert "gemini-4-argon" not in names
    # Radon ist das teuerste Modell und steht vorn, ändert aber die Voreinstellung nicht: Sie ist das beste Modell (#45)
    assert pricing.default_model(PROVIDER_GEMINI, BEFORE) == "gemini-4-carbon" != names[0]


def test_the_caption_says_where_own_prices_come_from(pricing):
    assert "Stand der Preise" in pricing.costs_caption() and "conf/prices.toml" not in pricing.costs_caption()
    custom = pricing.costs_caption(custom=True)
    assert PRICES_TEXT in custom and "Stand der Preise" not in custom and "Denk-Token" in custom
    for provider in (PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE):
        assert "conf/prices.toml" in pricing.costs_help(provider)


def test_prices_from_the_file_are_used_and_flagged(home, app):
    write(home, entry_block("""
        provider = "Gemini"
        model = "gemini-4-carbon"
        input = 10
        output = 20
        cache = 1
    """))
    # 600.000 × 10 + 400.000 × 1 + 300.000 × 20 = 12,40 USD, als Batch 6,20
    costs = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-carbon", CREATED_BEFORE, [row(**TOKENS)])
    assert costs["total"] == D("6.2") and costs["custom"] is True and costs["other"][1] == D("12.4")
    # Neon: 600.000 × 3 + 400.000 × 0,15 + 300.000 × 15 = 6,36 USD, als Batch 3,18
    other = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-neon", CREATED_BEFORE, [row(**TOKENS)])
    assert other["total"] == D("3.18") and other["custom"] is False


def test_file_can_override_retired_model_prices_without_showing_it_in_choices(home, app):
    write(home, entry_block("""
        provider = "Gemini"
        model = "gemini-4-argon"
        input = 10
        output = 20
        cache = 1
    """))
    assert "gemini-4-argon" not in app.model_choices(PROVIDER_GEMINI, BEFORE)
    info = app.model_costs(PROVIDER_GEMINI, "gemini-4-argon", BEFORE)
    assert info["custom"] is True and info["later"] == []
    assert info["rows"][0] == ("Batch", D("5"), D("10"), D("0.5"))
    # 600.000 × 10 + 400.000 × 1 + 300.000 × 20 = 12,40 USD, als Batch 6,20
    costs = app.run_costs(PROVIDER_GEMINI, "batch", "gemini-4-argon", CREATED_BEFORE, [row(**TOKENS)])
    assert costs["model"] == "gemini-4-argon" and costs["custom"] is True and costs["total"] == D("6.2")


# ---------- Oberfläche ----------
@ui
def test_own_prices_change_the_costs_the_infobox_and_the_selection(use_all, home):
    write(home, entry_block("""
        provider = "Gemini"
        model = "gemini-4-carbon"
        input = 10
        output = 20
        cache = 1
    """) + "\n" + entry_block("""
        provider = "Gemini"
        model = "gemini-4-xenon"
        input = 50
        output = 100
        cache = 5
    """))
    write_history(home, [finished_batch() | {"rows": [row(**TOKENS)]}])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.warning and not at.sidebar.warning
    [total] = cost_captions(at)
    assert total.value.startswith("Geschätzte Kosten: 6,20 USD als Batch") and "12,40 USD" in total.value
    assert "Für dieses Modell gelten die Preise aus conf/prices.toml" in total.help
    # das neue Modell ist das teuerste und steht ganz vorn, vorausgewählt bleibt aber das beste Modell (Issue #45):
    # Carbon, dessen Preise die Datei ebenfalls ändert. Wählt man Xenon, zeigt die Infobox seine Preise aus der Datei.
    assert model_field(at).options[0] == "gemini-4-xenon" and model_field(at).value == "gemini-4-carbon"
    assert "`gemini-4-carbon`" in box(at) and "| Batch | 5,00 | 10,00 | 0,50 |" in box(at)
    model_field(at).set_value("gemini-4-xenon")
    at.run()
    assert not at.exception and not at.warning and not at.sidebar.warning
    text = box(at)
    assert "`gemini-4-xenon`" in text and "| Batch | 25,00 | 50,00 | 2,50 |" in text
    assert "| Hintergrund (Long Decode) | 50,00 | 100,00 | 5,00 |" in text
    assert len([c for c in at.sidebar.caption if PRICES_TEXT in c.value]) == 1
    assert not [c for c in at.sidebar.caption if "Stand der Preise" in c.value]
    type_model(at, "model_gemini", "gemini-4-neon")  # ein eingebautes Modell: der Stand der Preise wie immer
    assert [c for c in at.sidebar.caption if "Stand der Preise" in c.value]
    assert not [c for c in at.sidebar.caption if PRICES_TEXT in c.value]


@ui
def test_errors_in_the_price_file_are_shown_in_the_sidebar_and_the_app_keeps_working(use_all, home):
    write(home, entry_block(GOOD.replace("input = 1", "input = -1")) + "\n" + entry_block("""
        provider = "Gemini"
        model = "gemini-4-carbon"
        input = 10
        output = 20
        cache = 1
    """))
    write_history(home, [finished_batch() | {"rows": [row(**TOKENS)]}])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.error
    [warning] = at.sidebar.warning
    assert warning.value.startswith("- conf/prices.toml, Claude „claude-x“: Eintrag 1: input muss eine Zahl ab 0 sein")
    assert "\n" not in warning.value  # ein Problem, eine Zeile
    assert box(at) is not None  # die Infobox gibt es weiter
    assert cost_captions(at)[0].value.startswith("Geschätzte Kosten: 6,20 USD")  # das gültige Modell der Datei gilt


@ui
def test_a_price_file_that_is_not_toml_is_reported_and_the_built_in_prices_apply(use_all, home):
    write(home, "[[price]\nkaputt")
    write_history(home, [finished_batch() | {"rows": [row(**TOKENS)]}])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    [warning] = at.sidebar.warning
    assert "conf/prices.toml lässt sich nicht lesen" in warning.value
    assert "Es gelten die eingebauten Preise" in warning.value
    assert cost_captions(at)[0].value.startswith("Geschätzte Kosten: 2,12 USD als Batch")


@ui
def test_the_problems_are_shown_even_without_a_model_name(use_all, home):
    write(home, "[[price]\nkaputt")
    at = new_app()
    at.run()
    assert box(at) is not None and len(at.sidebar.warning) == 1
    type_model(at, "model_gemini", "")  # ohne Modellnamen gibt es keine Infobox, die Warnung bleibt
    assert not at.exception and box(at) is None and len(at.sidebar.warning) == 1


@ui
def test_without_a_price_file_there_is_no_warning(use_all, home):
    write_history(home, [finished_batch() | {"rows": [row(**TOKENS)]}])
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.sidebar.warning and not at.warning


# ---------- Doku ----------
def test_the_example_of_the_price_file_in_the_readme_is_valid(home, pricing):
    docs = docs_text()
    section = re.search(r"\n##+ Eigene Preise[^\n]*\n(.*?)\n##+ ", docs, re.S)  # bis zur nächsten Überschrift
    assert section, "Der Abschnitt „Eigene Preise“ der README fehlt"
    example = re.search(r"```toml\n(.*?)```", section.group(1), re.S)
    assert example, "Der Abschnitt „Eigene Preise“ braucht ein Beispiel für conf/prices.toml (```toml)"
    write(home, example.group(1))
    book = pricing.current_prices()
    assert book.problems == [], book.problems
    assert book.own, "Das Beispiel enthält keinen einzigen Preis"


# ---------- Aufbau ----------
def test_pricing_no_longer_reads_the_file_itself(pricing, pricefile):
    """pricing.py nutzt read_price_file(), definiert es aber nicht, und kennt weder TOML noch den Pfad der Datei."""
    assert pricing.read_price_file is pricefile.read_price_file
    moved = ("tomllib", "PRICES_FILE", "_REQUIRED", "_OPTIONAL", "_provider", "_model_name", "_price", "_limit", "_day",
             "_keys", "_entry", "_who", "_periods", "_read", "_collect", "_assemble")
    assert [name for name in moved if hasattr(pricing, name)] == []


def test_pricefile_needs_only_config_and_models_and_the_standard_library():
    """Das Modul steht in der Liste in aibui/__init__.py hinter config und models und braucht kein anderes Modul der
    App, auch kein Streamlit."""
    relative, outside = set(), set()
    for node in ast.walk(ast.parse((PACKAGE_DIR / "pricefile.py").read_text("utf-8"))):
        if isinstance(node, ast.Import):
            outside |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level:
            relative.add(node.module)
        elif isinstance(node, ast.ImportFrom):
            outside.add(node.module.split(".")[0])
    assert relative <= {"config", "models"}, relative
    assert outside <= sys.stdlib_module_names, outside - sys.stdlib_module_names

"""Die Preisdatei als eigenes Modul (Issue #78): read_price_file() mit eigenem Pfad, Form des Ergebnisses, Reihenfolge
der Fehlertexte und der Prüfungen eines Eintrags. Die einzelnen Fehlertexte und das Überlagern der Tabelle prüft
tests/test_costs.py über pricing.current_prices() (mit dem Umbau unverändert geblieben)."""
import ast
import sys
import textwrap
from datetime import date
from decimal import Decimal as D

import pytest

from helpers import PACKAGE_DIR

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

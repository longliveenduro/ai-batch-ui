"""Preise der Modelle (Issue #12): die Kosten des gewählten Modells als Text für die Infobox in der Seitenleiste, die
Liste der Modelle im Feld „Modell“ (Issue #11) und das vorausgewählte Modell (Issue #45). Ohne Streamlit.

Die Daten dazu stehen nicht hier, sondern in der Modelltabelle MODELS (models.py, Issue #64): die Preise samt Stand
(PRICES_AS_OF), die Denktiefen und das Kennzeichen „bestes Modell“. Ändert sich ein Preis oder kommt ein Modell dazu,
wird nur diese Tabelle angepasst (README, Abschnitt 9.2). Dieses Modul rechnet mit ihr und überlagert sie mit der
Preisdatei.

Eigene Preise (Issue #39): Die optionale Datei conf/prices.toml ändert Preise oder ergänzt Modelle, ohne dass der
Quelltext angefasst wird (README, Abschnitt 6.6). Gelesen und geprüft wird sie in pricefile.py (Issue #78). Alle
Funktionen dieses Moduls rechnen mit der geltenden Tabelle, die current_prices() liefert: die eingebaute Tabelle,
überlagert von der Datei (nur die Preise eines Modells, nie seine Denktiefen und nie das Kennzeichen „bestes Modell“).
Die eingebaute Tabelle selbst bleibt unverändert.
"""
from collections import namedtuple
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal as D

from .config import PROVIDER_CLAUDE, PROVIDER_GEMINI
from .models import PRICES_AS_OF, Model, best_model, built_in
from .pricefile import read_price_file

BATCH_FACTOR = D("0.5")  # Batch kostet bei Gemini, OpenAI und Claude die Hälfte des Standardpreises
# Claude: Das Schreiben in den Cache kostet ein Vielfaches des Eingabepreises, je nach Lebensdauer der Cache-Marke (die
# App nutzt CLAUDE_CACHE_TTL, ein Test prüft, dass sie hier steht). Der Batch-Rabatt gilt zusätzlich.
CLAUDE_CACHE_WRITE = {"5m": D("1.25"), "1h": D("2")}


def today():
    """Heutiges Datum (eine eigene Funktion, damit Tests es ersetzen können)."""
    return date.today()


def run_day(created):
    """Tag, dessen Preise für einen Lauf gelten (Issue #39): der Tag, an dem er gestartet wurde (Feld created des
    Eintrags, ISO-Format). Fehlt die Angabe oder ist sie unlesbar, gilt heute."""
    try:
        return datetime.fromisoformat(created).date()
    except (TypeError, ValueError):
        return today()


# Die geltende Preistabelle: table {Anbieter: {Modell: Eintrag (models.Model)}} wie models.built_in(), own {Anbieter:
# Modelle aus der Datei}, problems die Texte zu Fehlern in der Datei.
PriceBook = namedtuple("PriceBook", "table own problems")


def current_prices():
    """Die geltende Preistabelle (Issue #39): die eingebaute Tabelle (models.built_in()), überlagert von der
    Preisdatei. Ein Modell aus der Datei ersetzt alle Preisstände und Stufen des Modells (seine Denktiefen und das
    Kennzeichen „bestes Modell“ bleiben), ein neuer Name kommt hinter die eingebauten Modelle, ohne Denktiefen (bei
    gleichem Preis bestimmt diese Reihenfolge die der Auswahl). Die Datei wird bei jedem Aufruf gelesen: Ein geänderter
    Preis gilt beim nächsten Rerun, die App braucht keinen Neustart. Wer in einer Schleife rechnet, ruft sie einmal auf
    und reicht die Tabelle weiter."""
    own, problems = read_price_file()
    table = built_in()
    for provider, by_name in own.items():
        models = table.setdefault(provider, {})
        for name, periods in by_name.items():
            known = models.get(name)
            models[name] = replace(known, prices=periods) if known else Model(provider, name, prices=periods)
    return PriceBook(table, {p: set(models) for p, models in own.items()}, problems)


def find_model(provider, model, table=None):
    """Name des Modells in der Tabelle oder None. Groß- und Kleinschreibung, ein Vorspann „models/“ und ein
    angehängter Stand (gpt-6-astra-2026-09-01) ändern nichts. Eine andere Fassung (gpt-6-astra-pro) ist ein anderes
    Modell. Ohne table gilt die geltende Tabelle (current_prices()). Von einer Tabelle zählen nur die Namen:
    {Anbieter: {Modellname: …}}, so auch bei models.built_in()."""
    table = current_prices().table if table is None else table
    name = model.strip().lower().removeprefix("models/")
    for known in sorted(table.get(provider, {}), key=len, reverse=True):
        if name == known or (name.startswith(known + "-") and name[len(known) + 1:][:1].isdigit()):
            return known
    return None


def _current(periods, on):
    """Der Preisstand aus periods, der am Tag on gilt: der letzte, der an diesem Tag schon begonnen hat."""
    return [p for p in periods if p.since is None or p.since <= on][-1]


def model_choices(provider, on=None):
    """Modelle des Anbieters für die Auswahl im Feld „Modell“ (Issue #11): die Modelle der Tabelle, das teuerste
    zuerst, also nach dem Ausgabepreis (erste Stufe, kurze Prompts) am Tag on (Voreinstellung: heute). Bei gleichem
    Preis gilt die Reihenfolge der Tabelle. Weil sich Preise ändern, kann sich die Reihenfolge an einem Stichtag ändern
    (bei Gemini 4 am 01.12.2026). Modelle aus conf/prices.toml gehören dazu (MAX_MODELS gilt nur für MODELS). Ein
    Anbieter ohne Eintrag ergibt eine leere Liste. Vorausgewählt ist nicht unbedingt das erste: default_model()."""
    on = on or today()
    models = current_prices().table.get(provider, {})
    return sorted(models, key=lambda name: _current(models[name].prices, on).tiers[0].output,
                  reverse=True)  # stabil bei Gleichstand


def default_model(provider, on=None):
    """Das vorausgewählte Modell des Anbieters (Issue #45): sein bestes Modell (best_model(), das Kennzeichen best in
    MODELS), nicht das teuerste. Es steht nicht unbedingt vorn in model_choices(), denn dort gilt der Preis (bei OpenAI
    das ältere gpt-6-astra vor dem besseren gpt-6.2-astra, bei Gemini 4 bis 30.11.2026 Neon vor Carbon). Die
    Voreinstellung hängt deshalb nicht vom Tag ab. Nennt die Tabelle für den Anbieter kein bestes Modell, oder steht
    es nicht in der Liste, gilt der erste Eintrag der Liste. on wie bei model_choices(): Es bestimmt nur diesen
    Rückfall."""
    choices = model_choices(provider, on)
    best = best_model(provider)
    return best if best in choices else choices[0]


def price_text(value):
    """Preis im deutschen Format: mindestens zwei, höchstens vier Nachkommastellen (2,00 oder 0,0375)."""
    whole, _, fraction = f"{value:.4f}".partition(".")
    return f"{whole},{fraction.rstrip('0').ljust(2, '0')}"


def _tokens(count):
    return f"{count:,}".replace(",", ".")


def _tier_name(tiers, k):
    """Zusatz zum Namen der Stufe k: leer bei nur einer Stufe, sonst die Grenzen des Prompts."""
    if len(tiers) == 1:
        return ""
    lower, upper = (tiers[k - 1].up_to if k else None), tiers[k].up_to
    if lower and upper:
        return f", Prompt über {_tokens(lower)} bis {_tokens(upper)} Token"
    return f", Prompt bis {_tokens(upper)} Token" if upper else f", Prompt über {_tokens(lower)} Token"


def price_tier(table, provider, key, on, prompt_tokens):
    """Preise (Eingabe, Ausgabe, Cache) in USD je 1 Mio. Token, die für das Modell key am Tag on bei einem Prompt dieser
    Länge gelten (Issue #39): die erste Stufe, deren Obergrenze der Prompt nicht überschreitet, bei einem längeren die
    letzte. table ist die Tabelle von current_prices(), key ein Name aus find_model()."""
    for tier in _current(table[provider][key].prices, on).tiers:
        if tier.up_to is None or prompt_tokens <= tier.up_to:
            return tier.input, tier.output, tier.cache


def _rows(provider, tiers):
    """Zeilen (Abrechnungsart, Eingabe, Ausgabe, Cache) eines Preisstands: Batch, bei Gemini auch der Hintergrund-Modus
    (Long Decode, er kostet den Standardpreis)."""
    modes = [("Batch", BATCH_FACTOR)]
    if provider == PROVIDER_GEMINI:
        modes.append(("Hintergrund (Long Decode)", D(1)))
    return [(name + _tier_name(tiers, k), *(price * factor for price in (tier.input, tier.output, tier.cache)))
            for name, factor in modes for k, tier in enumerate(tiers)]


def model_costs(provider, model, on=None):
    """Kosten des Modells je 1 Mio. Token in USD am Tag on (Voreinstellung: heute), bei einem Modell ohne Preis None:
    {"model": Name in der Tabelle, "rows": [(Abrechnungsart, Eingabe, Ausgabe, Cache), ...], "later": [(ab Datum,
    Zeilen)], "custom": True bei Preisen aus conf/prices.toml}. "later" nennt die Preisstände, die erst nach on
    beginnen."""
    book = current_prices()
    key = find_model(provider, model, book.table)
    if key is None:
        return None
    on = on or today()
    periods = book.table[provider][key].prices
    later = [p for p in periods if p.since is not None and p.since > on]
    return {"model": key, "rows": _rows(provider, _current(periods, on).tiers),
            "later": [(p.since, _rows(provider, p.tiers)) for p in later],
            "custom": key in book.own.get(provider, ())}


def _table(rows):
    lines = ["| | Eingabe | Ausgabe | Cache |", "|---|--:|--:|--:|"]
    return lines + [f"| {name} | {price_text(i)} | {price_text(o)} | {price_text(c)} |" for name, i, o, c in rows]


def costs_markdown(provider, model, on=None):
    """Text der Infobox als Markdown: die Kosten des Modells, bei einem schon bekannten Preiswechsel mit einer zweiten
    Tabelle für die späteren Preise. Ohne Preis für das Modell steht dort ein Hinweis, ohne Modellnamen gibt es None.
    Die Zahlen stehen ohne Währungszeichen da (die Überschrift nennt USD): Ein $ würde Streamlit als Formel lesen."""
    name = model.strip()
    if not name:
        return None
    costs = model_costs(provider, model, on)
    if costs is None:
        shown = name.replace("`", "")
        known = ", ".join(f"`{k}`" for k in model_choices(provider, on))  # in der Reihenfolge der Combobox
        return (f"**Kosten in USD je 1 Mio. Token**\n\nFür `{shown}` ist kein Preis hinterlegt (bekannt: {known}). "
                "Den Preis nennt die Preisseite des Anbieters.")
    lines = [f"**Kosten in USD je 1 Mio. Token:** `{costs['model']}`", "", *_table(costs["rows"])]
    for since, rows in costs["later"]:
        lines += ["", f"**Ab {since:%d.%m.%Y}**", "", *_table(rows)]
    return "\n".join(lines)


def costs_caption(custom=False):
    """Zeile unter der Infobox: was die Ausgabe einschließt und wie alt die Preise sind. Bei eigenen Preisen aus
    conf/prices.toml (custom) steht dort, woher sie kommen, statt des Stands der eingebauten Tabelle."""
    if custom:
        return ("Ausgabe einschließlich Denk-Token. Eigene Preise aus conf/prices.toml: Für dieses Modell gilt, was "
                "dort steht. Preise ändern sich, maßgeblich ist die Preisseite des Anbieters.")
    return (f"Ausgabe einschließlich Denk-Token. Stand der Preise: {PRICES_AS_OF:%d.%m.%Y}. Preise ändern sich, "
            "maßgeblich ist die Preisseite des Anbieters.")


def costs_help(provider):
    """Erklärung zur Infobox (Tooltip der Zeile darunter), je Anbieter ergänzt um das, was bei ihm anders ist."""
    text = ("Batch kostet die Hälfte des Standardpreises. Cache: Eingabe-Token, die aus dem Cache gelesen werden "
            "und weniger kosten als neue Eingabe-Token.")
    if provider == PROVIDER_GEMINI:
        text += (" Der Hintergrund-Modus (Long Decode) kostet den Standardpreis und berechnet die Eingabe bei jedem "
                 "Schritt von 64K Token erneut, meist als Cache.")
    if provider == PROVIDER_CLAUDE:
        text += (" Einen Cache-Treffer gibt es nur mit dem Kästchen „Dateien im Prompt-Cache halten“. Das Schreiben in "
                 "den Cache kostet extra und steht hier nicht.")
    return text + " Eigene Preise stehen in conf/prices.toml (README, Abschnitt 6.6)."

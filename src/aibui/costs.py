"""Geschätzte Kosten eines Laufs (Issue #39): aus den Token der Ergebniszeilen und den Preisen des Moduls pricing. Ohne
Streamlit.

Keine der drei APIs nennt die Kosten einer Anfrage in der Antwort, sie liefert nur Token-Zahlen. Die Kosten-APIs von
Anthropic und OpenAI brauchen einen Admin-Key und liefern nur Tagessummen. Darum rechnet die App selbst: Token mal
Preis je 1 Mio. Token, mit den Preisen der Kosten-Infobox (auch den eigenen aus conf/prices.toml) und dem Preisstand des
Tages, an dem der Lauf gestartet wurde. Das ist eine Schätzung, keine Abrechnung. Die Rechnung geht sofort, eine spätere
Abfrage beim Anbieter entfällt. Die Anzeige steht in views.show_rows() (README, „Bedienung“).
"""
from decimal import Decimal as D

from .pricing import BATCH_FACTOR, current_prices, find_model, price_text, price_tier, run_day
from .providers import PROVIDERS
from .records import Row, token_count

MILLION = 1_000_000  # die Preise gelten je 1 Mio. Token

# Betriebsart eines Eintrags (providers.entry_mode) -> (wie der Satz die Abrechnung nennt, Faktor auf den
# Standardpreis). Der ältere synchrone Modus lief zum Standardpreis, ohne Rabatt.
KINDS = {
    "batch": ("als Batch", BATCH_FACTOR),
    "background": ("im Hintergrund-Modus (Standardpreis)", D(1)),
    "sync": ("zum Standardpreis (älterer synchroner Lauf)", D(1)),
}
# Wo ein Anbieter den Hintergrund-Modus kennt (providers.PROVIDERS, has_background), rechnet der Vergleich dieselben
# Token in der anderen Betriebsart: Betriebsart -> (andere Betriebsart, Satzanfang des Vergleichs).
COMPARISON = {"batch": ("background", "Im Hintergrund-Modus"), "background": ("batch", "Als Batch")}


def _cache_writes(provider, row: Row):
    """Das Schreiben in den Cache einer Zeile als (Token, Token mal Preisfaktor), berechnet mit der Funktion
    cache_writes aus dem Eintrag des Anbieters in PROVIDERS (Issue #87). Hat er keine, zählt es nicht (0, 0)."""
    spec = PROVIDERS.get(provider)
    if not spec or not spec.cache_writes:
        return 0, D(0)
    usage = row.get("usage") if isinstance(row.get("usage"), dict) else {}
    return spec.cache_writes(usage)


def standard_cost(provider, row: Row, prices):
    """Kosten einer Ergebniszeile zum Standardpreis in USD (Decimal). prices ist (Eingabe, Ausgabe, Cache) je 1 Mio.
    Token der Stufe, die zur Länge des Prompts passt (pricing.price_tier()). „Eingabe“ der Zeile schließt die Token aus
    dem Cache ein (und wo der Anbieter das Schreiben in den Cache ausweist, auch die dafür geschriebenen): Neu berechnet
    wird nur der Rest, die Cache-Token kosten den Cache-Preis. Die Ausgabe ist Denken plus Antwort. Die Tool-Use-Token
    (tool, Gemini: Ergebnisse der Code-Ausführung, die das Modell erneut liest, Issue #137) stehen nicht in „Eingabe“
    und kosten den vollen Eingabepreis, so nennt es Googles Preisseite: Für sie gibt es keinen Cache-Preis."""
    price_in, price_out, price_cache = prices
    cached = token_count(row, "cached")
    written, weight = _cache_writes(provider, row)
    fresh = max(token_count(row, "in") - cached - written, 0) + token_count(row, "tool")
    output = token_count(row, "think") + token_count(row, "out")
    return (fresh * price_in + weight * price_in + cached * price_cache + output * price_out) / MILLION


def _model_key(provider, table, model, api_model, rows: list[Row]):
    """Name des Modells eines Laufs in der Preistabelle oder None: zuerst das Modell des Eintrags, sonst das, das die
    API gemeldet hat (api_model und die Zeilen)."""
    names = dict.fromkeys(n for n in (model, api_model, *(r.get("model") for r in rows)) if isinstance(n, str))
    return next((k for k in (find_model(provider, n, table) for n in names) if k), None)


def _comparison(spec, mode, total):
    """Vergleich mit der anderen Betriebsart als (Satzanfang, Kosten), wenn der Anbieter beide kennt (has_background),
    sonst None."""
    if not (spec and spec.has_background and mode in COMPARISON):
        return None
    other_mode, start = COMPARISON[mode]
    return start, total * KINDS[other_mode][1]


def run_costs(provider, mode, model, created, rows: list[Row], api_model=None):
    """Geschätzte Kosten eines Laufs in USD oder None, wenn die Preistabelle das Modell nicht kennt. mode ist die
    Betriebsart des Eintrags (providers.entry_mode()), created sein Startzeitpunkt (der Preisstand dieses Tages gilt,
    pricing.run_day()). Das Modell ist das des Eintrags, sonst das, das die API gemeldet hat (api_model und die Zeilen):
    So findet ein Alias wie claude-sonnet-latest den Preis über den Namen in der Antwort. Das Ergebnis:
    {"model": Name in der Tabelle, "mode": mode, "day": Tag des Preisstands, "phrase": wie der Satz die Abrechnung
    nennt, "custom": True bei Preisen aus conf/prices.toml, "rows": {Schlüssel: Kosten}, "total": Summe,
    "other": (Satzanfang, Kosten) bei einem Anbieter mit Hintergrund-Modus in der anderen Betriebsart, sonst None}.
    Zeilen ohne Token (Fehler) fehlen in "rows"."""
    book = current_prices()
    key = _model_key(provider, book.table, model, api_model, rows)
    if key is None:
        return None
    on = run_day(created)
    standard = {}
    for r in rows:
        if any(token_count(r, field) for field in ("in", "tool", "think", "out")):
            prices = price_tier(book.table, provider, key, on, token_count(r, "in"))
            standard[r["key"]] = standard_cost(provider, r, prices)
    phrase, factor = KINDS.get(mode, KINDS["batch"])
    total = sum(standard.values(), D(0))
    return {"model": key, "mode": mode, "day": on, "phrase": phrase, "custom": key in book.own.get(provider, ()),
            "rows": {k: v * factor for k, v in standard.items()}, "total": total * factor,
            "other": _comparison(PROVIDERS.get(provider), mode, total)}


# ---------- Texte ----------
def cost_text(value):
    """Betrag im deutschen Format wie die Preise (zwei bis vier Nachkommastellen). Ein Rest unter 0,0001 würde als 0,00
    erscheinen und nach „kostenlos“ aussehen, darum steht dort „< 0,0001“."""
    return "< 0,0001" if 0 < value < D("0.0001") else price_text(value)


def row_cost_text(costs, key):
    """Kosten einer Zeile für die Zeile unter der Antwort, oder None (kein Preis, oder die Zeile hat keine Token)."""
    value = costs["rows"].get(key) if costs else None
    return None if value is None else f"Kosten ca. {cost_text(value)} USD"


def run_cost_text(costs, done, total):
    """Satz zu den Kosten eines Laufs, bei Gemini mit dem Vergleich Batch gegen Hintergrund-Modus. Sind erst done von
    total Prompts fertig (ein Hintergrund-Lauf kommt nach und nach), steht es dabei: Die Summe gilt nur für diese."""
    head = "Geschätzte Kosten" + (f" der bisher fertigen Prompts ({done} von {total})" if done < total else "")
    text = f"{head}: {cost_text(costs['total'])} USD {costs['phrase']}."
    if costs["other"]:
        start, value = costs["other"]
        text += f" {start} wären es bei gleichen Token {cost_text(value)} USD."
    return text


def no_price_text(model):
    """Hinweis, wenn die Preistabelle das Modell eines Laufs nicht kennt: Die Kosten lassen sich nicht schätzen."""
    shown = (model or "unbekannt").replace("`", "")
    return (f"Kosten: Für `{shown}` ist kein Preis hinterlegt, sie lassen sich nicht schätzen. Eigene Preise stehen in "
            "conf/prices.toml (README, „Eigene Preise“).")


def costs_note(provider, mode, custom=False):
    """Erklärung zu den Kosten (Tooltip der Zeile): wie gerechnet wird und was der Eintrag des Anbieters in PROVIDERS
    dazu ergänzt (comparison_note beim Vergleich der Betriebsarten, costs_note z. B. zum Schreiben in den Cache)."""
    spec = PROVIDERS.get(provider)
    text = ("Berechnet aus den Token der Antworten und den Preisen der Kosten-Infobox in der Seitenleiste, mit dem "
            "Preisstand des Tages, an dem der Lauf gestartet wurde. Eine Schätzung, keine Abrechnung: Maßgeblich "
            "ist die Rechnung des Anbieters. Eingabe-Token aus dem Cache zählen zum Cache-Preis, Denk-Token zur "
            "Ausgabe.")
    if spec and spec.comparison_note and mode in COMPARISON:
        text += f" {spec.comparison_note}"
    if spec and spec.costs_note:
        text += f" {spec.costs_note}"
    if custom:
        text += " Für dieses Modell gelten die Preise aus conf/prices.toml."
    return text

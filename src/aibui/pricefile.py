"""Die Preisdatei conf/prices.toml (Issue #39, als eigenes Modul seit Issue #78): lesen, prüfen und in Preisstände
umsetzen, ohne Streamlit.

Die Datei ist optional und nur eine Quelle für Preise (README, „Eigene Preise“): Sie nennt keine Denktiefen und kein
bestes Modell. read_price_file() liefert die Preise je Anbieter und Modell als Preisstände (models.Period) und die
Fehlertexte für die Anzeige. Welche Preise gelten, bestimmt pricing.current_prices(): Es überlagert die eingebaute
Tabelle (models.built_in()) mit diesem Ergebnis.

Ein Fehler macht nur das betroffene Modell ungültig, ein Fehler im TOML selbst die ganze Datei, die App läuft weiter.
Die Schritte: _read() liest die Datei, _entry() prüft einen Eintrag [[price]], _collect() ordnet die Einträge den
Modellen zu und _assemble() macht aus ihnen die Preisstände jedes Modells (_periods()).
"""
import tomllib
from datetime import date, datetime
from decimal import Decimal as D
from math import isfinite

from .config import PRICES_FILE
from .models import Period, Tier, built_in

_REQUIRED = ("provider", "model", "input", "output", "cache")  # Schlüssel eines Eintrags [[price]], die nötig sind
_OPTIONAL = ("from", "up_to")  # ab welchem Tag der Preis gilt, bis zu welcher Prompt-Länge (Stufe)


def _provider(value):
    name = value.strip().lower() if isinstance(value, str) else ""
    providers = list(built_in())  # die Anbieter der Modelltabelle, in der Reihenfolge der Auswahl in der Seitenleiste
    for provider in providers:
        if provider.lower() == name:
            return provider
    raise ValueError("provider muss " + ", ".join(providers[:-1]) + " oder " + providers[-1] + " sein")


def _model_name(value):
    """Name wie die Namen in MODELS: klein geschrieben, ohne Vorspann „models/“."""
    name = value.strip().lower().removeprefix("models/") if isinstance(value, str) else ""
    if not name or any(c.isspace() for c in name):
        raise ValueError("model muss ein Modellname ohne Leerzeichen sein")
    return name


def _price(value, key):
    """Preis aus der Datei als Decimal: eine endliche Zahl ab 0 (ein Wahrheitswert oder ein Text ist keine)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key} muss eine Zahl ab 0 sein")
    if (isinstance(value, float) and not isfinite(value)) or value < 0:
        raise ValueError(f"{key} muss eine Zahl ab 0 sein")
    return D(str(value))


def _limit(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("up_to muss eine ganze Zahl über 0 sein (Token)")
    return value


def _day(value):
    """Datum aus der Datei: ein TOML-Datum (2026-12-01) oder ein Text im selben Format."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            pass
    raise ValueError("from muss ein Datum sein (zum Beispiel 2026-12-01)")


def _keys(raw):
    """Die Schlüssel eines Eintrags prüfen: Unbekannte Schlüssel gelten auch als Fehler, sonst bliebe ein Tippfehler in
    from oder up_to stumm und der Preis gälte falsch."""
    unknown = [k for k in raw if k not in (*_REQUIRED, *_OPTIONAL)]
    if unknown:
        raise ValueError("unbekannter Schlüssel: " + ", ".join(unknown))
    missing = [k for k in _REQUIRED if k not in raw]
    if missing:
        raise ValueError(f"{', '.join(missing)} {'fehlt' if len(missing) == 1 else 'fehlen'}")


def _entry(raw):
    """Ein Eintrag [[price]] als (Anbieter, Modell, ab, bis Prompt-Länge, (Eingabe, Ausgabe, Cache)). Jeder Fehler ist
    ein ValueError mit dem Grund. Geprüft wird in dieser Reihenfolge: Schlüssel, die drei Preise, from, up_to, zuletzt
    Anbieter und Modell (der Grund ist also der erste Fehler in dieser Reihenfolge)."""
    if not isinstance(raw, dict):
        raise ValueError("kein Eintrag [[price]]")
    _keys(raw)
    prices = (_price(raw["input"], "input"), _price(raw["output"], "output"), _price(raw["cache"], "cache"))
    since = _day(raw["from"]) if "from" in raw else None
    limit = _limit(raw["up_to"]) if "up_to" in raw else None
    return _provider(raw["provider"]), _model_name(raw["model"]), since, limit, prices


def _who(raw):
    """(Anbieter, Modell) eines Eintrags, auch wenn etwas anderes an ihm falsch ist, sonst None."""
    try:
        return _provider(raw["provider"]), _model_name(raw["model"])
    except (KeyError, TypeError, ValueError):
        return None


def _periods(found):
    """Preisstände eines Modells (Period) aus {ab: {Obergrenze: (Eingabe, Ausgabe, Cache)}}. Der erste Preisstand gilt
    von jeher, in jedem hat die letzte Stufe keine Obergrenze. Sonst ein ValueError."""
    if None not in found:
        raise ValueError("der erste Preisstand muss ohne from stehen (er gilt von jeher)")
    periods = []
    for since in sorted(found, key=lambda s: (s is not None, s or date.min)):
        tiers = found[since]
        if None not in tiers:
            raise ValueError("die letzte Stufe braucht einen Eintrag ohne up_to"
                             + (f" (Preisstand ab {since:%d.%m.%Y})" if since else ""))
        periods.append(Period(tuple(Tier(*tiers[limit], up_to=limit)
                                    for limit in sorted(tiers, key=lambda x: (x is None, x or 0))), since=since))
    return tuple(periods)


def _read(path, label):
    """Die Datei lesen: (Einträge [[price]], Probleme). Fehlt die Datei, gibt es weder Einträge noch Probleme (sie ist
    optional). Lässt sie sich nicht lesen oder ist sie kein gültiges TOML, gibt es nur das Problem. Ein Abschnitt außer
    [[price]] ist ein Problem, die Einträge gelten trotzdem."""
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return [], []
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:  # auch eine fehlende Berechtigung
        return [], [f"{label} lässt sich nicht lesen ({e}). Es gelten die eingebauten Preise."]
    problems = [f"{label}: Unbekannter Abschnitt „{key}“, erlaubt sind nur Einträge [[price]]."
                for key in data if key != "price"]
    entries = data.get("price", [])
    if not isinstance(entries, list):
        return [], problems + [f"{label}: „price“ muss mit doppelten eckigen Klammern stehen: [[price]]."]
    return entries, problems


def _collect(entries, label):
    """Die Einträge den Modellen zuordnen: (found, bad, skipped). found ist {(Anbieter, Modell): {ab: {Obergrenze:
    Preise}}}, bad {(Anbieter, Modell): der erste Fehler eines Eintrags dieses Modells}, skipped sind die Texte zu
    Einträgen, bei denen schon Anbieter oder Modell nicht zu erkennen sind (sie treffen kein Modell)."""
    found, bad, skipped = {}, {}, []
    for n, raw in enumerate(entries, 1):
        try:
            provider, model, since, limit, prices = _entry(raw)
            tiers = found.setdefault((provider, model), {}).setdefault(since, {})
            if limit in tiers:
                raise ValueError("zwei Einträge mit demselben from und up_to")
            tiers[limit] = prices
        except ValueError as e:
            who = _who(raw)
            if who:
                bad.setdefault(who, f"Eintrag {n}: {e}")
            else:
                skipped.append(f"{label}, Eintrag {n}: {e}. Der Eintrag gilt nicht.")
    return found, bad, skipped


def _assemble(found, bad):
    """Aus den Einträgen jedes Modells seine Preisstände machen: (Preise, Fehler). Preise ist {Anbieter: {Modell:
    Preisstände}}, Fehler {(Anbieter, Modell): Grund} für die Modelle, deren Einträge nicht zusammenpassen (die Modelle
    aus bad bleiben außen vor, sie sind schon ungültig)."""
    table, failed = {}, {}
    for (provider, model), by_day in found.items():
        if (provider, model) in bad:
            continue
        try:
            table.setdefault(provider, {})[model] = _periods(by_day)
        except ValueError as e:
            failed[(provider, model)] = str(e)
    return table, failed


def read_price_file(path=None):
    """Die Preisdatei conf/prices.toml (PRICES_FILE) lesen: (Preise, Probleme). Preise ist {Anbieter: {Modell:
    Preisstände}} mit Preisständen als Tupel von Period, Probleme eine Liste von Texten für die Anzeige. Die Datei ist
    nur eine Quelle für Preise (sie nennt keine Denktiefen und kein bestes Modell). Sie ist optional: Fehlt
    sie, ist beides leer. Jeder Eintrag [[price]] ist ein Preis (Anbieter, Modell, ab Datum, bis Prompt-Länge), die
    Einträge eines Modells ergeben seine Preisstände und Stufen. Ein Fehler macht nur das betroffene Modell ungültig
    (es gelten dann die eingebauten Preise), ein Fehler im TOML selbst die ganze Datei. Nichts davon bricht die App
    ab. Die Texte stehen in dieser Reihenfolge: Abschnitte außer [[price]], Einträge ohne erkennbares Modell, dann je
    Modell der erste Fehler."""
    path = path or PRICES_FILE
    label = f"{path.parent.name}/{path.name}"
    entries, problems = _read(path, label)
    found, bad, skipped = _collect(entries, label)
    table, failed = _assemble(found, bad)
    problems += skipped
    problems += [f"{label}, {provider} „{model}“: {reason}. Die Preise dieses Modells aus der Datei gelten nicht."
                 for (provider, model), reason in {**bad, **failed}.items()]
    return table, problems

"""Modelldaten (Issue #64): eine Tabelle mit einem Eintrag je Modell, ohne Streamlit. Zu jedem Modell gehören sein
Anbieter, seine Preise (mit Preisständen und Stufen), die Denktiefen, die es kennt, und das Kennzeichen „bestes Modell“.
Preise, Liste der Modelle im Feld „Modell“ (Issue #11), Voreinstellung dort (Issue #45) und Stufen im Feld „Denktiefe“
(Issue #10) lesen alle diese eine Tabelle: pricing.py rechnet mit den Preisen, efforts.py liest die Denktiefen.

Die Anbieter nennen ihre Preise, die Denktiefen und das beste Modell nicht über die API, darum stehen sie fest in
MODELS (Stand: PRICES_AS_OF und EFFORTS_AS_OF, Quellen in der README, „Verifikationsstand und Quellen“). Ändert sich
ein Preis oder kommt ein Modell dazu, wird nur MODELS angepasst (docs/entwickeln.md, „Rezepte“). Aus demselben Grund
kommt die Liste der Modelle aus der Tabelle und nicht aus der Modellliste der API: Die Modelllisten der Anbieter
nennen keine Preise, eine Sortierung nach Kosten wäre damit nicht möglich, und keine nennt eine Rangfolge oder die
Denktiefen je Modell. Abgelöste oder abgeschaltete Modelle bleiben mit ``retired=True`` für die historische
Kostenschätzung und Denktiefen in MODELS, erscheinen aber nicht in der Auswahl (Issue #141).

Die Einträge sind unveränderliche Dataclasses (ein Tippfehler im Namen eines Felds ist schon beim Import ein
TypeError). Die Datei conf/prices.toml (Issue #39, README, „Eigene Preise“) ändert nur die Preise eines Modells oder
ergänzt Modelle ohne Denktiefen: Das macht pricing.current_prices(), diese Tabelle bleibt unverändert.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal as D

from .config import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI

PRICES_AS_OF = date(2026, 12, 18)  # Tag, an dem die Preise mit den Preisseiten der Anbieter abgeglichen wurden
EFFORTS_AS_OF = date(2026, 12, 18)  # Tag, an dem die Denktiefen mit den Modellseiten der Anbieter abgeglichen wurden
MAX_MODELS = 5  # so viele Modelle zeigt die Auswahl je Anbieter höchstens: die aktuellen (ein Test prüft die Tabelle)


@dataclass(frozen=True)
class Tier:
    """Eine Preisstufe: Preise in USD je 1 Mio. Token im Standardtarif für Prompts bis up_to Token. Die Ausgabe
    schließt die Denk-Token ein."""
    input: D  # Eingabe-Token, ohne die aus dem Cache
    output: D  # Ausgabe-Token, einschließlich der Denk-Token
    cache: D  # Eingabe-Token, die aus dem Cache gelesen werden
    up_to: int | None = field(default=None, kw_only=True)  # Prompt bis … Token, None: keine Obergrenze (letzte Stufe)


@dataclass(frozen=True)
class Period:
    """Ein Preisstand: Er gilt ab dem Tag since (None: von jeher) bis zum nächsten. Die letzte Stufe hat keine
    Obergrenze: Ist der Prompt länger als die Grenze der Stufe davor, gilt ihr Preis für die ganze Anfrage."""
    tiers: tuple[Tier, ...]  # von der kürzesten zur längsten Prompt-Länge
    since: date | None = field(default=None, kw_only=True)  # gültig ab, der erste Preisstand eines Modells hat None


@dataclass(frozen=True)
class Model:
    """Ein Eintrag der Tabelle: ein Modell eines Anbieters mit allem, was die App über es weiß."""
    provider: str  # PROVIDER_GEMINI, PROVIDER_OPENAI oder PROVIDER_CLAUDE
    name: str  # klein geschrieben, ohne Datumsstand (so nennt es find_model())
    prices: tuple[Period, ...] = field(kw_only=True)  # Preisstände: der erste gilt von jeher, danach nach Tag geordnet
    efforts: tuple[str, ...] = field(default=(), kw_only=True)  # Stufen der Denktiefe, niedrigste zuerst, ohne Standard
    best: bool = field(default=False, kw_only=True)  # das beste Modell des Anbieters (genau eines je Anbieter)
    retired: bool = field(default=False, kw_only=True)  # abgelöst/abgeschaltet: nicht in der Auswahl (Issue #141)


# Preisstände, die mehrere Modelle teilen
_PRICES_CARBON_ARGON = (  # Einführungspreis bis 30.11.2026, ab 01.12.2026 doppelt so hoch
    Period((Tier(D("2"), D("10"), D("0.10")),)),
    Period((Tier(D("4"), D("20"), D("0.20")),), since=date(2026, 12, 1)),
)
_PRICES_HELIUM_HYDROGEN = (Period((Tier(D("1.50"), D("7.50"), D("0.075")),)),)
_PRICES_OPENAI_FRONTIER = (
    Period((Tier(D("8"), D("40"), D("0.40"), up_to=272_000),
            Tier(D("16"), D("60"), D("0.80")))),
)
# Stufen der Denktiefe, die mehrere Modelle teilen, von der niedrigsten zur höchsten, ohne „Standard“
_LEVELS_GEMINI_4 = ("low", "medium", "high")  # Carbon und Argon, höchste Stufe high
_LEVELS_GEMINI_4_XHIGH = (*_LEVELS_GEMINI_4, "xhigh")  # Neon und Hydrogen
_LEVELS_GEMINI_ALL = ("minimal", *_LEVELS_GEMINI_4_XHIGH)  # Helium
_LEVELS_OPENAI_NO_NONE = ("low", "medium", "high", "xhigh", "max")  # die Modelle, die „none“ ablehnen
_LEVELS_OPENAI_ALL = ("none", *_LEVELS_OPENAI_NO_NONE)
_LEVELS_CLAUDE_ALL = ("low", "medium", "high", "xhigh", "max")  # alle fünf Stufen kennen alle vier aktuellen Modelle

# Die Tabelle: ein Eintrag je Modell, nach Anbieter geordnet, der Reihenfolge der Anbieter in providers.PROVIDERS.
#
# Preise: USD je 1 Mio. Token im Standardtarif, wie die Preisseite des Anbieters sie nennt, als Decimal (aus einem Text,
# nie aus einer Fließkommazahl). Der Batch wird nicht eingetragen, er ergibt sich mit pricing.BATCH_FACTOR.
# Die Tabelle speist auch die Liste der Modelle im Feld „Modell“ (pricing.model_choices()): höchstens MAX_MODELS je
# Anbieter zählen als auswählbar (retired=False). Abgelöste oder abgeschaltete Modelle (retired=True) belegen keinen
# Platz in MAX_MODELS und tragen nie best=True, bleiben aber für historische Kostenschätzung und Denktiefen erhalten.
# Bei gleichem Preis gilt die Reihenfolge hier, das neuere oder stärkere Modell steht zuerst.
#
# Denktiefen (efforts): Gemini: Googles Tabelle der Denkstufen je Modell (die Gemini-4-Modelle lehnen „minimal“ ab,
# gemini-helium kennt alle fünf Stufen inkl. „minimal“).
# OpenAI: reasoning.effort laut Modellseite. Zu gpt-6.3-astra und gpt-6.2-sol steht dort nur, dass „none“ abgelehnt
# wird. Die Liste folgt dem Migrationshinweis (statt „none“ oder „minimal“ nimm „low“) und den Beispielen der Doku,
# „minimal“ fehlt deshalb. Claude: Die Seite zu Effort nennt für alle vier Modelle alle fünf Stufen.
#
# Bestes Modell (best=True, je Anbieter genau eines, Issue #45): Es ist im Feld „Modell“ vorausgewählt
# (pricing.default_model()). Das ist nicht das teuerste: Die Liste ist nach Preis sortiert (Issue #11), und der Preis
# sagt nichts über die Qualität (bei OpenAI kostet gpt-6-astra mehr als das bessere gpt-6.3-astra, bei Gemini 4 ist
# bis 30.11.2026 Neon teurer als Carbon). Keine API nennt das beste Modell, es folgt der Selbstauskunft des Anbieters
# (README, „Verifikationsstand und Quellen“). Kommt ein stärkeres Modell, wandert das Kennzeichen (docs/entwickeln.md,
# „Rezepte“). Modelle aus conf/prices.toml tragen es nie.
MODELS = (
    # Gemini 4: Der Preis gilt für das ganze 1-Mio.-Fenster, ohne Stufen nach der Länge des Prompts
    Model(PROVIDER_GEMINI, "gemini-4-carbon", prices=_PRICES_CARBON_ARGON, efforts=_LEVELS_GEMINI_4,
          best=True),  # Googles Modell für die schwersten Projekte, Neon liegt darunter
    Model(PROVIDER_GEMINI, "gemini-4-neon", efforts=_LEVELS_GEMINI_4_XHIGH,
          prices=(Period((Tier(D("3"), D("15"), D("0.15")),)),)),
    Model(PROVIDER_GEMINI, "gemini-helium", prices=_PRICES_HELIUM_HYDROGEN, efforts=_LEVELS_GEMINI_ALL),
    Model(PROVIDER_GEMINI, "gemini-4-hydrogen", prices=_PRICES_HELIUM_HYDROGEN, efforts=_LEVELS_GEMINI_4_XHIGH),
    Model(PROVIDER_GEMINI, "gemini-4-argon", prices=_PRICES_CARBON_ARGON, efforts=_LEVELS_GEMINI_4,
          retired=True),  # am 15.12.2026 abgeschaltet, bleibt für historische Kostenschätzung

    # OpenAI: ab 272.000 Eingabe-Token gilt für die ganze Anfrage die zweite Stufe: Eingabe und Cache das Doppelte,
    # Ausgabe das 1,5-fache
    Model(PROVIDER_OPENAI, "gpt-6-astra", efforts=_LEVELS_OPENAI_NO_NONE,
          prices=(Period((Tier(D("10"), D("50"), D("1"), up_to=272_000),
                          Tier(D("20"), D("75"), D("2")))),)),
    Model(PROVIDER_OPENAI, "gpt-6.3-astra", prices=_PRICES_OPENAI_FRONTIER, efforts=_LEVELS_OPENAI_NO_NONE,
          best=True),  # OpenAIs neues Frontier-Modell (laut OpenAI besser und billiger als gpt-6-astra)
    Model(PROVIDER_OPENAI, "gpt-6.2-sol", efforts=_LEVELS_OPENAI_NO_NONE,
          prices=(Period((Tier(D("2"), D("10"), D("0.10"), up_to=272_000),
                          Tier(D("4"), D("15"), D("0.20")))),)),
    Model(PROVIDER_OPENAI, "gpt-6.1-terra", efforts=_LEVELS_OPENAI_ALL,
          prices=(Period((Tier(D("1"), D("5"), D("0.05"), up_to=272_000),
                          Tier(D("2"), D("7.50"), D("0.10")))),)),
    Model(PROVIDER_OPENAI, "gpt-6-luna", efforts=_LEVELS_OPENAI_ALL,
          prices=(Period((Tier(D("0.10"), D("0.50"), D("0.01"), up_to=272_000),
                          Tier(D("0.20"), D("0.75"), D("0.02")))),)),
    Model(PROVIDER_OPENAI, "gpt-6.2-astra", prices=_PRICES_OPENAI_FRONTIER, efforts=_LEVELS_OPENAI_NO_NONE,
          retired=True),  # am 11.12.2026 von gpt-6.3-astra abgelöst, bleibt für historische Kostenschätzung

    Model(PROVIDER_CLAUDE, "claude-fable-5-2", efforts=_LEVELS_CLAUDE_ALL,
          best=True,  # Anthropics fähigstes allgemein verfügbares Modell
          prices=(Period((Tier(D("8"), D("40"), D("0.20")),)),)),
    Model(PROVIDER_CLAUDE, "claude-opus-5-5", efforts=_LEVELS_CLAUDE_ALL,
          prices=(Period((Tier(D("4"), D("20"), D("0.20")),)),)),
    Model(PROVIDER_CLAUDE, "claude-sonnet-5-5", efforts=_LEVELS_CLAUDE_ALL,
          prices=(Period((Tier(D("2"), D("10"), D("0.10")),)),)),
    Model(PROVIDER_CLAUDE, "claude-haiku-5-5", efforts=_LEVELS_CLAUDE_ALL,
          prices=(Period((Tier(D("0.10"), D("0.50"), D("0.01"), up_to=100_000),
                          Tier(D("0.50"), D("2.50"), D("0.05")))),)),
)


def built_in() -> dict[str, dict[str, Model]]:
    """Die eingebaute Tabelle nach Anbieter und Name: {Anbieter: {Modell: Eintrag}}, in der Reihenfolge von MODELS. Bei
    jedem Aufruf ein neues Dict (die Einträge selbst sind unveränderlich): Wer es ändert, ändert nur seine Kopie."""
    table: dict[str, dict[str, Model]] = {}
    for model in MODELS:
        table.setdefault(model.provider, {})[model.name] = model
    return table


def best_model(provider: str) -> str | None:
    """Name des besten auswählbaren Modells des Anbieters (best=True und nicht retired) oder None, wenn die Tabelle
    keines nennt. Nur die eingebaute Tabelle zählt: Ein Modell aus conf/prices.toml ändert die Voreinstellung nie."""
    return next((model.name for model in MODELS if model.provider == provider and model.best and not model.retired),
                None)

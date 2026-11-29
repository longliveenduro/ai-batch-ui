"""Denktiefen der Modelle (Issue #10), ohne Streamlit: welche Stufen ein Modell laut Anbieter kennt und welche Optionen
das Feld „Denktiefe“ zeigt.

Die Stufen hängen vom Modell ab (gpt-6-astra kennt kein „none“, gemini-4-neon kennt „xhigh“, gemini-4-carbon nicht).
Keine der drei APIs nennt sie so, dass die App sie ohne Key und ohne Raten lesen könnte (README, Abschnitt 11).
Darum stehen sie fest in EFFORTS und werden gepflegt wie die Preise: Stand EFFORTS_AS_OF, Quellen in der README
(Abschnitt 13), Rezept in Abschnitt 9.2. Die Tabelle nennt dieselben Modelle wie PRICES, ein Test achtet darauf.
Für ein Modell, das sie nicht kennt, bietet das Feld alle Stufen des Anbieters an, und jede Stufe lässt sich eintippen:
Ändern sich die Namen bei einem neuen Modell, bleibt die App benutzbar, bis die Tabelle nachgezogen ist."""
from datetime import date

from .config import (CLAUDE_EFFORTS, OPENAI_EFFORTS, PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI, THINK_LEVELS)
from .pricing import find_model

STANDARD = "Standard"  # die erste Option jedes Felds: Es wird nichts gesendet, es gilt die Voreinstellung des Modells
EFFORTS_AS_OF = date(2026, 11, 29)  # Tag, an dem EFFORTS mit den Modellseiten der Anbieter abgeglichen wurde

_GEMINI_4 = ["low", "medium", "high"]  # Carbon und Argon, höchste Stufe high
_GEMINI_4_XHIGH = [*_GEMINI_4, "xhigh"]  # Neon und Hydrogen
_OPENAI_NO_NONE = ["low", "medium", "high", "xhigh", "max"]  # die Modelle, die „none“ ablehnen
_OPENAI_ALL = ["none", *_OPENAI_NO_NONE]
_CLAUDE_ALL = ["low", "medium", "high", "xhigh", "max"]  # alle fünf Stufen kennen alle vier aktuellen Modelle

# Stufen je Anbieter und Modell ohne „Standard“, von der niedrigsten zur höchsten. Die Schlüssel sind Modellnamen wie
# in PRICES. Gemini: Googles Tabelle der Denkstufen je Modell (die Gemini-4-Modelle lehnen „minimal“ ab). OpenAI:
# reasoning.effort laut Modellseite. Zu gpt-6.2-astra und gpt-6.2-sol steht dort nur, dass „none“ abgelehnt wird. Die
# Liste folgt dem Migrationshinweis (statt „none“ oder „minimal“ nimm „low“) und den Beispielen der Doku, „minimal“
# fehlt deshalb. Claude: Die Seite zu Effort nennt für alle vier Modelle alle fünf Stufen.
EFFORTS = {
    PROVIDER_GEMINI: {
        "gemini-4-carbon": _GEMINI_4,
        "gemini-4-argon": _GEMINI_4,
        "gemini-4-neon": _GEMINI_4_XHIGH,
        "gemini-4-hydrogen": _GEMINI_4_XHIGH,
    },
    PROVIDER_OPENAI: {
        "gpt-6-astra": _OPENAI_NO_NONE,
        "gpt-6.2-astra": _OPENAI_NO_NONE,
        "gpt-6.2-sol": _OPENAI_NO_NONE,
        "gpt-6.1-terra": _OPENAI_ALL,
        "gpt-6-luna": _OPENAI_ALL,
    },
    PROVIDER_CLAUDE: {
        "claude-fable-5-2": _CLAUDE_ALL,
        "claude-opus-5-5": _CLAUDE_ALL,
        "claude-sonnet-5-5": _CLAUDE_ALL,
        "claude-haiku-5-5": _CLAUDE_ALL,
    },
}
_ALL = {PROVIDER_GEMINI: THINK_LEVELS, PROVIDER_OPENAI: OPENAI_EFFORTS, PROVIDER_CLAUDE: CLAUDE_EFFORTS}


def all_levels(provider):
    """Alle Stufen des Anbieters ohne „Standard“ (config.THINK_LEVELS, OPENAI_EFFORTS, CLAUDE_EFFORTS): Sie gelten für
    ein Modell, das EFFORTS nicht kennt. Ein unbekannter Anbieter gilt wie Gemini, so wählt auch die Oberfläche."""
    return [level for level in _ALL.get(provider, THINK_LEVELS) if level != STANDARD]


def effort_levels(provider, model):
    """Die Stufen für das Modell als (Liste ohne „Standard“, bekannt). Bekannt ist ein Modell, das EFFORTS nennt: Dann
    ist es die Liste dieses Modells. Sonst sind es alle Stufen des Anbieters. Der Modellname wird wie bei den Preisen
    gelesen (pricing.find_model): Groß- und Kleinschreibung, ein Vorspann „models/“ und ein angehängter Stand wie in
    gpt-6-astra-2026-09-01 zählen nicht, eine andere Fassung wie gpt-6-astra-pro ist ein anderes Modell."""
    known = find_model(provider, model or "", EFFORTS)
    return (list(EFFORTS[provider][known]), True) if known else (all_levels(provider), False)


def effort_choices(provider, model, current=None):
    """Die Optionen des Felds „Denktiefe“: „Standard“, dann die Stufen des Modells (effort_levels). Der aktuelle Wert
    des Felds gehört immer dazu, auch ein eigener oder einer, den das Modell nicht kennt: So bleibt er sichtbar und
    wählbar, wie beim Feld „Modell“ (views.model_field)."""
    options = [STANDARD, *effort_levels(provider, model)[0]]
    return options + ([current] if current and current not in options else [])


def effort_note(provider, model, effort):
    """Hinweistext, wenn ein Modell aus EFFORTS die gewählte Stufe nicht kennt, sonst None. Die Stufe bleibt wählbar,
    denn die Tabelle kann veraltet sein. Kein Hinweis gibt es für „Standard“, für ein Modell ohne Eintrag (es lässt
    sich nichts sagen) und für eine Stufe aus der Liste des Modells."""
    levels, known = effort_levels(provider, model)
    if not known or effort == STANDARD or effort in levels:
        return None
    name = find_model(provider, model, EFFORTS)
    return (f"{name} kennt laut Doku die Denktiefe „{effort}“ nicht (bekannt: {', '.join(levels)}). Die API lehnt sie "
            f"voraussichtlich ab, der Fehler steht dann bei jedem Prompt im Ergebnis. Gilt sie inzwischen doch (die "
            f"Tabelle stammt vom {EFFORTS_AS_OF:%d.%m.%Y}), lässt sich der Lauf trotzdem starten.")

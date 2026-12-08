"""Denktiefen der Modelle (Issue #10), ohne Streamlit: welche Stufen ein Modell laut Anbieter kennt und welche Optionen
das Feld „Denktiefe“ zeigt.

Die Stufen hängen vom Modell ab (gpt-6-astra kennt kein „none“, gemini-4-neon kennt „xhigh“, gemini-4-carbon nicht).
Keine der drei APIs nennt sie so, dass die App sie ohne Key und ohne Raten lesen könnte (README, Abschnitt 11).
Darum stehen sie fest in der Modelltabelle MODELS (models.py, Feld efforts, Issue #64) und werden gepflegt wie die
Preise: Stand EFFORTS_AS_OF, Quellen in der README (Abschnitt 12), Rezept in Abschnitt 9.2. Dieses Modul liest sie nur.
Für ein Modell, das die Tabelle nicht kennt (auch eines, das nur in conf/prices.toml steht), bietet das Feld alle Stufen
des Anbieters an, und jede Stufe lässt sich eintippen: Ändern sich die Namen bei einem neuen Modell, bleibt die App
benutzbar, bis die Tabelle nachgezogen ist."""
from .config import (CLAUDE_EFFORTS, OPENAI_EFFORTS, PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI, THINK_LEVELS)
from .models import EFFORTS_AS_OF, built_in
from .pricing import find_model

STANDARD = "Standard"  # die erste Option jedes Felds: Es wird nichts gesendet, es gilt die Voreinstellung des Modells

# Alle Stufen je Anbieter (mit „Standard“ vorn): Sie gelten für ein Modell, das die Tabelle nicht kennt.
_ALL = {PROVIDER_GEMINI: THINK_LEVELS, PROVIDER_OPENAI: OPENAI_EFFORTS, PROVIDER_CLAUDE: CLAUDE_EFFORTS}


def all_levels(provider):
    """Alle Stufen des Anbieters ohne „Standard“ (config.THINK_LEVELS, OPENAI_EFFORTS, CLAUDE_EFFORTS): Sie gelten für
    ein Modell, das die Tabelle nicht kennt. Ein unbekannter Anbieter gilt wie Gemini, so wählt auch die Oberfläche."""
    return [level for level in _ALL.get(provider, THINK_LEVELS) if level != STANDARD]


def effort_levels(provider, model):
    """Die Stufen für das Modell als (Liste ohne „Standard“, bekannt). Bekannt ist ein Modell der eingebauten Tabelle
    (models.MODELS): Dann ist es die Liste dieses Modells (sein Feld efforts). Sonst sind es alle Stufen des Anbieters,
    auch bei einem Modell, das nur in conf/prices.toml steht: Die Datei nennt keine Denktiefen. Der Modellname wird wie
    bei den Preisen gelesen (pricing.find_model): Groß- und Kleinschreibung, ein Vorspann „models/“ und ein angehängter
    Stand wie in gpt-6-astra-2026-09-01 zählen nicht, eine andere Fassung wie gpt-6-astra-pro ist ein anderes Modell."""
    table = built_in()
    known = find_model(provider, model or "", table)
    return (list(table[provider][known].efforts), True) if known else (all_levels(provider), False)


def effort_choices(provider, model, current=None):
    """Die Optionen des Felds „Denktiefe“: „Standard“, dann die Stufen des Modells (effort_levels). Der aktuelle Wert
    des Felds gehört immer dazu, auch ein eigener oder einer, den das Modell nicht kennt: So bleibt er sichtbar und
    wählbar, wie beim Feld „Modell“ (views.model_field)."""
    options = [STANDARD, *effort_levels(provider, model)[0]]
    return options + ([current] if current and current not in options else [])


def effort_note(provider, model, effort):
    """Hinweistext, wenn ein Modell der Tabelle die gewählte Stufe nicht kennt, sonst None. Die Stufe bleibt wählbar,
    denn die Tabelle kann veraltet sein. Kein Hinweis gibt es für „Standard“, für ein Modell ohne Eintrag (es lässt
    sich nichts sagen) und für eine Stufe aus der Liste des Modells."""
    levels, known = effort_levels(provider, model)
    if not known or effort == STANDARD or effort in levels:
        return None
    name = find_model(provider, model, built_in())
    return (f"{name} kennt laut Doku die Denktiefe „{effort}“ nicht (bekannt: {', '.join(levels)}). Die API lehnt sie "
            f"voraussichtlich ab, der Fehler steht dann bei jedem Prompt im Ergebnis. Gilt sie inzwischen doch (die "
            f"Tabelle stammt vom {EFFORTS_AS_OF:%d.%m.%Y}), lässt sich der Lauf trotzdem starten.")

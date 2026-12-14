"""Die Entscheidung nach einem Abruf beim Anbieter (Issue #63), ohne Streamlit. views._poll_entry() ruft sie nach jedem
Abruf, hält den Zähler im Session State (errn:<name>) und zeichnet nur noch die Folgen. Reine Entscheidungen sind so
ohne Oberfläche testbar (tests/test_polling.py)."""
from typing import NamedTuple

from .config import MAX_POLL_ERRORS

CONTINUE, REPORT, GIVE_UP = "weiter", "melden", "aufgeben"
FATAL_CODES = (403, 404)  # der Batch existiert nicht mehr oder ist nicht zugänglich: Wiederholen hilft nicht


class PollOutcome(NamedTuple):
    """action: CONTINUE (der Abruf ging gut), REPORT (vorübergehender Fehler: anzeigen, die automatische Prüfung
    läuft weiter) oder GIVE_UP (die automatische Prüfung stoppt). errors: der neue Zähler der Fehler in Folge."""
    action: str
    errors: int


def is_fatal(error):
    """Ist der Fehler endgültig (HTTP 403 oder 404)? Den Code meldet Gemini als code, OpenAI und Claude als
    status_code."""
    return getattr(error, "code", None) in FATAL_CODES or getattr(error, "status_code", None) in FATAL_CODES


def poll_outcome(errors, error=None):
    """Was folgt auf einen Abruf? errors ist der Zähler der Fehler in Folge vor diesem Abruf, error die Ausnahme des
    Abrufs oder None, wenn er gelang. Gelungen: CONTINUE, der Zähler fällt auf 0. Ein endgültiger Fehler (is_fatal)
    gibt sofort auf (GIVE_UP, Zähler MAX_POLL_ERRORS). Jeder andere Fehler zählt einen hoch: REPORT, bis der Zähler
    MAX_POLL_ERRORS erreicht, ab dann GIVE_UP."""
    if error is None:
        return PollOutcome(CONTINUE, 0)
    if is_fatal(error):
        return PollOutcome(GIVE_UP, MAX_POLL_ERRORS)
    count = errors + 1
    return PollOutcome(GIVE_UP if count >= MAX_POLL_ERRORS else REPORT, count)

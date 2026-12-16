"""Begrenzt den Umfang der Doku: README.md und docs/ zusammen (Issue #105, Folge von Issue #101).

Die Doku war auf über 90 Seiten gewachsen, Issue #101 hat sie auf rund fünf DIN-A4-Seiten gekürzt (etwa 2.135 Wörter).
Das Limit liegt etwas darüber und wird nur gesenkt, nie angehoben (wie bei tests/test_complexity.py): Neues ersetzt
Altes oder kommt in den Code (docs/entwickeln.md, Regel 12). Gezählt wird so, wie docs_text() in tests/helpers.py die
Doku liefert: README.md und alle Dateien in docs/, getrennt an Leerraum.
"""
from helpers import docs_text

MAX_DOC_WORDS = 2400


def doc_words():
    """Die Anzahl der Wörter der ganzen Doku."""
    return len(docs_text().split())


def too_long_message(words, limit):
    """Die Fehlermeldung, wenn die Doku mehr als limit Wörter hat, sonst None."""
    if words <= limit:
        return None
    return (f"Die Doku hat {words} Wörter, erlaubt sind höchstens {limit} ({words - limit} zu viel). "
            "Kürzen statt das Limit anheben: Neues ersetzt Altes oder kommt in den Code "
            "(Regel 12 in docs/entwickeln.md).")


def test_docs_stay_within_word_limit():
    words = doc_words()
    assert words > 0, "Keine Doku gefunden"
    message = too_long_message(words, MAX_DOC_WORDS)
    assert message is None, message


def test_message_for_exceeded_limit_names_actual_value_and_rule():
    """Ein künstlich zu niedriges Limit liefert eine lesbare Meldung mit Ist-Wert, Limit und Verweis auf Regel 12."""
    words = doc_words()
    message = too_long_message(words, 100)
    assert message is not None
    assert f"{words} Wörter" in message
    assert "höchstens 100" in message
    assert f"{words - 100} zu viel" in message
    assert "Regel 12" in message and "docs/entwickeln.md" in message


def test_limit_is_inclusive():
    """Genau so viele Wörter wie das Limit sind erlaubt, eines mehr nicht."""
    assert too_long_message(MAX_DOC_WORDS, MAX_DOC_WORDS) is None
    assert too_long_message(MAX_DOC_WORDS + 1, MAX_DOC_WORDS) is not None

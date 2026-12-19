"""Die Entscheidung nach einem Abruf (polling.py) und der Markdown-Export (export.py), Issue #63.

Beide sind reine Funktionen ohne Streamlit. Die Erwartungen sind von Hand aus diesen Regeln abgeleitet:
- Ein gelungener Abruf setzt den Zähler der Fehler in Folge auf 0 (weiter).
- HTTP 403 und 404 sind endgültig: sofort aufgeben, egal wie der Zähler stand. Gemini meldet den Code als `code`,
  OpenAI und Claude als `status_code`.
- Jeder andere Fehler (auch eine Zeitüberschreitung) zählt einen hoch und wird gemeldet. Beim MAX_POLL_ERRORS-ten Fehler
  in Folge (3) gibt die automatische Prüfung auf.
- Der Export hat je Zeile eine Überschrift mit dem Schlüssel, den Prompt und die Antwort, ohne Antwort den Fehler.
"""
import pytest


class HttpError(Exception):
    """Ein Fehler eines SDK mit HTTP-Code, je nach SDK unter `code` oder `status_code`."""

    def __init__(self, text, **attrs):
        super().__init__(text)
        for name, value in attrs.items():
            setattr(self, name, value)


# ---------- poll_outcome() ----------
def test_a_successful_poll_continues_and_resets_the_counter(app):
    assert app.poll_outcome(2, None) == ("weiter", 0)
    assert app.poll_outcome(0) == ("weiter", 0)


@pytest.mark.parametrize("error", [
    pytest.param(HttpError("verboten", code=403), id="gemini-403"),
    pytest.param(HttpError("nicht gefunden", code=404), id="gemini-404"),
    pytest.param(HttpError("verboten", status_code=403), id="sdk-403"),
    pytest.param(HttpError("nicht gefunden", status_code=404), id="sdk-404"),
])
@pytest.mark.parametrize("before", [0, 1, 2])
def test_a_missing_or_forbidden_batch_gives_up_at_once(app, error, before):
    assert app.is_fatal(error) is True
    assert app.poll_outcome(before, error) == ("aufgeben", 3)


@pytest.mark.parametrize("error", [
    pytest.param(HttpError("überlastet", status_code=503), id="503"),
    pytest.param(HttpError("zu viele Anfragen", code=429), id="429"),
    pytest.param(HttpError("Serverfehler", code=500), id="500"),
    pytest.param(HttpError("ohne Code"), id="ohne-code"),
    pytest.param(TimeoutError("Zeitüberschreitung"), id="zeitueberschreitung"),
    pytest.param(HttpError("Code ist keine Zahl", code="404"), id="code-als-text"),
])
def test_a_transient_error_is_reported_and_counted(app, error):
    assert app.is_fatal(error) is False
    assert app.poll_outcome(0, error) == ("melden", 1)
    assert app.poll_outcome(1, error) == ("melden", 2)


def test_the_counter_at_the_limit_gives_up(app):
    """Grenze: Der 2. Fehler in Folge wird noch gemeldet, der 3. (= MAX_POLL_ERRORS) gibt auf, auch ein weiterer
    danach."""
    error = HttpError("überlastet", status_code=503)
    assert app.MAX_POLL_ERRORS == 3
    assert app.poll_outcome(app.MAX_POLL_ERRORS - 2, error) == ("melden", 2)
    assert app.poll_outcome(app.MAX_POLL_ERRORS - 1, error) == ("aufgeben", 3)
    assert app.poll_outcome(app.MAX_POLL_ERRORS, error) == ("aufgeben", 4)


def test_a_success_between_two_errors_starts_the_count_again(app):
    error = HttpError("überlastet", status_code=503)
    count = app.poll_outcome(0, error).errors
    count = app.poll_outcome(count, error).errors
    count = app.poll_outcome(count, None).errors
    assert app.poll_outcome(count, error) == ("melden", 1)


# ---------- results_markdown() ----------
def row(key, prompt, text, error=None):
    return {"key": key, "prompt": prompt, "text": text, "error": error}


def test_results_markdown_lists_key_prompt_and_answer_per_row(app):
    rows = [row("prompt-1", "Was ist 2+2?", "4"), row("prompt-2", "Und 3+3?", "6")]
    assert app.results_markdown(rows) == (
        "## prompt-1\n\n**Prompt:** Was ist 2+2?\n\n4\n\n"
        "## prompt-2\n\n**Prompt:** Und 3+3?\n\n6"
    )


def test_results_markdown_shows_the_error_where_there_is_no_answer(app):
    rows = [row("prompt-1", "Frage", "", "SAFETY"), row("prompt-2", "Frage 2", None, "Zeitüberschreitung")]
    text = app.results_markdown(rows)
    assert "## prompt-1\n\n**Prompt:** Frage\n\nSAFETY" in text
    assert text.endswith("## prompt-2\n\n**Prompt:** Frage 2\n\nZeitüberschreitung")


def test_results_markdown_leaves_a_row_with_only_files_empty_instead_of_printing_none(app):
    text = app.results_markdown([row("k", "p", "", None)])
    assert text == "## k\n\n**Prompt:** p\n\n" and "None" not in text


def test_results_markdown_prefers_the_answer_over_the_error(app):
    assert app.results_markdown([row("k", "p", "Antwort", "Fehler")]) == "## k\n\n**Prompt:** p\n\nAntwort"


def test_results_markdown_without_rows_is_empty(app):
    assert app.results_markdown([]) == ""

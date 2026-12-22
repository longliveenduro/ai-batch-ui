"""Protokoll und Fehlertexte (Issue #52, logs.py).

Bis dahin schrieb die App kein Protokoll: Was schiefging, stand kurz in der Oberfläche und war mit dem nächsten Rerun
weg, und hing ein Start, gab es keinen Anhaltspunkt, wo. Jetzt schreibt sie in data/logs/ai-batch-ui.log und in das
Terminal, in dem streamlit run läuft: die Schritte, Größen, Zeiten, Statuswechsel und jeden Fehler samt Traceback, aber
nie Prompts, Dateiinhalte oder Schlüssel.
"""
import logging
import re
from types import SimpleNamespace

import pytest

from fakes import (
    ApiError,
    ConnectTimeout,
    FakeClaude,
    FakeDrive,
    FakeGemini,
    FakeOpenAI,
    InteractionsError,
    ReadTimeout,
    install,
    install_drive,
)
from helpers import (
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    TAB_JOBS,
    background_entry,
    batch_entry,
    click,
    new_app,
    set_prompts,
    write_history,
)

PDF = "application/pdf"


def log_file(home):
    return home / "data" / "logs" / "ai-batch-ui.log"


def log_text(home):
    return log_file(home).read_text("utf-8")


@pytest.fixture
def use_fake(monkeypatch):
    """use_fake(...) installiert einen FakeGemini (Argumente wie dort) und liefert ihn zurück."""
    def make(*args, **kwargs):
        return install(monkeypatch, FakeGemini(*args, **kwargs))
    return make


def app_handlers():
    return [h for h in logging.getLogger("aibui").handlers if hasattr(h, "aibui_target")]


# ---------- Einrichten ----------
def test_setup_logging_creates_the_file_and_names_the_versions(app, home):
    app.setup_logging()
    text = log_text(home)
    assert str(log_file(home)) in text and "Python " in text and "google-genai " in text and "streamlit " in text


def test_every_module_writes_into_the_file_with_time_level_and_name(app, home):
    app.setup_logging()
    logging.getLogger("aibui.gemini").warning("Probe %d", 7)
    line = [x for x in log_text(home).splitlines() if "Probe 7" in x][0]
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d WARNING aibui\.gemini: Probe 7", line)


def test_the_log_goes_to_the_terminal_too(app, home, capsys):
    app.setup_logging()
    logging.getLogger("aibui.views").info("Zeile für das Terminal")
    assert "INFO    aibui.views: Zeile für das Terminal" in capsys.readouterr().err


def test_setup_logging_is_idempotent(app, home):
    logger = app.setup_logging()
    handlers = app_handlers()
    for _ in range(3):  # das Hauptskript ruft es bei jedem Rerun auf
        assert app.setup_logging() is logger
    assert logger.name == "aibui" and len(handlers) == 2  # Datei und Terminal, nicht acht
    assert app_handlers() == handlers  # dieselben Handler: nichts wird neu geöffnet
    logging.getLogger("aibui.test").info("nur einmal")
    text = log_text(home)
    assert text.count("nur einmal") == 1 and text.count("Protokoll in ") == 1  # die Kopfzeile steht nur beim ersten Mal


def test_a_changed_log_file_replaces_the_handlers(app, home, tmp_path, monkeypatch):
    app.setup_logging()
    other = tmp_path / "anderswo" / "x.log"
    monkeypatch.setattr(app.modules["logs"], "LOG_FILE", other)
    app.setup_logging()
    logging.getLogger("aibui.test").info("nach dem Wechsel")
    assert "nach dem Wechsel" in other.read_text("utf-8") and "nach dem Wechsel" not in log_text(home)
    assert len(app_handlers()) == 2


def test_an_unwritable_log_folder_does_not_stop_the_app(app, home, capsys):
    (home / "data").mkdir(exist_ok=True)
    (home / "data" / "logs").write_text("das ist eine Datei, kein Ordner", "utf-8")
    app.setup_logging()  # darf nicht scheitern
    logging.getLogger("aibui.test").info("trotzdem sichtbar")
    err = capsys.readouterr().err
    assert "lässt sich nicht anlegen" in err and "trotzdem sichtbar" in err and "diesem Terminal" in err
    assert len(app_handlers()) == 1  # nur das Terminal


def test_the_log_starts_a_new_file_at_the_size_limit_and_keeps_a_few(app, home, monkeypatch):
    logs = app.modules["logs"]
    monkeypatch.setattr(logs, "LOG_MAX_BYTES", 500)
    monkeypatch.setattr(logs, "LOG_BACKUPS", 2)
    app.setup_logging()
    for i in range(80):
        logging.getLogger("aibui.test").info("Zeile %03d mit etwas Text, damit die Datei wächst", i)
    names = sorted(p.name for p in log_file(home).parent.iterdir())
    assert names == ["ai-batch-ui.log", "ai-batch-ui.log.1", "ai-batch-ui.log.2"]  # nicht .3: Ältere werden gelöscht
    assert "Zeile 079" in log_text(home)


def test_the_level_decides_what_is_written(app, home, monkeypatch):
    monkeypatch.setattr(app.modules["logs"], "LOG_LEVEL", "WARNING")
    app.setup_logging()
    logging.getLogger("aibui.test").info("leise")
    logging.getLogger("aibui.test").warning("laut")
    text = log_text(home)
    assert "laut" in text and "leise" not in text


# ---------- Geheimnisse ----------
GOOGLE_KEY = "AIza" + "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q"  # 39 Zeichen wie ein echter Schlüssel von Google
OPENAI_KEY = "sk-proj-" + "a1B2c3D4e5F6" * 4
ANTHROPIC_KEY = "sk-ant-api03-" + "x9Y8z7W6" * 5
GOOGLE_TOKEN = "ya29." + "a0AfH6SMBx" * 3
BEARER = "Bearer " + "abcdEFGH1234ijkl" * 2


@pytest.mark.parametrize("secret", [GOOGLE_KEY, OPENAI_KEY, ANTHROPIC_KEY, GOOGLE_TOKEN, BEARER])
def test_mask_secrets_hides_what_looks_like_a_key(app, secret):
    assert app.mask_secrets(f"Fehler bei {secret} beim Aufruf") == "Fehler bei *** beim Aufruf"
    assert app.mask_secrets(f"?key={secret}&alt=json") == "?key=***&alt=json"


@pytest.mark.parametrize("text", ["task-management-service-abcdefghijklmnop", "Der sky-blaue Himmel ist sehr schön",
                                  "AIza zu kurz", "sk-kurz", "bearer", "Modell gemini-4-carbon, 32768 Token",
                                  "files/abc123def456", "batches/abc123def456abc123def456"])
def test_mask_secrets_leaves_everything_else_alone(app, text):
    assert app.mask_secrets(text) == text


def test_no_key_reaches_the_file_not_even_in_a_traceback(app, home):
    app.setup_logging()
    logger = logging.getLogger("aibui.test")
    logger.info("Schlüssel %s und %s", GOOGLE_KEY, OPENAI_KEY)
    try:
        raise RuntimeError(f"401 bei {ANTHROPIC_KEY} mit {GOOGLE_TOKEN} und der Kopfzeile {BEARER}")
    except RuntimeError:
        logger.exception("Aufruf gescheitert")
    text = log_text(home)
    for secret in (GOOGLE_KEY, OPENAI_KEY, ANTHROPIC_KEY, GOOGLE_TOKEN, BEARER, "abcdEFGH1234ijkl"):
        assert secret not in text
    assert text.count("***") == 5  # zwei in der Meldung, drei im Text des Fehlers
    assert ("Traceback (most recent call last)" in text
            and "RuntimeError: 401 bei *** mit *** und der Kopfzeile ***" in text)


# ---------- Fehlertexte ----------
def chained(outer, inner):
    """outer, ausgelöst „from inner“, wie es ein SDK tut, das einen Fehler der HTTP-Bibliothek umpackt."""
    try:
        try:
            raise inner
        except Exception as e:
            raise outer from e
    except Exception as e:
        return e


class APITimeoutError(Exception):
    """Ähnelt openai.APITimeoutError und anthropic.APITimeoutError."""


class TimeBomb(Exception):
    """Ein Name, in dem „time“ steckt, aber keine Zeitüberschreitung."""


@pytest.mark.parametrize("error", [ReadTimeout(), ConnectTimeout(), APITimeoutError("Request timed out."),
                                   TimeoutError("timed out"), chained(RuntimeError("Verbindungsfehler"), ReadTimeout()),
                                   chained(ValueError("anders"), chained(KeyError("x"), ConnectTimeout()))])
def test_timeouts_of_every_library_are_recognised_by_the_name_of_their_class(app, error):
    assert app.is_timeout(error)


@pytest.mark.parametrize("error", [ValueError("timeout"), KeyError("timeout"), ApiError(504, "Gateway Timeout"),
                                   TimeBomb("time"), RuntimeError("Gemini hat die Datei nicht verarbeitet")])
def test_other_errors_are_not_timeouts_whatever_their_text_says(app, error):
    assert not app.is_timeout(error)


def test_an_error_raised_while_handling_a_timeout_counts_as_one_unless_the_cause_is_hidden(app):
    try:
        try:
            raise ReadTimeout()
        except ReadTimeout:
            # Ohne „from“: Der Test prüft gerade, dass is_timeout() auch die implizite Ursache findet.
            raise ValueError("beim Aufräumen")  # noqa: B904
    except ValueError as implicit:
        assert app.is_timeout(implicit)  # Ursache: der Fehler, bei dessen Behandlung dieser entstand
    try:
        try:
            raise ReadTimeout()
        except ReadTimeout:
            raise ValueError("beim Aufräumen") from None
    except ValueError as hidden:
        assert not app.is_timeout(hidden)  # „from None“ blendet die Ursache aus


def test_a_cycle_in_the_causes_does_not_loop_forever(app):
    first, second = ValueError("a"), ValueError("b")
    first.__cause__, second.__cause__ = second, first
    assert not app.is_timeout(first)


def test_only_a_timeout_while_connecting_is_a_connect_timeout(app):
    assert (app.is_connect_timeout(ConnectTimeout())
            and app.is_connect_timeout(chained(APITimeoutError(), ConnectTimeout())))
    assert not app.is_connect_timeout(ReadTimeout()) and not app.is_connect_timeout(ValueError("x"))


def test_a_timeout_gets_a_sentence_instead_of_two_words(app):
    text = app.error_text(ReadTimeout())
    assert text.startswith("Zeitüberschreitung (ReadTimeout): Der Anbieter hat nicht rechtzeitig geantwortet.")
    assert "timed out" not in text and "IPv6" not in text


def test_a_timeout_while_connecting_points_to_ipv6(app):
    text = app.error_text(ConnectTimeout())
    assert (text.startswith("Zeitüberschreitung (ConnectTimeout)") and "IPv6 und IPv4" in text
            and "README, „Fehlersuche“" in text)
    assert "IPv6" in app.error_text(chained(APITimeoutError("Request timed out."), ConnectTimeout()))


def test_every_other_error_keeps_its_own_text(app):
    assert app.error_text(ApiError(400, "Ungültige Anfrage")) == "400 Ungültige Anfrage"
    assert app.error_text(ValueError("  mit Rand \n")) == "mit Rand"
    assert app.error_text(AssertionError()) == "AssertionError"  # ein Fehler ohne Text: wenigstens sein Name
    assert app.error_text(KeyError("name")) == "'name'"


def test_log_hint_names_the_file_relative_to_the_project(app):
    assert app.log_hint() == "Einzelheiten stehen im Protokoll (data/logs/ai-batch-ui.log)."


@pytest.mark.parametrize("size, text", [(0, "0 B"), (1023, "1023 B"), (1024, "1 KB"), (421_888, "412 KB"),
                                        (1_048_576, "1.0 MB"), (1_572_864, "1.5 MB")])
def test_size_text(app, size, text):
    assert app.size_text(size) == text


def test_versions_text_names_python_and_every_package(app, monkeypatch):
    monkeypatch.setattr(app.modules["logs"], "PACKAGES", ["streamlit", "gibt-es-nicht-xyz"])
    text = app.versions_text()
    assert re.match(r"Python \d+\.\d+\.\d+, streamlit \d", text) and text.endswith("gibt-es-nicht-xyz fehlt")


# ---------- Die Abläufe schreiben ins Protokoll ----------
@pytest.mark.ui
def test_a_started_batch_is_logged_step_by_step_but_without_prompts_and_file_contents(use_fake, home):
    use_fake()
    at = new_app()
    at.run()
    at.file_uploader[0].set_value([("Buch.pdf", b"GEHEIMER-INHALT-DER-PDF", PDF)])
    set_prompts(at, "GEHEIMER-PROMPT-TEXT")
    click(at, "Batch starten")
    text = log_text(home)
    for expected in ("Start: Gemini, Batch, Modell gemini-4-carbon, 1 Prompt(s), 1 Datei(en) und 0 aus Drive",
                     "Gemini: lade „Buch.pdf“ hoch (application/pdf, 23 B)", "Gemini: „Buch.pdf“ ist oben nach ",
                     "Gemini: „Buch.pdf“ ist fertig (", "Gemini: lade 1 Anfrage(n) als requests_",
                     "Gemini: Batch angelegt: batches/", "Gestartet: batches/"):
        assert expected in text, expected
    assert "GEHEIMER-PROMPT-TEXT" not in text and "GEHEIMER-INHALT-DER-PDF" not in text


@pytest.mark.ui
def test_a_file_that_is_already_known_is_logged_as_reused(use_fake, home):
    use_fake()
    for _ in range(2):  # derselbe Inhalt: beim zweiten Start liegt die Datei schon bei Google
        at = new_app()
        at.run()
        at.file_uploader[0].set_value([("Buch.pdf", b"PDF", PDF)])
        set_prompts(at, "Frage")
        click(at, "Batch starten")
    assert "Gemini: „Buch.pdf“ liegt schon bei Google (files/pdf1), wird wiederverwendet" in log_text(home)


@pytest.mark.ui
def test_a_failing_start_is_logged_with_its_traceback_and_shown_with_its_step(use_fake, home):
    use_fake(create_error=ApiError(400, "Ungültige Anfrage"))
    at = new_app()
    at.run()
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    message = [e.value for e in at.error if "Start fehlgeschlagen" in e.value][0]
    assert "Start fehlgeschlagen bei „Starte“: 400 Ungültige Anfrage" in message
    assert "Einzelheiten stehen im Protokoll (data/logs/ai-batch-ui.log)." in message
    text = log_text(home)
    assert "ERROR   aibui.app: Start fehlgeschlagen bei „Starte“" in text
    assert "Traceback (most recent call last)" in text and "ApiError: 400 Ungültige Anfrage" in text
    # das Statusfeld sagt nicht mehr „bitte den Tab nicht wechseln“, obwohl nichts mehr läuft
    assert at.status[0].state == "error" and at.status[0].label == "Fehlgeschlagen: Starte"


@pytest.mark.ui
def test_a_status_change_is_logged_once_not_with_every_poll(use_fake, home):
    write_history(home, [batch_entry(provider=PROVIDER_GEMINI)])
    fake = use_fake(batch_state="JOB_STATE_RUNNING")
    at = new_app(TAB_JOBS)
    at.run()
    at.run()
    at.run()  # drei Abfragen desselben Standes, aber nur die erste ist ein Wechsel
    lines = [x for x in log_text(home).splitlines() if "batches/abc123def456 (Gemini, batch): Status " in x]
    assert len(lines) == 1 and lines[0].endswith("Status JOB_STATE_RUNNING, vorher unbekannt")
    fake.batch_state = "JOB_STATE_SUCCEEDED"
    at.run()
    lines = [x for x in log_text(home).splitlines() if "batches/abc123def456 (Gemini, batch): Status " in x]
    assert len(lines) == 2 and lines[1].endswith("Status JOB_STATE_SUCCEEDED, vorher JOB_STATE_RUNNING")


@pytest.mark.ui
def test_a_failing_poll_is_logged_with_its_traceback(use_fake, home):
    write_history(home, [batch_entry(provider=PROVIDER_GEMINI)])
    use_fake(get_error=ApiError(503, "überlastet"))
    at = new_app(TAB_JOBS)
    at.run()
    text = log_text(home)
    assert ("WARNING aibui.views: Abruf von batches/abc123def456 fehlgeschlagen (1. Fehler in Folge): "
            "503 überlastet") in text
    assert "ApiError: 503 überlastet" in text  # mit Traceback (exc_info)
    at.run()
    at.run()
    assert "(3. Fehler in Folge): 503 überlastet" in log_text(home)


@pytest.mark.ui
def test_a_cancel_is_logged(use_fake, home):
    write_history(home, [background_entry()])
    use_fake(interaction_results=[{"status": "in_progress"}] * 2)
    at = new_app(TAB_JOBS)
    at.run()
    click(at, "Läufe abbrechen")
    assert "Abbruch angefordert: bg-20261112-230000-cccc (Gemini, background)" in log_text(home)


@pytest.mark.ui
def test_a_failing_cancel_is_logged_with_its_traceback_and_shown(use_fake, home):
    write_history(home, [background_entry()])
    use_fake(interaction_results=[{"status": "in_progress"}] * 2,
             interaction_cancel_error=InteractionsError(400, "schon beendet"))
    at = new_app(TAB_JOBS)
    at.run()
    click(at, "Läufe abbrechen")
    assert any("Abbruch fehlgeschlagen: 400 schon beendet" in e.value for e in at.error)
    text = log_text(home)
    assert "ERROR   aibui.views: Abbruch von bg-20261112-230000-cccc fehlgeschlagen" in text
    assert "InteractionsError: 400 schon beendet" in text and "Traceback (most recent call last)" in text
    assert "Gemini: Abbruch von v1_fake000001 gescheitert: 400 schon beendet" in text  # jeder einzelne Lauf


@pytest.mark.ui
def test_a_failing_title_is_logged_and_shown_in_words(use_fake, home):
    write_history(home, [batch_entry(provider=PROVIDER_GEMINI)])
    use_fake(name_error=ReadTimeout(), batch_state="JOB_STATE_RUNNING")
    at = new_app(TAB_JOBS)
    at.run()
    click(at, "Name aus dem Prompt erzeugen")
    assert any("Der Name ließ sich nicht aus dem Prompt erzeugen: Zeitüberschreitung (ReadTimeout)" in w.value
               for w in at.warning)
    assert ("WARNING aibui.forms: Der Name von batches/abc123def456 ließ sich nicht aus dem Prompt erzeugen: "
            "Zeitüberschreitung (ReadTimeout)") in log_text(home)


def test_a_failing_name_is_logged_as_a_warning_and_shown_in_words(app, caplog):
    fake = FakeGemini(name_error=ReadTimeout())
    with caplog.at_level(logging.WARNING, logger="aibui"):
        name, generated, error = app.choose_label("", "gemini", ["Frage"], lambda: fake, "m", "low")
    assert not generated and "Zeitüberschreitung (ReadTimeout)" in error and "timed out" not in error
    assert any(r.name == "aibui.naming" and "Der Name ließ sich nicht aus dem Prompt erzeugen" in r.getMessage()
               and "Zeitüberschreitung" in r.getMessage() for r in caplog.records)


# ---------- Die anderen Anbieter, der Hintergrund-Modus und Drive schreiben ebenfalls ----------
def messages(caplog, logger):
    return [r.getMessage() for r in caplog.records if r.name == logger]


def test_openai_uploads_and_batches_are_logged(app, home, caplog):
    fake = FakeOpenAI()
    with caplog.at_level(logging.INFO, logger="aibui"):
        app.upload_file_openai(fake, "buch.pdf", b"PDF-INHALT")
        app.upload_file_openai(fake, "kopie.pdf", b"PDF-INHALT")  # gleicher Inhalt: liegt schon dort
        app.start_openai_batch(fake, "gpt-6-astra", [SimpleNamespace(id="file-A", purpose="user_data")], ["P1", "P2"],
                               "", "high", 100, "lauf")
    lines = messages(caplog, "aibui.openai_batch")
    assert lines[0] == "OpenAI: lade „buch.pdf“ hoch (application/pdf, 10 B)"
    assert lines[1].startswith("OpenAI: „buch.pdf“ ist oben (")
    assert (lines[2].startswith("OpenAI: „kopie.pdf“ liegt schon bei OpenAI (")
            and lines[2].endswith("), wird wiederverwendet"))
    assert re.fullmatch(r"OpenAI: lade 2 Anfrage\(n\) als requests_openai_\d+\.jsonl hoch \(\d+ B\)", lines[3])
    assert lines[4].startswith("OpenAI: Batch angelegt: batch_fake000001 (Modell gpt-6-astra, Anfragen in ")


def test_claude_uploads_and_batches_are_logged(app, home, caplog):
    fake = FakeClaude()
    files = [SimpleNamespace(id="file_A", mime_type="application/pdf")]
    with caplog.at_level(logging.INFO, logger="aibui"):
        app.upload_file_claude(fake, "buch.pdf", b"PDF-INHALT")
        app.upload_file_claude(fake, "kopie.pdf", b"PDF-INHALT")
        app.start_claude_batch(fake, "claude-opus-5-5", files, ["Eins", "Zwei"], "", "high", 4096)
    lines = messages(caplog, "aibui.claude_batch")
    assert lines[0] == "Claude: lade „buch.pdf“ hoch (application/pdf, 10 B)"
    assert lines[1] == "Claude: „buch.pdf“ ist oben (file_fake000001)"
    assert lines[2] == "Claude: „kopie.pdf“ liegt schon bei Anthropic (file_fake000001), wird wiederverwendet"
    assert lines[3].startswith("Claude: lege einen Batch mit 2 Anfrage(n) an (Modell claude-opus-5-5, ")
    assert lines[4] == "Claude: Batch angelegt: msgbatch_fake000001"


def test_a_file_that_is_gone_at_the_provider_is_logged_before_it_is_uploaded_again(app, home, caplog):
    fake = FakeGemini(get_states=[ApiError(404, "abgelaufen")])
    app.upload_file(fake, "buch.pdf", b"%PDF")  # merkt sich die Datei
    with caplog.at_level(logging.INFO, logger="aibui"):
        app.upload_file(fake, "buch.pdf", b"%PDF")
    lines = messages(caplog, "aibui.gemini")
    assert lines[0] == ("Gemini: Die gemerkte Datei files/pdf1 zu „buch.pdf“ ist nicht abrufbar (404 abgelaufen), "
                        "sie wird neu hochgeladen")
    assert lines[1].startswith("Gemini: lade „buch.pdf“ hoch")


def test_background_runs_are_logged_and_a_failing_start_names_the_prompt(app, home, caplog):
    fake = FakeGemini(interaction_create_errors={1: InteractionsError(400, "ungültig")})
    files = [SimpleNamespace(uri="https://example.test/v1beta/files/pdf1")]
    with caplog.at_level(logging.INFO, logger="aibui"):
        with pytest.raises(RuntimeError):
            app.start_background(fake, "gemini-4-carbon", files, ["P1", "P2", "P3"], "", "high", 1000)
    lines = messages(caplog, "aibui.background")
    assert lines[0] == "Gemini: Hintergrund-Lauf 1 von 3 gestartet: v1_fake000001"
    assert lines[1] == ("Gemini: Prompt 2 von 3 ließ sich nicht starten, die 1 gestarteten Läufe werden abgebrochen: "
                        "400 ungültig")
    assert [r.levelname for r in caplog.records if r.name == "aibui.background"] == ["INFO", "ERROR"]


def test_a_started_background_entry_is_logged_with_its_runs(app, rt, home, caplog):
    """Seit Issue #61 baut und speichert run_start() den Eintrag, das Protokoll dazu steht darum bei aibui.starts."""
    request = app.StartRequest(provider=PROVIDER_GEMINI, background=True, model="gemini-4-carbon", prompts=["P1", "P2"],
                               uploads=[("A.pdf", b"%PDF")], think="high", max_out=1000, label="lang")
    with caplog.at_level(logging.INFO, logger="aibui"):
        entry = app.run_start(FakeGemini(), rt, request, lambda text: None).entry
    saved = f"Gemini: Eintrag {entry['name']} mit 2 Hintergrund-Lauf/-Läufen gespeichert"
    assert saved in messages(caplog, "aibui.starts")


def test_a_started_openai_background_entry_is_logged_with_the_name_of_its_provider(app, rt, home, caplog):
    """Issue #123: Die Zeile nennt den Anbieter des Eintrags statt Gemini fest zu verdrahten."""
    request = app.StartRequest(provider=PROVIDER_OPENAI, background=True, model="gpt-6-astra", prompts=["P1", "P2"],
                               uploads=[("A.pdf", b"%PDF")], think="high", max_out=1000, label="lang")
    with caplog.at_level(logging.INFO, logger="aibui"):
        entry = app.run_start(FakeOpenAI(), rt, request, lambda text: None).entry
    saved = f"OpenAI: Eintrag {entry['name']} mit 2 Hintergrund-Lauf/-Läufen gespeichert"
    assert saved in messages(caplog, "aibui.starts")
    assert messages(caplog, "aibui.background")[:2] == ["OpenAI: Hintergrund-Lauf 1 von 2 gestartet: resp_fake000001",
                                                        "OpenAI: Hintergrund-Lauf 2 von 2 gestartet: resp_fake000002"]


def test_rate_limited_starts_log_each_wait(app, home, fake_time, caplog):
    fake = FakeGemini(interaction_create_errors={0: InteractionsError(429), 1: InteractionsError(429)})
    files = [SimpleNamespace(uri="https://example.test/v1beta/files/pdf1")]
    with caplog.at_level(logging.WARNING, logger="aibui"):
        app.start_background(fake, "gemini-4-carbon", files, ["P1"], "", "high", 1000)
    assert messages(caplog, "aibui.background") == ["Gemini: Ratenbegrenzung (429), neuer Versuch in 10 s",
                                                   "Gemini: Ratenbegrenzung (429), neuer Versuch in 20 s"]


def test_a_vanished_interaction_is_logged_as_a_warning(app, home, caplog):
    fake = FakeGemini(interaction_results=[InteractionsError(404, "nicht gefunden"), {}])
    with caplog.at_level(logging.WARNING, logger="aibui"):
        app.fetch_background(fake, background_entry())
    assert messages(caplog, "aibui.background") == [
        "Gemini: Die Interaktion v1_fake000001 gibt es bei Google nicht mehr (404)"]


def test_a_drive_download_is_logged_without_its_content(app, home, monkeypatch, caplog):
    install_drive(monkeypatch, home, FakeDrive({"id-pdf": ("Buch.pdf", "application/pdf", b"PDF-BYTES")}))
    with caplog.at_level(logging.INFO, logger="aibui"):
        app.drive_fetch("id-pdf")
    assert messages(caplog, "aibui.drive") == ["Drive: lade „Buch.pdf“ (application/pdf)",
                                               "Drive: „Buch.pdf“ geladen (9 Byte)"]

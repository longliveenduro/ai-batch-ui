"""Zeitlimit und Wartefrist (Issue #52): Der Start hing endlos bei „Lade Datei 1 von 1 zu Gemini hoch …“.

Belegt sind zwei Ursachen, die jede für sich genügt. Erstens hat das Gemini-SDK von sich aus kein Zeitlimit (der
httpx-Client wird mit timeout=None gebaut): Antwortet ein Server nicht, wartet jeder Aufruf ewig. OpenAI und Anthropic
haben eines in ihren SDKs, nur Gemini nicht. Zweitens wartete upload_file() ohne Frist darauf, dass Google eine Datei
verarbeitet hat. Solange der Start in so einem Aufruf hängt, kann Streamlit weder den Stop-Knopf noch einen Rerun
bedienen: Die Sitzung steht.

Die Tests mit dem echten SDK sprechen mit einem Server auf 127.0.0.1, der Verbindungen annimmt und nie antwortet.
"""
import io
import logging
import socket
import threading
import time

import pytest
from google import genai
from google.genai import types
from google.genai.client import (
    Client as RealClient,  # die echte Klasse: conftest ersetzt genai.Client durch einen Wächter
)

from fakes import ConnectTimeout, FakeGemini, install
from helpers import PROVIDER_GEMINI, click, new_app, read_history, set_prompts

PDF = "application/pdf"


@pytest.fixture
def use_fake(monkeypatch):
    """use_fake(...) installiert einen FakeGemini (Argumente wie dort) und liefert ihn zurück."""
    def make(*args, **kwargs):
        return install(monkeypatch, FakeGemini(*args, **kwargs))
    return make


# ---------- Der Client ----------
def test_the_gemini_client_gets_a_timeout_for_every_request(app, monkeypatch):
    fake = install(monkeypatch, FakeGemini())
    assert app.make_client(PROVIDER_GEMINI, "g-1") is fake
    kwargs = fake.client_kwargs[0]
    assert kwargs["api_key"] == "g-1" and kwargs["http_options"].timeout == app.GEMINI_TIMEOUT_MS
    assert 0 < app.GEMINI_TIMEOUT_MS <= 600_000  # Millisekunden: nicht None, nicht 0 und nicht „unendlich“


def test_the_other_sdks_bring_a_timeout_of_their_own():
    """Darum bekommt nur der Gemini-Client eines: Beide haben ein Limit fürs Verbinden und eines fürs Antworten."""
    import anthropic
    import openai
    for sdk in (openai, anthropic):
        assert sdk.DEFAULT_TIMEOUT.connect and sdk.DEFAULT_TIMEOUT.read, sdk.__name__


# ---------- Die Wartefrist beim Verarbeiten einer Datei ----------
def test_upload_file_gives_up_when_google_keeps_processing_the_file(app, fake_time, home):
    fake = FakeGemini(upload_state="PROCESSING", get_states=["PROCESSING"] * 400)
    with pytest.raises(RuntimeError) as error:
        app.upload_file(fake, "buch.pdf", b"%PDF")
    message = str(error.value)
    assert "„buch.pdf“" in message and "nach 600 Sekunden" in message and "PROCESSING" in message
    assert "FILE_PROCESSING_SECONDS (src/aibui/config.py)" in message  # sagt, wo man die Wartezeit ändert
    assert sum(fake_time.sleeps) == app.FILE_PROCESSING_SECONDS and set(fake_time.sleeps) == {app.FILE_POLL_SECONDS}
    assert not (home / "data" / "pdf_files.json").exists()  # nichts gemerkt: Die Datei ist nicht benutzbar


def test_upload_file_still_takes_a_file_that_finishes_just_in_time(app, fake_time):
    states = ["PROCESSING"] * 298 + ["ACTIVE"]  # nach 299 Abfragen, also 598 s: knapp vor der Frist
    f = app.upload_file(FakeGemini(upload_state="PROCESSING", get_states=states), "buch.pdf", b"%PDF")
    assert f.name == "files/pdf1" and sum(fake_time.sleeps) == 598


def test_the_deadline_counts_from_the_end_of_the_upload(app, fake_time, monkeypatch):
    """Ein langer Upload zählt nicht gegen die Frist: Sie gilt der Verarbeitung, nicht dem Hochladen."""
    fake = FakeGemini(upload_state="PROCESSING", get_states=["PROCESSING", "ACTIVE"])
    original = fake.files.upload

    def slow_upload(file, config):
        fake_time.clock += 3600  # das Hochladen dauert eine Stunde
        return original(file, config)

    monkeypatch.setattr(fake.files, "upload", slow_upload)
    assert app.upload_file(fake, "buch.pdf", b"%PDF").name == "files/pdf1"


def test_the_wait_and_the_poll_interval_come_from_the_constants(app, fake_time, monkeypatch):
    logic = app.modules["gemini"]
    monkeypatch.setattr(logic, "FILE_PROCESSING_SECONDS", 10)
    monkeypatch.setattr(logic, "FILE_POLL_SECONDS", 5)
    with pytest.raises(RuntimeError, match="nach 10 Sekunden"):
        app.upload_file(FakeGemini(upload_state="PROCESSING", get_states=["PROCESSING"] * 10), "a.pdf", b"%PDF")
    assert fake_time.sleeps == [5, 5]


def test_waiting_is_reported_in_the_log_every_30_seconds(app, fake_time, caplog):
    with caplog.at_level(logging.INFO, logger="aibui"):
        with pytest.raises(RuntimeError):
            app.upload_file(FakeGemini(upload_state="PROCESSING", get_states=["PROCESSING"] * 400), "buch.pdf", b"%PDF")
    waiting = [r.getMessage() for r in caplog.records if "wird seit" in r.getMessage()]
    assert waiting[0] == "Gemini: „buch.pdf“ wird seit 30 s verarbeitet (Status PROCESSING)"
    assert waiting[-1].endswith("seit 570 s verarbeitet (Status PROCESSING)") and len(waiting) == 19
    assert any(r.levelname == "ERROR" and "steht nach 600 s noch im Status PROCESSING" in r.getMessage()
               for r in caplog.records)


# ---------- Das echte SDK gegen einen Server, der nicht antwortet ----------
@pytest.fixture
def silent_server():
    """Ein Server, der Verbindungen annimmt und nie antwortet. So hing der Start (Issue #52)."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(16)
    accepted = []

    def accept():
        while True:
            try:
                accepted.append(server.accept()[0])
            except OSError:
                return  # der Server ist geschlossen

    threading.Thread(target=accept, daemon=True).start()
    yield f"http://127.0.0.1:{server.getsockname()[1]}"
    server.close()
    for connection in accepted:
        connection.close()  # lässt hängende Aufrufe enden, falls ein Test scheiterte


@pytest.fixture
def real_gemini(app, silent_server, monkeypatch):
    """Der Client, den die App baut (make_client): echtes SDK, der Server ist der stumme, das Zeitlimit kurz."""
    monkeypatch.setattr(genai, "Client", RealClient)
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", silent_server)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(app.modules["gemini"], "GEMINI_TIMEOUT_MS", 300)  # gemini_client() baut den Client (Issue #86)
    return app.make_client(PROVIDER_GEMINI, "test-key")


CALLS = {
    "files.get": lambda client: client.files.get(name="files/abc"),
    "files.upload": lambda client: client.files.upload(
        file=io.BytesIO(b"%PDF-1.4"), config=types.UploadFileConfig(mime_type=PDF, display_name="a.pdf")),
    "batches.create": lambda client: client.batches.create(model="gemini-4-carbon", src="files/x",
                                                           config={"display_name": "x"}),
    "batches.get": lambda client: client.batches.get(name="batches/abc"),
    "interactions.get": lambda client: client.interactions.get(id="v1_abc"),
}


@pytest.mark.parametrize("name", list(CALLS))
def test_a_silent_server_ends_in_a_timeout_instead_of_hanging(app, real_gemini, name):
    outcome = {}

    def run():
        try:
            CALLS[name](real_gemini)
        except BaseException as e:  # noqa: BLE001  (jeder Fehler gehört zum Befund)
            outcome["error"] = e

    thread = threading.Thread(target=run, daemon=True)
    started = time.monotonic()
    thread.start()
    thread.join(10)
    assert not thread.is_alive(), f"{name} hängt: Das Zeitlimit des Gemini-Clients greift nicht."
    assert "error" in outcome and app.is_timeout(outcome["error"]), repr(outcome.get("error"))
    assert time.monotonic() - started < 8
    assert app.error_text(outcome["error"]).startswith("Zeitüberschreitung (")  # ein Satz statt „timed out“


# ---------- Was die Oberfläche daraus macht ----------
@pytest.mark.ui
def test_a_timeout_during_the_upload_ends_the_start_and_says_where(use_fake, home):
    fake = use_fake(upload_error=ConnectTimeout())
    at = new_app()
    at.run()
    at.file_uploader[0].set_value([("Der Antichrist.pdf", b"%PDF", PDF)])
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    message = [e.value for e in at.error if "Start fehlgeschlagen" in e.value][0]
    assert message.startswith("Start fehlgeschlagen bei „Lade Datei 1 von 1 zu Gemini hoch“: "
                              "Zeitüberschreitung (ConnectTimeout): Der Anbieter hat nicht rechtzeitig geantwortet.")
    assert "IPv6 und IPv4" in message and "Einzelheiten stehen im Protokoll (data/logs/ai-batch-ui.log)." in message
    assert at.status[0].state == "error" and at.status[0].label == "Fehlgeschlagen: Lade Datei 1 von 1 zu Gemini hoch"
    assert fake.created_batches == [] and read_history(home) == []  # nichts gestartet, nichts gespeichert
    log = (home / "data" / "logs" / "ai-batch-ui.log").read_text("utf-8")
    assert "Gemini: lade „Der Antichrist.pdf“ hoch (application/pdf, 4 B)" in log  # die letzte Zeile vor dem Fehler
    assert "Start fehlgeschlagen bei „Lade Datei 1 von 1 zu Gemini hoch“" in log and "ConnectTimeout: timed out" in log


@pytest.mark.ui
def test_a_file_that_never_finishes_processing_ends_the_start_with_a_message(use_fake, fake_time, home):
    use_fake(upload_state="PROCESSING", get_states=["PROCESSING"] * 400)
    at = new_app()
    at.run()
    at.file_uploader[0].set_value([("Buch.pdf", b"%PDF", PDF)])
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    message = [e.value for e in at.error if "Start fehlgeschlagen" in e.value][0]
    assert message.startswith("Start fehlgeschlagen bei „Lade Datei 1 von 1 zu Gemini hoch“: Gemini hat „Buch.pdf“ "
                              "nach 600 Sekunden noch nicht fertig verarbeitet (Status PROCESSING).")
    assert at.status[0].state == "error" and sum(fake_time.sleeps) == 600
    assert read_history(home) == []

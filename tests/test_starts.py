"""Tests des Starts einer Anfrage (Issue #61): run_start() in starts.py für alle vier Wege (Gemini als Batch, Gemini im
Hintergrund, OpenAI, Claude), ohne Oberfläche. Geprüft werden die gemeldeten Schritte, was beim Anbieter ankommt, der
gespeicherte Eintrag, die Wahl des Namens und die Fehler. Die Oberfläche selbst prüfen test_ui.py, test_logs.py und
test_timeouts.py. Ersatzdienste: FakeGemini, FakeOpenAI, FakeClaude und FakeDrive."""
import ast
import re
from dataclasses import FrozenInstanceError

import pytest

from fakes import (
    ApiError,
    ClaudeError,
    FakeClaude,
    FakeDrive,
    FakeGemini,
    FakeOpenAI,
    InteractionsError,
    OpenAIError,
    install_drive,
)
from helpers import (
    APP_PATH,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    batch_entry,
    read_history,
    write_history,
)

pytestmark = pytest.mark.usefixtures("fake_time")  # Wartezeiten kosten keine Zeit

PDF_A, PDF_B = b"%PDF-1.7 Buch A", b"%PDF-1.7 Buch B"
FILES = [("A.pdf", PDF_A), ("B.pdf", PDF_B)]
PROMPTS = ["Eins", "Zwei"]
KEYED = {"prompt-1": "Eins", "prompt-2": "Zwei"}
DEFAULT_LABEL = r"{kind}-\d{{8}}-\d{{4}}"  # Standardname: Art und Zeitpunkt, z. B. gemini-20261115-0304

# Die fünf Wege: Anbieter, Ersatzdienst, Name des Eintrags (als Muster) und was der Eintrag sonst noch trägt
WAYS = {
    "gemini-batch": dict(provider=PROVIDER_GEMINI, background=False, fake=FakeGemini, kind="gemini",
                         name=r"batches/fake000001", extras={"code": False}),
    "gemini-background": dict(provider=PROVIDER_GEMINI, background=True, fake=FakeGemini, kind="background-gemini",
                              name=r"bg-\d{8}-\d{6}-[0-9a-f]{4}",
                              extras={"mode": "background", "code": False,
                                      "interactions": {"prompt-1": "v1_fake000001", "prompt-2": "v1_fake000002"}}),
    "openai": dict(provider=PROVIDER_OPENAI, background=False, fake=FakeOpenAI, kind="openai",
                   name=r"batch_fake000001", extras={}),
    "openai-background": dict(provider=PROVIDER_OPENAI, background=True, fake=FakeOpenAI, kind="background-openai",
                              name=r"bg-\d{8}-\d{6}-[0-9a-f]{4}",
                              extras={"mode": "background", "code": False,
                                      "interactions": {"prompt-1": "resp_fake000001", "prompt-2": "resp_fake000002"}}),
    "claude": dict(provider=PROVIDER_CLAUDE, background=False, fake=FakeClaude, kind="claude",
                   name=r"msgbatch_fake000001", extras={"cache": False, "code": False}),
}


def make_request(app, way, **over):
    """Eine Anfrage für den Weg: zwei Dateien, zwei Prompts, Systemanweisung, eingetippter Name. over ersetzt etwas."""
    spec = WAYS[way]
    base = dict(provider=spec["provider"], background=spec["background"], model="modell-1", prompts=list(PROMPTS),
                uploads=list(FILES), system="Sei kurz.", think="high", max_out=32768, label="lang")
    return app.StartRequest(**{**base, **over})


def go(app, rt, way, *, client=None, steps=None, **over):
    """run_start() mit dem Ersatzdienst des Wegs. Gibt (Ergebnis, gemeldete Schritte, Ersatzdienst) zurück. Wer die
    Schritte auch bei einem Fehler sehen will, übergibt die Liste steps."""
    client = client or WAYS[way]["fake"]()
    steps = [] if steps is None else steps
    return app.run_start(client, rt, make_request(app, way, **over), steps.append), steps, client


def uploads_of(client):
    """Inhalt aller Dateien, die beim Ersatzdienst angekommen sind."""
    return list(client.uploads)


# ---------- Ablauf und Eintrag, je Weg ----------
@pytest.mark.parametrize("way", WAYS)
def test_a_start_uploads_every_file_starts_the_run_and_reports_each_step(app, rt, way):
    provider = WAYS[way]["provider"]
    result, steps, fake = go(app, rt, way)
    assert steps == [f"Lade Datei 1 von 2 zu {provider} hoch …", f"Lade Datei 2 von 2 zu {provider} hoch …", "Starte …"]
    assert uploads_of(fake) == [PDF_A, PDF_B]
    entry, generated, name_error = result  # das Hauptskript packt das Ergebnis so aus
    assert (generated, name_error) == (False, None) and entry["label"] == "lang"


@pytest.mark.parametrize("way", WAYS)
def test_the_entry_is_stored_in_front_of_the_older_ones_with_all_its_fields(app, rt, home, way):
    spec = WAYS[way]
    older = batch_entry()
    write_history(home, [older])
    entry = go(app, rt, way)[0].entry
    assert re.fullmatch(spec["name"], entry["name"])
    expected = app.new_entry(name=entry["name"], provider=spec["provider"], label="lang", model="modell-1",
                             names=["A.pdf", "B.pdf"], prompts=KEYED, system="Sei kurz.", think="high", max_out=32768,
                             created=entry["created"], **spec["extras"])
    assert entry == expected and list(entry) == list(expected)  # auch die Reihenfolge der Felder in batch_jobs.json
    assert read_history(home) == [entry, older]


def sent_settings(way, fake):
    """Modell, Systemanweisung, Denktiefe und Ausgabegrenze, wie sie beim Ersatzdienst ankamen (je Anbieter anders
    verpackt)."""
    if way == "gemini-batch":
        request = fake.batch_requests[0]["request"]
        config = request["generation_config"]
        return (fake.created_batches[0][0], request["system_instruction"]["parts"][0]["text"],
                config["thinking_config"]["thinking_level"], config["max_output_tokens"])
    if way == "gemini-background":
        request = fake.interaction_requests[0]
        config = request["generation_config"]
        return (request["model"], request["system_instruction"], config["thinking_level"], config["max_output_tokens"])
    if way == "openai-background":
        request = fake.response_requests[0]
        return (request["model"], request["instructions"], request["reasoning"]["effort"],
                request["max_output_tokens"])
    if way == "openai":
        body = fake.batch_requests[0]["body"]
        return body["model"], body["instructions"], body["reasoning"]["effort"], body["max_output_tokens"]
    params = fake.batch_requests[0]["params"]
    return params["model"], params["system"], params["output_config"]["effort"], params["max_tokens"]


def sent_requests(way, fake):
    """Je Anfrage beim Ersatzdienst: (Schlüssel, Nummern der ersten beiden Dateien, Prompt). Die Nummer einer Datei ist
    ihre Stelle beim Hochladen, denn jeder Ersatzdienst zählt sie hoch. Im Hintergrund-Modus trägt die Anfrage keinen
    Schlüssel, er folgt dort aus der Reihenfolge (und steht im Eintrag, siehe oben)."""
    def number(ref):
        return int(re.search(r"\d+$", ref).group())

    if way == "gemini-batch":
        return [(r["key"], [number(p["file_data"]["file_uri"]) for p in r["request"]["contents"][0]["parts"][:2]],
                 r["request"]["contents"][0]["parts"][2]["text"]) for r in fake.batch_requests]
    if way == "gemini-background":
        return [(f"prompt-{k}", [number(p["uri"]) for p in r["input"][:2]], r["input"][2]["text"])
                for k, r in enumerate(fake.interaction_requests, 1)]
    if way == "openai-background":
        return [(f"prompt-{k}", [number(p["file_id"]) for p in r["input"][0]["content"][:2]],
                 r["input"][0]["content"][2]["text"]) for k, r in enumerate(fake.response_requests, 1)]
    if way == "openai":
        return [(r["custom_id"], [number(p["file_id"]) for p in r["body"]["input"][0]["content"][:2]],
                 r["body"]["input"][0]["content"][2]["text"]) for r in fake.batch_requests]
    return [(r["custom_id"], [number(p["source"]["file_id"]) for p in r["params"]["messages"][0]["content"][:2]],
             r["params"]["messages"][0]["content"][2]["text"]) for r in fake.batch_requests]


@pytest.mark.parametrize("way", WAYS)
def test_model_system_instruction_thinking_and_output_limit_reach_the_provider(app, rt, way):
    assert sent_settings(way, go(app, rt, way)[2]) == ("modell-1", "Sei kurz.", "high", 32768)


@pytest.mark.parametrize("way", WAYS)
def test_every_prompt_is_sent_under_its_key_with_the_files_first_in_upload_order(app, rt, way):
    assert sent_requests(way, go(app, rt, way)[2]) == [("prompt-1", [1, 2], "Eins"), ("prompt-2", [1, 2], "Zwei")]


def test_gemini_and_openai_keep_the_name_as_the_display_name_of_the_batch_claude_has_none(app, rt):
    gemini = go(app, rt, "gemini-batch")[2]
    assert gemini.created_batches[0][2] == {"display_name": "lang"}
    openai = go(app, rt, "openai")[2]
    assert openai.created_batches[0]["metadata"] == {"description": "lang"}


# ---------- Cache (nur Claude) ----------
@pytest.mark.parametrize("cache", [False, True])
def test_claude_gets_the_cache_choice_in_the_batch_and_in_the_entry(app, rt, cache):
    result, _, fake = go(app, rt, "claude", cache=cache)
    assert result.entry["cache"] is cache
    last_file = fake.batch_requests[0]["params"]["messages"][0]["content"][1]  # Datei A, Datei B, dann der Prompt
    assert ("cache_control" in last_file) is cache


@pytest.mark.parametrize("way", ["gemini-batch", "gemini-background", "openai", "openai-background"])
def test_the_cache_choice_is_stored_for_claude_only(app, rt, way):
    assert "cache" not in go(app, rt, way, cache=True)[0].entry


# ---------- Dateien: Duplikate, keine Dateien, Anbieterfunktion ----------
def test_unique_files_keeps_the_first_of_equal_contents_in_their_order(app):
    files = [("a.pdf", b"1"), ("b.pdf", b"2"), ("kopie.pdf", b"1"), ("c.pdf", b"3"), ("noch eine.pdf", b"2")]
    assert app.unique_files(files) == [("a.pdf", b"1"), ("b.pdf", b"2"), ("c.pdf", b"3")]


def test_unique_files_compares_the_content_and_not_the_name(app):
    assert app.unique_files([("a.pdf", b"1"), ("a.pdf", b"2")]) == [("a.pdf", b"1"), ("a.pdf", b"2")]
    assert app.unique_files([]) == []


def test_equal_files_are_sent_once_and_the_first_name_stays(app, rt):
    files = [("A.pdf", PDF_A), ("Kopie von A.pdf", PDF_A), ("B.pdf", PDF_B), ("noch eine Kopie.pdf", PDF_A)]
    result, steps, fake = go(app, rt, "openai", uploads=files)
    assert uploads_of(fake) == [PDF_A, PDF_B] and result.entry["pdfs"] == ["A.pdf", "B.pdf"]
    assert steps[:2] == ["Lade Datei 1 von 2 zu OpenAI hoch …", "Lade Datei 2 von 2 zu OpenAI hoch …"]


@pytest.mark.parametrize("way", WAYS)
def test_without_files_nothing_is_uploaded_and_the_entry_has_no_file_names(app, rt, way):
    result, steps, fake = go(app, rt, way, uploads=[])
    assert steps == ["Starte …"] and uploads_of(fake) == []
    assert result.entry["pdf"] is None and result.entry["pdfs"] == []


def test_the_upload_function_is_the_one_in_the_entry_of_the_provider(app):
    """Issue #86: Die Zuordnung Anbieter -> Upload-Funktion (früher upload_function() in starts.py) steht im Eintrag."""
    assert app.PROVIDERS[PROVIDER_OPENAI].upload_file is app.upload_file_openai
    assert app.PROVIDERS[PROVIDER_CLAUDE].upload_file is app.upload_file_claude
    assert app.PROVIDERS[PROVIDER_GEMINI].upload_file is app.upload_file


@pytest.mark.parametrize("provider, fake", [(PROVIDER_GEMINI, FakeGemini), (PROVIDER_OPENAI, FakeOpenAI),
                                            (PROVIDER_CLAUDE, FakeClaude)])
def test_upload_to_provider_sends_a_file_the_provider_takes_with_its_own_function(app, provider, fake):
    client = fake()
    app.upload_to_provider(provider, client, "A.pdf", PDF_A)
    assert uploads_of(client) == [PDF_A]


@pytest.mark.parametrize("provider, fake, name, message", [
    (PROVIDER_OPENAI, FakeOpenAI, "ton.mp3", "„ton.mp3“: Audio nimmt OpenAI nicht an, nur Gemini."),
    (PROVIDER_CLAUDE, FakeClaude, "bericht.docx", "„bericht.docx“: .docx-Dateien nimmt Claude nicht an, nur PDF, Text "
                                                  "(auch CSV) und Bilder. Exportiere sie als PDF (Tabellen als CSV)."),
])
def test_upload_to_provider_refuses_what_the_provider_does_not_take_before_anything_is_sent(app, provider, fake, name,
                                                                                            message):
    client = fake()
    with pytest.raises(ValueError) as raised:
        app.upload_to_provider(provider, client, name, b"X")
    assert str(raised.value) == message and uploads_of(client) == []


@pytest.mark.parametrize("name", ["archiv.zip", "LIESMICH"])
def test_for_gemini_the_check_before_the_upload_changes_nothing_not_even_the_message(app, name):
    """Gemini nimmt jede Art an, die die App kennt: Die Prüfung vor dem Upload kann nur den Typ ablehnen, den die App
    nicht kennt, und das hat upload_file() vorher selbst getan, mit derselben Meldung."""
    with pytest.raises(ValueError) as own:
        app.upload_file(FakeGemini(), name, b"X")
    with pytest.raises(ValueError) as checked:
        app.upload_to_provider(PROVIDER_GEMINI, FakeGemini(), name, b"X")
    assert str(checked.value) == str(own.value)


# ---------- Dateien aus Google Drive ----------
@pytest.fixture
def drive(monkeypatch, home):
    return install_drive(monkeypatch, home, FakeDrive({
        "id-1": ("Aus Drive.pdf", "application/pdf", PDF_B),
        "id-2": ("Kopie von A.pdf", "application/pdf", PDF_A),  # gleicher Inhalt wie der Upload A.pdf
        "id-docx": ("Brief.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"W"),
    }))


def test_drive_files_come_after_the_uploads_and_the_step_is_announced_first(app, rt, drive):
    result, steps, fake = go(app, rt, "gemini-batch", uploads=[("A.pdf", PDF_A)], drive_refs=["id-1"])
    assert steps == ["Lade PDFs aus Google Drive …", "Lade Datei 1 von 2 zu Gemini hoch …",
                     "Lade Datei 2 von 2 zu Gemini hoch …", "Starte …"]
    assert uploads_of(fake) == [PDF_A, PDF_B] and result.entry["pdfs"] == ["A.pdf", "Aus Drive.pdf"]
    assert drive.downloaded == ["id-1"]


def test_a_drive_file_equal_to_an_upload_is_sent_once(app, rt, drive):
    result, _, fake = go(app, rt, "claude", uploads=[("A.pdf", PDF_A)], drive_refs=["id-2"])
    assert uploads_of(fake) == [PDF_A] and result.entry["pdfs"] == ["A.pdf"]


def test_without_drive_files_there_is_no_drive_step(app, rt, drive):
    assert "Lade PDFs aus Google Drive …" not in go(app, rt, "gemini-batch")[1]
    assert drive.downloaded == [] and drive.exported == []


@pytest.mark.parametrize("provider", [PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE])
@pytest.mark.parametrize("ref", ["id-1", "id-2"])
def test_a_drive_file_always_passes_the_check_of_every_provider(app, drive, provider, ref):
    """Darum prüft upload_to_provider() für alle Anbieter, ohne dass sich für eine Drive-Datei etwas ändert (Issue #86):
    Was aus Drive kommt, ist immer ein PDF, und das nimmt jeder Anbieter an."""
    name, _ = app.drive_fetch(ref)
    assert name.lower().endswith(".pdf") and app.check_files(provider, [name]) == []


def test_a_drive_file_that_is_no_pdf_stops_the_start_at_the_drive_step(app, rt, home, drive):
    steps, fake = [], FakeGemini()
    with pytest.raises(ValueError, match="kein PDF"):
        go(app, rt, "gemini-batch", client=fake, steps=steps, drive_refs=["id-docx"])
    assert steps == ["Lade PDFs aus Google Drive …"] and uploads_of(fake) == [] and read_history(home) == []


# ---------- Name ----------
def naming_with(app, gemini, **over):
    """Namensvergabe an: das Modell erzeugt den Namen mit dem Ersatzdienst gemini."""
    settings = dict(auto=True, get_client=lambda: gemini, model="namens-modell", think="low")
    return app.NamingSettings(**{**settings, **over})


@pytest.mark.parametrize("way", WAYS)
def test_a_typed_name_is_used_as_typed_without_asking_the_model(app, rt, way):
    gemini = FakeGemini()
    result, steps, _ = go(app, rt, way, label="  Mein Lauf  ", naming=naming_with(app, gemini))
    assert result.entry["label"] == "Mein Lauf" and (result.generated, result.name_error) == (False, None)
    assert "Erzeuge den Namen …" not in steps and gemini.name_calls == []


@pytest.mark.parametrize("way", WAYS)
def test_an_empty_name_is_generated_after_the_uploads_and_before_the_start(app, rt, way):
    gemini = FakeGemini(name_text="Quartalsbericht Zahlen")
    result, steps, _ = go(app, rt, way, label="", naming=naming_with(app, gemini))
    provider = WAYS[way]["provider"]
    assert steps == [f"Lade Datei 1 von 2 zu {provider} hoch …", f"Lade Datei 2 von 2 zu {provider} hoch …",
                     "Erzeuge den Namen …", "Starte …"]
    assert result.entry["label"] == "Quartalsbericht Zahlen" and result.generated is True and result.name_error is None
    assert len(gemini.name_calls) == 1 and gemini.name_calls[0]["model"] == "namens-modell"
    assert "Eins" in gemini.name_calls[0]["contents"]


def test_an_openai_run_asks_gemini_for_the_name_with_that_client_not_its_own(app, rt):
    gemini = FakeGemini(name_text="Zahlen im Quartal")
    openai = FakeOpenAI()
    result, _, _ = go(app, rt, "openai", client=openai, label="", naming=naming_with(app, gemini))
    assert result.entry["label"] == "Zahlen im Quartal" and len(gemini.name_calls) == 1
    assert openai.created_batches[0]["metadata"] == {"description": "Zahlen im Quartal"}  # der Name geht an OpenAI


def test_a_failing_name_does_not_stop_the_start_the_default_name_applies_and_the_reason_is_returned(app, rt, home):
    gemini = FakeGemini(name_error=ApiError(500, "kaputt"))
    result, steps, _ = go(app, rt, "gemini-batch", label="", naming=naming_with(app, gemini))
    assert re.fullmatch(DEFAULT_LABEL.format(kind="gemini"), result.entry["label"])
    assert result.generated is False
    assert result.name_error.startswith("Der Name ließ sich nicht aus dem Prompt erzeugen (")
    assert steps[-1] == "Starte …" and read_history(home) == [result.entry]


def test_an_empty_answer_of_the_model_gives_the_default_name_and_says_so(app, rt):
    gemini = FakeGemini(name_text="   ")
    result, _, _ = go(app, rt, "claude", label="", naming=naming_with(app, gemini))
    assert re.fullmatch(DEFAULT_LABEL.format(kind="claude"), result.entry["label"])
    assert result.generated is False and result.name_error == "Das Modell hat keinen Namen geliefert."


@pytest.mark.parametrize("way", WAYS)
def test_without_naming_the_default_name_follows_provider_and_mode_and_no_client_is_asked(app, rt, way):
    def no_call():
        raise AssertionError("Ohne Namensvergabe gibt es keinen Gemini-Client für den Namen.")

    result, steps, _ = go(app, rt, way, label="", naming=app.NamingSettings(auto=False, get_client=no_call))
    assert re.fullmatch(DEFAULT_LABEL.format(kind=WAYS[way]["kind"]), result.entry["label"])
    assert (result.generated, result.name_error) == (False, None) and "Erzeuge den Namen …" not in steps


def test_the_default_for_the_naming_is_off(app, rt):
    result, steps, _ = go(app, rt, "gemini-batch", label="")
    assert re.fullmatch(DEFAULT_LABEL.format(kind="gemini"), result.entry["label"])
    assert "Erzeuge den Namen …" not in steps


def test_without_a_gemini_client_the_default_name_applies_without_an_error_text(app, rt):
    result, _, _ = go(app, rt, "openai", label="", naming=app.NamingSettings(auto=True, get_client=lambda: None))
    assert re.fullmatch(DEFAULT_LABEL.format(kind="openai"), result.entry["label"])
    assert (result.generated, result.name_error) == (False, None)


# ---------- Fehler: Nichts wird gespeichert, der letzte Schritt nennt die Stelle ----------
def test_a_failing_upload_stops_the_start_and_stores_nothing(app, rt, home):
    steps = []
    with pytest.raises(ApiError):
        go(app, rt, "gemini-batch", client=FakeGemini(upload_error=ApiError(400, "kaputt")), steps=steps)
    assert steps == ["Lade Datei 1 von 2 zu Gemini hoch …"] and read_history(home) == []


@pytest.mark.parametrize("way, client, error", [
    ("gemini-batch", lambda: FakeGemini(create_error=ApiError(400, "ungültig")), ApiError),
    ("gemini-background", lambda: FakeGemini(interaction_create_errors={0: InteractionsError(400, "zu groß")}),
     InteractionsError),
    ("openai", lambda: FakeOpenAI(create_error=OpenAIError(400, "ungültig")), OpenAIError),
    ("claude", lambda: FakeClaude(create_error=ClaudeError(400, "ungültig")), ClaudeError),
])
def test_a_failing_start_at_the_provider_stores_nothing_and_is_reported_at_the_start_step(app, rt, home, way, client,
                                                                                         error):
    steps = []
    with pytest.raises(error):
        go(app, rt, way, client=client(), steps=steps)
    assert steps[-1] == "Starte …" and read_history(home) == []


def test_a_background_start_that_fails_later_cancels_the_running_ones_and_stores_nothing(app, rt, home):
    fake = FakeGemini(interaction_create_errors={1: InteractionsError(400, "ungültig")})
    with pytest.raises(RuntimeError, match="Prompt 2 von 2"):
        go(app, rt, "gemini-background", client=fake)
    assert fake.cancelled_interactions == ["v1_fake000001"] and read_history(home) == []


def test_the_background_mode_exists_only_with_gemini_and_openai(app, rt, home):
    steps, fake = [], FakeClaude()
    with pytest.raises(ValueError, match="nur bei Gemini und OpenAI"):
        go(app, rt, "claude", client=fake, steps=steps, background=True)
    assert steps == [] and uploads_of(fake) == [] and read_history(home) == []


def test_an_openai_background_start_that_fails_later_cancels_the_running_ones_and_stores_nothing(app, rt, home):
    fake = FakeOpenAI(response_create_errors={1: OpenAIError(400, "ungültig")})
    with pytest.raises(RuntimeError, match="Prompt 2 von 2"):
        go(app, rt, "openai-background", client=fake)
    assert fake.cancelled_responses == ["resp_fake000001"] and read_history(home) == []
    assert fake.created_batches == []  # nichts lief als Batch


def test_the_background_starts_are_the_ones_in_the_entries_of_the_providers(app):
    """Issue #123: start_at_provider() fragt die Beschreibung des Anbieters statt Gemini fest zu verdrahten."""
    gemini, openai, claude = (app.PROVIDERS[p] for p in (PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE))
    assert gemini.start_background is not None and openai.start_background is not None
    assert claude.start_background is None
    assert gemini.start_background is not openai.start_background


# ---------- Die Anfrage ----------
def test_a_request_needs_only_the_essentials_and_cannot_be_changed(app):
    request = app.StartRequest(provider=PROVIDER_GEMINI, model="m", prompts=["P"], think="high", max_out=1024)
    assert (request.background, request.uploads, request.drive_refs, request.system, request.cache,
            request.label) == (False, (), (), "", False, "")
    assert request.naming == app.NamingSettings() and request.naming.auto is False
    assert request.naming.get_client() is None
    with pytest.raises(FrozenInstanceError):
        request.model = "anderes"


def test_a_request_takes_only_named_arguments(app):
    with pytest.raises(TypeError):
        app.StartRequest(PROVIDER_GEMINI, "m", ["P"], "high", 1024)


# ---------- Das Hauptskript baut keinen Eintrag mehr ----------
RUN_START_CALLS = ("new_entry", "mutate_jobs", "start_batch", "start_openai_batch", "start_claude_batch",
                   "start_background", "start_openai_background", "upload_file", "upload_file_openai",
                   "upload_file_claude", "drive_fetch", "choose_label")


def test_the_main_script_calls_none_of_the_functions_that_run_start_calls():
    source = APP_PATH.read_text("utf-8")
    assert [name for name in RUN_START_CALLS if re.search(rf"\b{name}\b", source)] == []


def test_the_main_script_has_no_dict_literal_with_the_fields_of_an_entry():
    """Vor Issue #61 stand der Eintrag dreimal im Hauptskript (und einmal in start_background())."""
    offenders = []
    for node in ast.walk(ast.parse(APP_PATH.read_text("utf-8"))):
        if isinstance(node, ast.Dict):
            keys = {k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
            if keys & {"provider", "prompts", "pdfs", "max_out"}:
                offenders.append(f"Zeile {node.lineno}")
    assert not offenders, offenders

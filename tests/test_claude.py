"""Tests der Claude-Logik (nur Batch, Message Batches API): Anfrageaufbau, Datei-Upload, Ergebniszeilen und
Statusabfrage.

Die Oberflächentests stehen in tests/test_claude_ui.py, gemeinsame Anbieter-Tests in tests/test_provider_parity.py.
Die Antworten der Fakes sind echte SDK-Objekte und nach dem Schema des SDK gültig (siehe
test_the_sample_messages_match_the_sdk_schema). Vier Tests lassen außerdem den echten Code des SDK laufen und fangen nur
die HTTP-Anfragen ab (real_claude_client). Gegen die echte Anthropic-API laufen diese Tests nicht: Wie sie sich verhält,
steht unter „Verifikationsstand“ in der README.
"""
import hashlib
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from anthropic.types import Message
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages import MessageBatchIndividualResponse
from pydantic import TypeAdapter, ValidationError

from fakes import (
    ClaudeError,
    FakeClaude,
    batch_json,
    claude_errored,
    file_json,
    install_claude,
    json_response,
    jsonl_response,
    make_claude_message,
    real_claude_client,
)
from helpers import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    batch_entry,
    claude_entry,
    openai_entry,
)

PDF = "application/pdf"
FILES = [SimpleNamespace(id="file_A", mime_type=PDF), SimpleNamespace(id="file_B", mime_type="text/plain")]
CACHE = {"type": "ephemeral", "ttl": "1h"}


def result_line(key="prompt-1", **message_args):
    """Ein Ergebnis einer erfolgreichen Anfrage, so wie es die App aus dem SDK-Objekt macht (dict)."""
    return {"custom_id": key, "result": {"type": "succeeded", "message": make_claude_message(**message_args)}}


def requests(*keys):
    return [{"custom_id": k, "params": {}} for k in keys]


def started(fake, *keys):
    """Legt im Fake einen Batch zu den Schlüsseln an und liefert dessen ID."""
    return fake.messages.batches.create(requests=requests(*keys)).id


# ---------- Anbieter und Clients ----------
def test_ui_texts_used_by_the_claude_tests_match_the_app(app):
    assert app.PROVIDER_CLAUDE == PROVIDER_CLAUDE and list(app.PROVIDERS)[-1] == PROVIDER_CLAUDE


def test_entry_provider_reads_claude_entries_and_keeps_the_others(app):
    assert app.entry_provider(claude_entry()) == PROVIDER_CLAUDE
    assert app.entry_provider(openai_entry()) == PROVIDER_OPENAI
    assert app.entry_provider(batch_entry()) == PROVIDER_GEMINI
    assert app.entry_provider({"provider": "etwas Unbekanntes"}) == PROVIDER_GEMINI


def test_make_client_builds_the_claude_client(app, monkeypatch):
    fake = install_claude(monkeypatch, FakeClaude())
    assert app.make_client(PROVIDER_CLAUDE, "sk-ant-1") is fake and fake.client_kwargs == [{"api_key": "sk-ant-1"}]


# ---------- Dateiname und MIME-Typ ----------
@pytest.mark.parametrize("name, expected", [
    ("Bericht.pdf", "Bericht.pdf"),
    ("Buch: Teil 1?.pdf", "Buch- Teil 1-.pdf"),
    ('a/b\\c|d*e"f<g>h.txt', "a-b-c-d-e-f-g-h.txt"),
    ("Zeile\nUmbruch.md", "Zeile-Umbruch.md"),
    ("<>.pdf", "-.pdf"),
    ("Größe überprüfen.pdf", "Größe überprüfen.pdf"),  # Umlaute sind erlaubt
])
def test_claude_filename_replaces_the_characters_the_files_api_rejects(app, name, expected):
    assert app.claude_filename(name) == expected


def test_claude_filename_cuts_a_too_long_name_before_the_extension(app):
    name = app.claude_filename("x" * 400 + ".pdf")
    assert len(name) == 255 and name.endswith("xxx.pdf")


@pytest.mark.parametrize("name, mime", [
    ("buch.pdf", "application/pdf"), ("foto.png", "image/png"), ("foto.JPG", "image/jpeg"),
    ("foto.webp", "image/webp"), ("notiz.txt", "text/plain"), ("README.md", "text/plain"),
    ("tabelle.csv", "text/plain"),  # CSV geht als Text: Claude liest als Dokument nur PDF und text/plain
    ("skript.py", "text/plain"),
])
def test_claude_mime_sends_pdf_and_images_as_they_are_and_all_text_as_text_plain(app, name, mime):
    assert app.claude_mime(name) == mime


@pytest.mark.parametrize("name, part", [
    ("bericht.docx", "nimmt Claude nicht an"), ("folien.pptx", "nimmt Claude nicht an"),
    ("zahlen.xlsx", "nimmt Claude nicht an"), ("ton.mp3", "Audio nimmt Claude nicht an"),
    ("film.mp4", "Video nimmt Claude nicht an"), ("archiv.zip", "wird nicht unterstützt"),
    ("LIESMICH", "Ohne Endung"),
])
def test_the_upload_to_claude_rejects_what_claude_does_not_take_with_the_message_of_check_files(app, name, part):
    """Issue #86: Die Prüfung liegt nicht mehr in claude_mime() (es steht unter providers.py und kennt nur Claude),
    sondern in der Funktion über dem Verzeichnis. Die Meldung ist dieselbe wie vorher."""
    with pytest.raises(ValueError, match=part) as raised:
        app.upload_to_provider(PROVIDER_CLAUDE, FakeClaude(), name, b"X")
    assert str(raised.value) == app.check_files(PROVIDER_CLAUDE, [name])[0]


@pytest.mark.parametrize("name, part", [("archiv.zip", "wird nicht unterstützt"), ("LIESMICH", "Ohne Endung")])
def test_claude_mime_only_maps_and_still_refuses_a_type_the_app_does_not_know_at_all(app, name, part):
    with pytest.raises(ValueError, match=part):
        app.claude_mime(name)


# ---------- Anfrageaufbau und Batch ----------
def test_claude_request_puts_the_files_first_and_sets_all_options(app):
    params = app.claude_request("claude-opus-5-5", FILES, "Frage", "Sei kurz.", "high", 4096)
    assert params == {
        "model": "claude-opus-5-5", "max_tokens": 4096, "system": "Sei kurz.", "output_config": {"effort": "high"},
        "messages": [{"role": "user", "content": [
            {"type": "document", "source": {"type": "file", "file_id": "file_A"}},
            {"type": "document", "source": {"type": "file", "file_id": "file_B"}},
            {"type": "text", "text": "Frage"}]}]}


def test_claude_request_sends_images_as_image_blocks_and_keeps_the_order(app):
    files = [SimpleNamespace(id="file_1", mime_type="image/png"), SimpleNamespace(id="file_2", mime_type=PDF),
             SimpleNamespace(id="file_3", mime_type="image/jpeg")]
    content = app.claude_request("m", files, "Frage", "", "Standard", 100)["messages"][0]["content"]
    assert [(b["type"], b.get("source", {}).get("file_id")) for b in content] == [
        ("image", "file_1"), ("document", "file_2"), ("image", "file_3"), ("text", None)]


def test_claude_request_with_standard_effort_and_no_system_sends_neither(app):
    params = app.claude_request("m", [], "Frage", "", "Standard", 32768)
    assert params == {"model": "m", "max_tokens": 32768,
                      "messages": [{"role": "user", "content": [{"type": "text", "text": "Frage"}]}]}


def test_every_effort_except_standard_is_sent_as_output_config_effort(app):
    efforts = app.PROVIDERS[PROVIDER_CLAUDE].efforts  # Issue #87: Die Stufen stehen im Eintrag (früher CLAUDE_EFFORTS)
    assert efforts == ("low", "medium", "high", "xhigh", "max")
    for effort in efforts:
        assert app.claude_request("m", [], "F", "", effort, 100)["output_config"] == {"effort": effort}


def test_max_out_is_sent_as_a_whole_number(app):
    assert app.claude_request("m", [], "F", "", "Standard", 4096.0)["max_tokens"] == 4096


def test_claude_request_marks_only_the_last_file_for_the_prompt_cache(app):
    content = app.claude_request("m", FILES, "Frage", "Sei kurz.", "Standard", 100,
                                 cache=True)["messages"][0]["content"]
    # die Datei trägt die Marke, nicht der Prompt
    assert [b.get("cache_control") for b in content] == [None, CACHE, None]
    plain = app.claude_request("m", FILES, "Frage", "Sei kurz.", "Standard", 100)["messages"][0]["content"]
    assert not any("cache_control" in b for b in plain)  # Voreinstellung: kein Cache


def test_the_cache_marker_needs_a_file_and_otherwise_nothing_is_marked(app):
    params = app.claude_request("m", [], "Frage", "Sei kurz.", "Standard", 100, cache=True)
    assert "cache_control" not in json.dumps(params)


def test_the_claude_requests_are_valid_for_the_sdk_schema(app):
    files = FILES + [SimpleNamespace(id="file_C", mime_type="image/png")]
    schema = TypeAdapter(MessageCreateParamsNonStreaming)
    for effort in ("Standard", *app.PROVIDERS[PROVIDER_CLAUDE].efforts):
        for cache in (False, True):
            params = app.claude_request("claude-sonnet-5-5", files, "Frage", "Sei kurz.", effort, 4096, cache)
            schema.validate_python(params)
    schema.validate_python(app.claude_request("claude-sonnet-5-5", [], "Frage", "", "Standard", 4096))
    broken = app.claude_request("claude-sonnet-5-5", files, "Frage", "", "Standard", 4096)
    broken["output_config"] = {"effort": "ultra"}  # der Test beißt: Das Schema kennt diese Stufe nicht
    with pytest.raises(ValidationError):
        schema.validate_python(broken)


def test_start_claude_batch_writes_one_jsonl_line_per_prompt_and_creates_the_batch(app, home):
    fake = FakeClaude()
    batch_id, keyed = app.start_claude_batch(fake, "claude-opus-5-5", FILES, ["Eins", "Zwei"], "Sei kurz.", "high",
                                             4096)
    assert batch_id == "msgbatch_fake000001" and keyed == {"prompt-1": "Eins", "prompt-2": "Zwei"}
    assert fake.created_batches == [{"count": 2}]
    assert [r["custom_id"] for r in fake.batch_requests] == ["prompt-1", "prompt-2"]
    assert fake.batch_requests[1]["params"] == app.claude_request(
        "claude-opus-5-5", FILES, "Zwei", "Sei kurz.", "high", 4096)
    # zur Kontrolle liegt dieselbe Anfrage im Ordner data
    [path] = list((home / "data").glob("requests_claude_*.jsonl"))
    assert [json.loads(line) for line in path.read_text("utf-8").splitlines()] == fake.batch_requests


def test_start_claude_batch_passes_the_cache_option_on_to_every_request(app):
    fake = FakeClaude()
    app.start_claude_batch(fake, "m", FILES, ["Eins", "Zwei"], "", "Standard", 100, cache=True)
    for request in fake.batch_requests:
        assert [b.get("cache_control") for b in request["params"]["messages"][0]["content"]] == [None, CACHE, None]
    other = FakeClaude()
    app.start_claude_batch(other, "m", FILES, ["Eins"], "", "Standard", 100)  # ohne Angabe: kein Cache
    assert "cache_control" not in json.dumps(other.batch_requests)


def test_a_failing_batch_creation_raises_and_leaves_no_batch(app):
    fake = FakeClaude(create_error=ClaudeError(400, "Ungültige Anfrage"))
    with pytest.raises(ClaudeError):
        app.start_claude_batch(fake, "m", [], ["Eins"], "", "Standard", 100)
    assert fake.created_batches == []


# ---------- Datei-Upload ----------
def test_upload_file_claude_asks_only_whether_a_remembered_file_is_still_alive(app):
    """Das gemeinsame Verhalten (ein Upload je Inhalt, Zuordnung nach Inhalt) steht in tests/test_filemap.py."""
    fake = FakeClaude()
    first = app.upload_file_claude(fake, "buch.pdf", b"PDF-INHALT")
    again = app.upload_file_claude(fake, "kopie.pdf", b"PDF-INHALT")  # gleicher Inhalt, anderer Name
    assert first.id == again.id == "file_fake000001"
    assert fake.metadata_calls == ["file_fake000001"]  # die zweite Anfrage prüfte nur, ob die Datei noch lebt


def test_upload_file_claude_sends_the_pdf_with_a_safe_name_the_pdf_type_and_a_lifetime(app):
    fake = FakeClaude()
    f = app.upload_file_claude(fake, "Buch: Teil 1.pdf", b"PDF")
    assert fake.upload_names == ["Buch- Teil 1.pdf"] and fake.upload_mimes == [PDF]
    assert fake.file_calls == [{"expires_in_seconds": 3 * 24 * 3600}]
    assert f.expires_at is not None and f.expires_at - datetime.now(UTC) > timedelta(days=2)


@pytest.mark.parametrize("name", ["notiz.txt", "daten.csv", "README.md", "skript.py", "log.JSON"])
def test_upload_file_claude_sends_text_and_csv_as_text_plain_and_they_become_documents(app, name):
    fake = FakeClaude()
    f = app.upload_file_claude(fake, name, b"Text")
    assert fake.upload_mimes == ["text/plain"] and app.claude_file_part(f) == {
        "type": "document", "source": {"type": "file", "file_id": f.id}}


@pytest.mark.parametrize("name, mime", [("foto.png", "image/png"), ("foto.JPG", "image/jpeg"),
                                        ("foto.webp", "image/webp")])
def test_upload_file_claude_sends_images_with_their_type_and_they_become_image_blocks(app, name, mime):
    fake = FakeClaude()
    f = app.upload_file_claude(fake, name, b"BILD")
    assert fake.upload_mimes == [mime] and app.claude_file_part(f) == {
        "type": "image", "source": {"type": "file", "file_id": f.id}}


def test_a_remembered_image_stays_an_image_block_after_a_restart(app):
    fake = FakeClaude()
    app.upload_file_claude(fake, "foto.png", b"BILD")
    again = app.upload_file_claude(fake, "foto.png", b"BILD")  # später: Die Datei kommt aus der Merkliste
    assert fake.uploads == [b"BILD"] and app.claude_file_part(again)["type"] == "image"


@pytest.mark.parametrize("name", ["bericht.docx", "folien.pptx", "zahlen.xlsx", "ton.mp3", "film.mp4", "archiv.zip",
                                  "LIESMICH"])
def test_the_upload_to_claude_rejects_what_claude_does_not_take_before_uploading(app, home, name):
    fake = FakeClaude()
    with pytest.raises(ValueError):
        app.upload_to_provider(PROVIDER_CLAUDE, fake, name, b"X")
    assert fake.uploads == [] and not (home / "data" / "claude_files.json").exists()


def test_upload_file_claude_uploads_again_when_the_file_would_expire_during_a_batch(app):
    """Ein Batch läuft bis zu 24 Stunden: Eine Datei, die früher verfällt, würde ihn mit Fehlern enden lassen."""
    fake = FakeClaude()
    first = app.upload_file_claude(fake, "a.pdf", b"PDF")
    now = datetime.now(UTC)
    fake.expiry[first.id] = now + timedelta(hours=40)  # lebt lange genug: wiederverwenden
    assert app.upload_file_claude(fake, "a.pdf", b"PDF").id == first.id and len(fake.uploads) == 1
    fake.expiry[first.id] = now + timedelta(hours=20)  # zu kurz: neu hochladen
    assert app.upload_file_claude(fake, "a.pdf", b"PDF").id != first.id and len(fake.uploads) == 2


def test_upload_file_claude_uploads_again_when_the_metadata_of_an_expired_file_is_still_readable(app):
    fake = FakeClaude()
    first = app.upload_file_claude(fake, "a.pdf", b"PDF")
    fake.expiry[first.id] = datetime.now(UTC) - timedelta(days=1)  # die API liefert die Metadaten noch eine Weile
    assert app.upload_file_claude(fake, "a.pdf", b"PDF").id != first.id and len(fake.uploads) == 2


def test_file_alive_needs_the_minimum_lifetime_and_accepts_files_without_expiry(app):
    now = datetime(2026, 11, 19, 0, 0, tzinfo=UTC)
    assert app.file_alive(SimpleNamespace(expires_at=None), now)
    assert app.file_alive(SimpleNamespace(), now)  # ohne das Feld ebenfalls
    assert app.file_alive(SimpleNamespace(expires_at=now + timedelta(seconds=app.CLAUDE_FILE_MIN_LEFT)), now)
    assert not app.file_alive(SimpleNamespace(expires_at=now + timedelta(seconds=app.CLAUDE_FILE_MIN_LEFT - 1)), now)
    assert app.file_alive(SimpleNamespace(expires_at=datetime(2026, 11, 20, 12, 0)), now)  # ohne Zeitzone gilt UTC
    assert not app.file_alive(SimpleNamespace(expires_at=datetime(2026, 11, 19, 12, 0)), now)


def test_the_minimum_lifetime_covers_a_whole_batch_and_stays_below_the_upload_lifetime(app):
    assert 24 * 3600 < app.CLAUDE_FILE_MIN_LEFT < app.CLAUDE_FILE_TTL
    assert 3600 <= app.CLAUDE_FILE_TTL <= 90 * 24 * 3600  # erlaubt laut Files API: 1 Stunde bis 90 Tage


# ---------- Ergebniszeilen ----------
def test_parse_claude_line_reads_text_tokens_and_model(app):
    line = result_line(text="Hallo Welt", input_tokens=10, cache_read=80, cache_creation=5, thinking=12, output=30)
    row = app.parse_claude_line(line, {"prompt-1": "Gruß?"})
    assert (row["key"], row["prompt"], row["text"], row["model"]) == (
        "prompt-1", "Gruß?", "Hallo Welt", "claude-sonnet-5-5")
    assert (row["finish"], row["error"]) == ("STOP", None)
    # Eingabe zählt alles (ohne Cache, aus dem Cache gelesen, in den Cache geschrieben), „aus dem Cache“ nur
    # das Gelesene
    assert (row["in"], row["cached"], row["think"], row["out"]) == (95, 80, 12, 18)
    assert row["usage"]["cache_creation_input_tokens"] == 5 and row["usage"]["output_tokens"] == 30


def test_parse_claude_line_ignores_thinking_blocks_and_joins_text_blocks(app):
    message = make_claude_message("Teil eins. ")
    message["content"] += [{"type": "redacted_thinking", "data": "xyz"}, {"type": "text", "text": "Teil zwei."}]
    row = app.parse_claude_line({"custom_id": "prompt-1", "result": {"type": "succeeded", "message": message}}, {})
    assert row["text"] == "Teil eins. Teil zwei." and row["error"] is None


def test_parse_claude_line_never_reports_more_thinking_than_output(app):
    row = app.parse_claude_line(result_line(thinking=50, output=30), {})
    assert (row["think"], row["out"]) == (50, 0)


def test_parse_claude_line_without_thinking_details_counts_everything_as_output(app):
    line = result_line(output=30)
    del line["result"]["message"]["usage"]["output_tokens_details"]
    row = app.parse_claude_line(line, {})
    assert (row["think"], row["out"]) == (0, 30)


def test_parse_claude_line_without_cache_fields_counts_only_the_plain_input(app):
    line = result_line(input_tokens=42)
    for field in ("cache_creation_input_tokens", "cache_read_input_tokens"):
        del line["result"]["message"]["usage"][field]
    row = app.parse_claude_line(line, {})
    assert (row["in"], row["cached"]) == (42, 0)


@pytest.mark.parametrize("stop, finish", [
    ("end_turn", "STOP"), ("max_tokens", "MAX_TOKENS"), ("stop_sequence", "STOP_SEQUENCE"),
    ("model_context_window_exceeded", "MODEL_CONTEXT_WINDOW_EXCEEDED"), ("pause_turn", "PAUSE_TURN")])
def test_parse_claude_line_maps_the_stop_reasons(app, stop, finish):
    row = app.parse_claude_line(result_line(stop_reason=stop), {})
    assert row["finish"] == finish and row["error"] is None  # ein Text da: kein Fehler, auch bei MAX_TOKENS


def test_parse_claude_line_without_a_stop_reason_says_unknown(app):
    line = result_line()
    line["result"]["message"]["stop_reason"] = None
    assert app.parse_claude_line(line, {})["finish"] == "unbekannt"


def test_parse_claude_line_reports_errors_with_type_message_and_request_id(app):
    line = {"custom_id": "prompt-2",
            "result": claude_errored("invalid_request_error", "Stufe xhigh unbekannt", "req_9")}
    row = app.parse_claude_line(line, {"prompt-2": "B"})
    assert row["error"] == "invalid_request_error: Stufe xhigh unbekannt (request_id: req_9)"
    assert (row["text"], row["finish"], row["model"], row["in"], row["out"]) == ("", "unbekannt", "unbekannt", 0, 0)
    assert row["prompt"] == "B"


def test_claude_error_text_handles_odd_shapes(app):
    assert app.claude_error_text({"type": "error", "error": {"type": "overloaded_error", "message": "Zu voll"}}) == \
        "overloaded_error: Zu voll"
    assert app.claude_error_text({"type": "api_error", "message": "Kaputt"}) == "api_error: Kaputt"
    assert app.claude_error_text({"foo": "bär"}) == '{"foo": "bär"}'
    assert app.claude_error_text("nur Text") == "nur Text" and app.claude_error_text(None) == "None"


def test_parse_claude_line_reports_canceled_and_expired_requests_as_not_billed(app):
    canceled = app.parse_claude_line({"custom_id": "prompt-1", "result": {"type": "canceled"}}, {})
    expired = app.parse_claude_line({"custom_id": "prompt-2", "result": {"type": "expired"}}, {})
    assert canceled["error"].startswith("Abgebrochen") and "nicht berechnet" in canceled["error"]
    assert expired["error"].startswith("Abgelaufen") and "24-Stunden-Limit" in expired["error"]
    assert canceled["finish"] == expired["finish"] == "unbekannt" and canceled["text"] == expired["text"] == ""


def test_parse_claude_line_shows_a_refusal_as_the_reason_for_the_missing_text(app):
    refusal = {"category": "cyber", "explanation": "Dabei helfe ich nicht."}
    row = app.parse_claude_line(result_line(refusal=refusal), {})
    assert row["finish"] == "REFUSAL"
    assert row["error"] == "Das Modell hat abgelehnt (Kategorie: cyber): Dabei helfe ich nicht."
    bare = app.parse_claude_line(result_line(refusal={}), {})  # ohne Kategorie und Erklärung
    assert bare["error"] == "Das Modell hat abgelehnt."


def test_parse_claude_line_without_text_reports_the_finish_reason(app):
    row = app.parse_claude_line(result_line(text="", stop_reason="max_tokens"), {})
    assert row["finish"] == "MAX_TOKENS" and row["error"] == "Keine Antwort (Abschlussgrund: MAX_TOKENS)"


def test_parse_claude_line_of_an_unknown_result_type(app):
    assert app.parse_claude_line({"custom_id": "prompt-1", "result": {"type": "seltsam"}}, {})["error"] == \
        "Unbekanntes Ergebnis (seltsam)"
    assert app.parse_claude_line({"custom_id": "prompt-1"}, {})["error"] == "Unbekanntes Ergebnis (ohne Art)"
    assert app.parse_claude_line({}, {})["key"] == "?"


def test_sort_rows_orders_numerically_and_parse_results_still_does(app):
    keys = ["prompt-10", "prompt-2", "prompt-1"]
    assert [r["key"] for r in app.sort_rows([{"key": k} for k in keys])] == ["prompt-1", "prompt-2", "prompt-10"]
    raw = "\n".join(json.dumps({"key": k, "response": {}}) for k in keys).encode()
    assert [r["key"] for r in app.parse_results(raw, {})] == ["prompt-1", "prompt-2", "prompt-10"]


def test_the_sample_messages_match_the_sdk_schema():
    for args in ({}, {"cache_read": 50, "cache_creation": 7}, {"text": "", "stop_reason": "max_tokens"},
                 {"refusal": {"category": "bio", "explanation": "Nein"}}, {"refusal": {}}):
        Message.model_validate(make_claude_message(**args))
    for result in ({"type": "succeeded", "message": make_claude_message()}, claude_errored(), {"type": "expired"},
                   {"type": "canceled"}):
        MessageBatchIndividualResponse.model_validate({"custom_id": "prompt-1", "result": result})


# ---------- Status und Ergebnisse ----------
def test_fetch_claude_batch_while_running_loads_no_results(app):
    fake = FakeClaude(batch_status="in_progress")
    batch_id = started(fake, "prompt-1")
    assert app.fetch_claude_batch(fake, {"name": batch_id, "prompts": {}}) == ("in_progress", None, None, None)
    assert fake.results_calls == [] and fake.get_calls == 1


def test_fetch_claude_batch_canceling_is_not_final_and_loads_no_results(app):
    fake = FakeClaude(batch_status="canceling")
    batch_id = started(fake, "prompt-1")
    assert app.fetch_claude_batch(fake, {"name": batch_id, "prompts": {}})[:2] == ("canceling", None)
    assert fake.results_calls == []


def test_fetch_claude_batch_ended_reads_the_results_in_numeric_order(app):
    fake = FakeClaude(batch_text="Antwort", batch_cached=64)
    batch_id = started(fake, "prompt-10", "prompt-2", "prompt-1")  # der Dienst ordnet die Ergebnisse beliebig
    prompts = {"prompt-1": "A", "prompt-2": "B", "prompt-10": "C"}
    state, rows, error, model = app.fetch_claude_batch(fake, {"name": batch_id, "prompts": prompts})
    assert (state, error, model) == ("ended", None, "claude-sonnet-5-5")
    assert [(r["key"], r["prompt"]) for r in rows] == [("prompt-1", "A"), ("prompt-2", "B"), ("prompt-10", "C")]
    assert all(r["text"] == "Antwort" and r["cached"] == 64 for r in rows) and fake.results_calls == [batch_id]


def test_fetch_claude_batch_mixes_answers_errors_and_expired_requests(app):
    fake = FakeClaude(failing={"prompt-2": claude_errored("overloaded_error", "Zu voll"),
                               "prompt-3": {"type": "expired"}})
    batch_id = started(fake, "prompt-1", "prompt-2", "prompt-3")
    state, rows, error, model = app.fetch_claude_batch(fake, {"name": batch_id, "prompts": {}})
    assert state == "ended" and error is None and model == "claude-sonnet-5-5"
    assert [bool(r["text"]) for r in rows] == [True, False, False]
    assert rows[1]["error"].startswith("overloaded_error: Zu voll") and rows[2]["error"].startswith("Abgelaufen")


def test_fetch_claude_batch_without_a_single_answer_has_no_model(app):
    fake = FakeClaude(failing={"prompt-1": claude_errored(), "prompt-2": {"type": "canceled"}})
    batch_id = started(fake, "prompt-1", "prompt-2")
    state, rows, error, model = app.fetch_claude_batch(fake, {"name": batch_id, "prompts": {}})
    assert state == "ended" and model is None and len(rows) == 2 and all(r["error"] for r in rows)


def test_fetch_claude_batch_of_an_empty_result_list_gives_no_rows(app):
    fake = FakeClaude()
    batch_id = started(fake)  # keine Anfragen, also keine Ergebnisse
    assert app.fetch_claude_batch(fake, {"name": batch_id, "prompts": {}}) == ("ended", None, None, None)


def test_only_ended_counts_as_done_for_claude(app):
    done = app.PROVIDERS[PROVIDER_CLAUDE].done  # Issue #86: Die Endzustände stehen im Eintrag (früher config.DONE)
    assert "ended" in done
    assert not {"in_progress", "canceling"} & done


def test_cancel_batch_calls_the_messages_batches_api_for_claude_entries(app):
    fake = FakeClaude(batch_status="in_progress")
    app.cancel_batch(fake, claude_entry())
    assert fake.cancelled == ["msgbatch_01abc123def456"]


# ---------- Echter SDK-Code, nur das HTTP ist abgefangen ----------
def http_log(responder):
    """Handler für real_claude_client(): zeichnet jede Anfrage auf, responder(request) liefert die Antwort."""
    seen = []

    def handler(request):
        seen.append(SimpleNamespace(method=request.method, path=request.url.path, headers=request.headers,
                                    body=request.read()))
        return responder(request)
    return seen, handler


def test_the_real_sdk_sends_the_expected_http_requests_for_the_upload_and_the_batch(app):
    def responder(request):
        return json_response(file_json("file_abc") if request.url.path == "/v1/files" else batch_json("msgbatch_x"))

    seen, handler = http_log(responder)
    client = real_claude_client(handler)
    f = app.upload_file_claude(client, "Buch: Teil 1.pdf", b"%PDF-1.7")
    batch_id, keyed = app.start_claude_batch(client, "claude-sonnet-5-5", [f], ["Frage 1", "Frage 2"], "Sei kurz.",
                                             "xhigh", 2048, cache=True)
    assert batch_id == "msgbatch_x" and keyed == {"prompt-1": "Frage 1", "prompt-2": "Frage 2"}
    upload, create = seen
    assert (upload.method, upload.path) == ("POST", "/v1/files")
    assert b'name="expires_in_seconds"' in upload.body and b"259200" in upload.body  # 3 Tage
    assert b'filename="Buch- Teil 1.pdf"' in upload.body and b"Content-Type: application/pdf" in upload.body
    assert b"%PDF-1.7" in upload.body
    assert (create.method, create.path) == ("POST", "/v1/messages/batches")
    body = json.loads(create.body)
    assert [r["custom_id"] for r in body["requests"]] == ["prompt-1", "prompt-2"]
    assert body["requests"][1]["params"] == {
        "model": "claude-sonnet-5-5", "max_tokens": 2048, "system": "Sei kurz.", "output_config": {"effort": "xhigh"},
        "messages": [{"role": "user", "content": [
            {"type": "document", "source": {"type": "file", "file_id": "file_abc"}, "cache_control": CACHE},
            {"type": "text", "text": "Frage 2"}]}]}
    # Files API und Message Batches API brauchen laut Doku keinen Beta-Header: Der Test hält diese Annahme fest
    assert not any("anthropic-beta" in r.headers for r in seen)


def test_the_real_sdk_checks_a_remembered_file_with_one_get_and_uploads_again_after_a_404(app, home):
    (home / "data").mkdir(parents=True, exist_ok=True)
    (home / "data" / "claude_files.json").write_text(
        json.dumps({hashlib.sha256(b"PDF").hexdigest(): "file_old"}), "utf-8")
    state = {"old_exists": True}

    def responder(request):
        if request.method == "POST":
            return json_response(file_json("file_new"))
        if request.url.path == "/v1/files/file_old" and state["old_exists"]:
            return json_response(file_json("file_old"))
        return json_response({"type": "error", "error": {"type": "not_found_error", "message": "File not found"}}, 404)

    seen, handler = http_log(responder)
    client = real_claude_client(handler)
    assert app.upload_file_claude(client, "a.pdf", b"PDF").id == "file_old"
    assert [(r.method, r.path) for r in seen] == [("GET", "/v1/files/file_old")]  # nur geprüft, nicht hochgeladen
    state["old_exists"] = False
    assert app.upload_file_claude(client, "a.pdf", b"PDF").id == "file_new"
    assert [(r.method, r.path) for r in seen[1:]] == [("GET", "/v1/files/file_old"), ("POST", "/v1/files")]
    assert json.loads((home / "data" / "claude_files.json").read_text("utf-8")) == {
        hashlib.sha256(b"PDF").hexdigest(): "file_new"}


def test_the_real_sdk_reads_status_results_and_cancel_over_http(app):
    lines = [result_line("prompt-1", text="Hallo", input_tokens=10, cache_read=90, thinking=12, output=30),
             {"custom_id": "prompt-2", "result": claude_errored("invalid_request_error", "xhigh unbekannt", "req_7")},
             {"custom_id": "prompt-3", "result": {"type": "expired"}}]
    state = {"status": "in_progress"}

    def responder(request):
        if request.url.path.endswith("/results"):
            return jsonl_response(lines)
        if request.url.path.endswith("/cancel"):
            return json_response(batch_json("msgbatch_x", "canceling", processing=3))
        return json_response(batch_json("msgbatch_x", state["status"], succeeded=1, errored=1, expired=1)
                             if state["status"] == "ended" else batch_json("msgbatch_x", "in_progress", processing=3))

    seen, handler = http_log(responder)
    client = real_claude_client(handler)
    j = {"name": "msgbatch_x", "prompts": {"prompt-1": "A", "prompt-2": "B", "prompt-3": "C"}}
    assert app.fetch_claude_batch(client, j) == ("in_progress", None, None, None)
    assert [(r.method, r.path) for r in seen] == [("GET", "/v1/messages/batches/msgbatch_x")]  # noch keine Ergebnisse
    state["status"] = "ended"
    status, rows, error, model = app.fetch_claude_batch(client, j)
    assert (status, error, model) == ("ended", None, "claude-sonnet-5-5") and len(rows) == 3
    assert (rows[0]["text"], rows[0]["prompt"], rows[0]["in"], rows[0]["cached"], rows[0]["think"], rows[0]["out"]) == (
        "Hallo", "A", 100, 90, 12, 18)
    assert rows[1]["error"] == "invalid_request_error: xhigh unbekannt (request_id: req_7)"
    assert rows[2]["error"].startswith("Abgelaufen")
    assert (seen[-1].method, seen[-1].path) == ("GET", "/v1/messages/batches/msgbatch_x/results")
    app.cancel_batch(client, claude_entry(name="msgbatch_x"))
    assert (seen[-1].method, seen[-1].path) == ("POST", "/v1/messages/batches/msgbatch_x/cancel")


def test_a_missing_batch_raises_an_error_that_carries_the_http_status_the_app_checks(app):
    def responder(request):
        return json_response({"type": "error", "error": {"type": "not_found_error", "message": "Batch not found"}}, 404)

    client = real_claude_client(http_log(responder)[1])
    with pytest.raises(Exception) as caught:
        app.fetch_claude_batch(client, {"name": "msgbatch_gone", "prompts": {}})
    # daran erkennt views.job_panel es
    assert caught.value.status_code == 404 and "Batch not found" in str(caught.value)

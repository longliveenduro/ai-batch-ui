"""Tests der Dateien, die Claude mit der Code-Ausführung erzeugt (Issue #43): das Werkzeug in der Anfrage, die Dateien
im Ergebnis erkennen, sie aus der Files API holen und lokal sichern.

Die Oberflächentests dazu stehen in tests/test_claude_ui.py, das Sichern selbst in tests/test_artifacts.py, die übrige
Claude-Logik in tests/test_claude.py. Die Antworten der Fakes sind nach dem Schema des SDK gültig (siehe
test_the_sample_message_with_files_matches_the_sdk_schema). Ein Test lässt den echten Code des SDK laufen und fängt nur
das HTTP ab. Gegen die echte Anthropic-API laufen diese Tests nicht: Wie sie sich verhält, steht unter
„Verifikationsstand“ in der README.
"""
import json
import logging
from types import SimpleNamespace

import pytest
from anthropic.types import CodeExecutionTool20250825Param, Message
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages import MessageBatchIndividualResponse
from pydantic import TypeAdapter, ValidationError

from fakes import (
    ClaudeError,
    FakeClaude,
    batch_json,
    bytes_response,
    claude_errored,
    file_json,
    json_response,
    jsonl_response,
    make_claude_message,
    real_claude_client,
)

FILES = [SimpleNamespace(id="file_A", mime_type="application/pdf")]
TOOL = {"type": "code_execution_20250825", "name": "code_execution"}
CACHE = {"type": "ephemeral", "ttl": "1h"}
XLSX = ("Umsatz.xlsx", b"PK-XLSX-INHALT")
PDF = ("Bericht.pdf", b"%PDF-1.7 Bericht")


def started(fake, *keys):
    """Legt im Fake einen Batch zu den Schlüsseln an und liefert dessen ID."""
    return fake.messages.batches.create(requests=[{"custom_id": k, "params": {}} for k in keys]).id


def fetch(app, fake, *keys, prompts=None):
    batch_id = started(fake, *keys)
    return app.fetch_claude_batch(fake, {"name": batch_id, "prompts": prompts or {}}), batch_id


def tool_block(kind, **over):
    return {"type": kind, **over}


# ---------- Das Werkzeug in der Anfrage ----------
def test_the_code_execution_tool_is_the_one_in_the_docs_of_anthropic(app):
    assert app.CLAUDE_CODE_TOOL == TOOL  # Name und Fassung stehen in config.py, an der einen Stelle


def test_a_request_carries_the_tool_only_when_code_execution_is_on(app):
    for kwargs in ({}, {"code": False}):
        assert "tools" not in app.claude_request("claude-sonnet-5-5", FILES, "Frage", "", "Standard", 4096, **kwargs)
    request = app.claude_request("claude-sonnet-5-5", FILES, "Frage", "", "Standard", 4096, code=True)
    assert request["tools"] == [TOOL]
    request["tools"][0]["name"] = "geändert"  # eine Kopie: Eine Anfrage verändert die Konstante nicht
    assert app.CLAUDE_CODE_TOOL == TOOL


def test_the_request_with_the_tool_is_valid_for_the_sdk_schema(app):
    schema = TypeAdapter(MessageCreateParamsNonStreaming)
    for effort in ("Standard", "high"):
        for cache in (False, True):
            schema.validate_python(app.claude_request("claude-sonnet-5-5", FILES, "Frage", "Sei kurz.", effort, 4096,
                                                      cache, True))
    # Die Liste der Werkzeuge im Schema der Anfrage ist locker: Der Test prüft das Werkzeug gegen seinen eigenen Typ
    tool = TypeAdapter(CodeExecutionTool20250825Param)
    assert tool.validate_python(app.CLAUDE_CODE_TOOL) == TOOL
    for broken in ({**TOOL, "type": "code_execution_19990101"}, {**TOOL, "name": "foo"}, {"type": TOOL["type"]}):
        with pytest.raises(ValidationError):  # der Test beißt: Der Typ des SDK lehnt eine falsche Angabe ab
            tool.validate_python(broken)


def test_start_claude_batch_gives_every_request_the_tool_and_keeps_the_cache_marker(app):
    fake = FakeClaude()
    app.start_claude_batch(fake, "m", FILES, ["Eins", "Zwei"], "", "Standard", 100, cache=True, code=True)
    for request in fake.batch_requests:
        assert request["params"]["tools"] == [TOOL]
        assert [b.get("cache_control") for b in request["params"]["messages"][0]["content"]] == [CACHE, None]
    other = FakeClaude()
    app.start_claude_batch(other, "m", FILES, ["Eins"], "", "Standard", 100)  # ohne Angabe: kein Werkzeug
    assert "tools" not in json.dumps(other.batch_requests)


def test_the_jsonl_file_for_checking_holds_the_tool_too(app, home):
    app.start_claude_batch(FakeClaude(), "m", FILES, ["Eins"], "", "Standard", 100, code=True)
    [path] = list((home / "data").glob("requests_claude_*.jsonl"))
    assert json.loads(path.read_text("utf-8"))["params"]["tools"] == [TOOL]


# ---------- Die Antwort lesen ----------
def test_the_sample_message_with_files_matches_the_sdk_schema():
    message = Message.model_validate(make_claude_message("Fertig.", files=["file_1", "file_2"]))
    assert [b.type for b in message.content] == ["thinking", "text", "server_tool_use",
                                                   "bash_code_execution_tool_result", "text"]
    result = next(b for b in message.content if b.type == "bash_code_execution_tool_result")
    assert [o.file_id for o in result.content.content] == ["file_1", "file_2"]  # so liest das SDK die Dateien
    MessageBatchIndividualResponse.model_validate(
        {"custom_id": "prompt-1", "result": {"type": "succeeded", "message": make_claude_message(files=["f"])}})


def test_claude_file_ids_reads_every_file_of_every_sandbox_call_in_order_without_duplicates(app):
    message = make_claude_message(files=["file_1", "file_2"])
    message["content"] += make_claude_message(files=["file_2", "file_3"])["content"]  # ein zweiter Aufruf
    assert app.claude_file_ids(message) == ["file_1", "file_2", "file_3"]


@pytest.mark.parametrize("message", [
    {},
    {"content": None},
    {"content": []},
    make_claude_message(),
    {"content": [{"type": "text", "text": "Nur Text"}]},
    {"content": [tool_block("bash_code_execution_tool_result")]},
    {"content": [tool_block("bash_code_execution_tool_result", content=None)]},
    {"content": [tool_block("bash_code_execution_tool_result",
                            content={"type": "bash_code_execution_tool_result_error", "error_code": "unavailable"})]},
    {"content": [tool_block("bash_code_execution_tool_result",
                            content={"type": "bash_code_execution_result", "content": []})]},
    {"content": [tool_block("bash_code_execution_tool_result",
                            content={"content": [{"type": "bash_code_execution_output"}]})]},  # ohne file_id
    {"content": [tool_block("text_editor_code_execution_tool_result", content={"content": [{"file_id": "f"}]})]},
])
def test_claude_file_ids_is_empty_without_files_and_survives_odd_shapes(app, message):
    assert app.claude_file_ids(message) == []


def test_claude_text_separates_the_texts_around_a_tool_call_by_a_blank_line(app):
    assert app.claude_text(make_claude_message("Fertig.", files=["file_1"])) == "Ich erzeuge die Datei.\n\nFertig."


def test_claude_text_has_no_blank_line_before_the_first_text_or_after_the_last(app):
    tools = make_claude_message(files=["f"])["content"][2:4]  # Aufruf der Sandbox und sein Ergebnis
    text = {"type": "text", "text": "Text"}
    assert app.claude_text({"content": [*tools, text]}) == "Text"
    assert app.claude_text({"content": [text, *tools]}) == "Text"
    assert app.claude_text({"content": tools}) == ""


def test_claude_text_survives_a_block_without_a_type(app):
    parts = [{"type": "text", "text": "A"}, {"type": None}, {}, {"type": "text", "text": "B"}]
    assert app.claude_text({"content": parts}) == "AB"


def test_claude_text_still_joins_text_blocks_directly_and_ignores_thinking_in_between(app):
    parts = [{"type": "text", "text": "A"}, {"type": "thinking", "thinking": "…", "signature": "s"},
             {"type": "text", "text": "B"}, {"type": "redacted_thinking", "data": "x"}, {"type": "text", "text": "C"}]
    assert app.claude_text({"content": parts}) == "ABC"  # nur ein Werkzeugaufruf trennt, ein Denkblock nie


def test_parse_claude_line_names_the_files_of_an_answer_and_only_then(app):
    line = {"custom_id": "prompt-1", "result": {"type": "succeeded", "message": make_claude_message(
        "Fertig.", files=["file_1", "file_2"])}}
    row = app.parse_claude_line(line, {"prompt-1": "Mach Dateien"})
    assert row["files"] == [{"id": "file_1"}, {"id": "file_2"}]
    assert row["text"] == "Ich erzeuge die Datei.\n\nFertig." and row["finish"] == "STOP" and row["error"] is None
    plain = {"custom_id": "prompt-1", "result": {"type": "succeeded", "message": make_claude_message()}}
    assert "files" not in app.parse_claude_line(plain, {})


# ---------- Antwort nur mit Datei: kein Fehler „Keine Antwort“ (Issue #138) ----------
def file_only(*file_ids, **over):
    """Antwort, in der Claude Dateien erzeugt, aber keinen Satz dazu schreibt (kein einziger Textblock)."""
    message = make_claude_message("", files=file_ids, **over)
    message["content"] = [b for b in message["content"] if b["type"] != "text"]
    return message


def line_of(message, kind="succeeded"):
    return {"custom_id": "prompt-1", "result": {"type": kind, "message": message}}


def test_a_claude_answer_with_a_file_and_no_text_is_no_error(app):
    row = app.parse_claude_line(line_of(file_only("file_1")), {})
    assert row["text"] == "" and row["error"] is None and row["files"] == [{"id": "file_1"}]


def test_a_claude_answer_without_text_and_without_file_still_reports_the_finish_reason(app):
    row = app.parse_claude_line(line_of(make_claude_message("")), {})
    assert row["error"] == "Keine Antwort (Abschlussgrund: STOP)" and "files" not in row


def test_a_claude_refusal_keeps_its_error_even_with_a_file(app):
    refusal = {"category": "cyber", "explanation": "Dabei helfe ich nicht."}
    row = app.parse_claude_line(line_of(file_only("file_1", refusal=refusal)), {})
    assert row["error"] == "Das Modell hat abgelehnt (Kategorie: cyber): Dabei helfe ich nicht."


def test_a_claude_api_error_stays_unchanged(app):
    row = app.parse_claude_line({"custom_id": "prompt-1", "result": claude_errored(message="Ungültige Anfrage")}, {})
    assert "Ungültige Anfrage" in row["error"] and "files" not in row


def test_claude_row_error_with_a_file_and_no_text_is_none(app):
    message = file_only("file_1")
    assert app.claude_row_error({"type": "succeeded"}, message, "", "STOP", [{"id": "file_1"}]) is None
    assert app.claude_row_error({"type": "succeeded"}, message, "", "STOP") == "Keine Antwort (Abschlussgrund: STOP)"


# ---------- Die Dateien holen und sichern ----------
def test_fetch_claude_batch_saves_the_generated_files_and_names_them_in_the_row(app, home):
    fake = FakeClaude(answers={"prompt-1": {"text": "Fertig.", "files": ["file_x"]}}, generated={"file_x": XLSX})
    (state, rows, error, model), batch_id = fetch(app, fake, "prompt-1", "prompt-2")
    assert (state, error, model) == ("ended", None, "claude-sonnet-5-5")
    first, second = rows
    assert first["files"] == [{"id": "file_x", "name": "Umsatz.xlsx", "size": len(XLSX[1]),
                               "path": f"artifacts/{batch_id}/prompt-1/file_x/Umsatz.xlsx"}]
    assert (home / "data" / first["files"][0]["path"]).read_bytes() == XLSX[1]
    assert "files" not in second  # Die Zeile ohne Dateien bleibt, wie sie war
    assert fake.metadata_calls == ["file_x"] and fake.download_calls == ["file_x"]
    json.dumps(rows)  # alles, was im Verlauf landet, ist JSON


def test_every_file_of_a_row_is_saved_and_a_batch_can_hold_files_in_several_rows(app, home):
    fake = FakeClaude(answers={"prompt-1": {"files": ["file_x", "file_y"]}, "prompt-2": {"files": ["file_z"]}},
                      generated={"file_x": XLSX, "file_y": PDF, "file_z": ("Umsatz.xlsx", b"ANDERER INHALT")})
    (_, rows, _, _), _ = fetch(app, fake, "prompt-1", "prompt-2")
    assert [f["name"] for f in rows[0]["files"]] == ["Umsatz.xlsx", "Bericht.pdf"]
    # derselbe Name in zwei Zeilen: Beide Dateien liegen für sich
    paths = {f["path"] for r in rows for f in r["files"]}
    assert len(paths) == 3
    assert (home / "data" / rows[1]["files"][0]["path"]).read_bytes() == b"ANDERER INHALT"


def test_a_batch_without_files_never_asks_the_files_api(app):
    fake = FakeClaude()
    (_, rows, _, _), _ = fetch(app, fake, "prompt-1", "prompt-2")
    assert len(rows) == 2 and fake.metadata_calls == [] and fake.download_calls == []


def test_a_batch_that_is_still_running_downloads_nothing(app):
    fake = FakeClaude(batch_status="in_progress", answers={"prompt-1": {"files": ["file_x"]}},
                      generated={"file_x": XLSX})
    (state, rows, _, _), _ = fetch(app, fake, "prompt-1")
    assert (state, rows) == ("in_progress", None) and fake.download_calls == []


def test_a_second_fetch_leaves_the_saved_files_alone_even_if_anthropic_has_deleted_them(app, home):
    fake = FakeClaude(answers={"prompt-1": {"files": ["file_x"]}}, generated={"file_x": XLSX})
    batch_id = started(fake, "prompt-1")
    j = {"name": batch_id, "prompts": {}}
    first = app.fetch_claude_batch(fake, j)[1]
    fake.gone.add("file_x")  # bei Anthropic gelöscht oder abgelaufen
    second = app.fetch_claude_batch(fake, j)[1]
    assert second[0]["files"] == first[0]["files"]
    assert fake.metadata_calls == ["file_x"] and fake.download_calls == ["file_x"]  # nur beim ersten Abruf
    assert (home / "data" / second[0]["files"][0]["path"]).read_bytes() == XLSX[1]


def test_a_failing_download_keeps_the_answer_and_the_other_files_and_is_logged(app, caplog):
    fake = FakeClaude(answers={"prompt-1": {"text": "Fertig.", "files": ["file_x", "file_gone"]}},
                      generated={"file_x": XLSX})
    fake.gone.add("file_gone")
    with caplog.at_level(logging.WARNING, logger="aibui"):
        (state, rows, error, _), _ = fetch(app, fake, "prompt-1")
    assert (state, error) == ("ended", None)
    saved, lost = rows[0]["files"]
    assert saved["name"] == "Umsatz.xlsx" and "path" in saved
    assert lost["id"] == "file_gone" and "File not found" in lost["error"] and "path" not in lost
    assert rows[0]["text"].endswith("Fertig.")  # die Antwort ist da
    [line] = [r.getMessage() for r in caplog.records if r.name == "aibui.claude_batch"]
    assert line.startswith("Claude: Die erzeugte Datei file_gone (prompt-1) ließ sich nicht holen: ")


def test_the_next_fetch_tries_a_failed_download_again(app, home):
    fake = FakeClaude(answers={"prompt-1": {"files": ["file_x"]}}, generated={"file_x": XLSX},
                      download_error=ClaudeError(500, "Server kaputt"))
    batch_id = started(fake, "prompt-1")
    j = {"name": batch_id, "prompts": {}}
    [lost] = app.fetch_claude_batch(fake, j)[1][0]["files"]
    assert lost["id"] == "file_x" and "Server kaputt" in lost["error"] and "path" not in lost
    fake.download_error = None
    [found] = app.fetch_claude_batch(fake, j)[1][0]["files"]
    assert (home / "data" / found["path"]).read_bytes() == XLSX[1] and "error" not in found
    assert fake.download_calls == ["file_x", "file_x"]


def test_a_full_disk_is_a_failed_download_not_a_failed_fetch(app, monkeypatch):
    fake = FakeClaude(answers={"prompt-1": {"files": ["file_x"]}}, generated={"file_x": XLSX})

    def boom(src, dst):
        raise OSError("Platte voll")

    monkeypatch.setattr(app.modules["artifacts"].os, "replace", boom)
    (_, rows, error, _), _ = fetch(app, fake, "prompt-1")
    assert error is None and rows[0]["files"][0]["error"] == "Platte voll" and rows[0]["text"]


def test_the_log_names_the_failed_file_but_not_its_content(app, caplog):
    fake = FakeClaude(answers={"prompt-1": {"files": ["file_x"]}}, generated={"file_x": ("Geheim.txt", b"INHALT")},
                      download_error=ClaudeError(403, "Verboten"))
    with caplog.at_level(logging.INFO, logger="aibui"):
        fetch(app, fake, "prompt-1")
    assert "INHALT" not in caplog.text and "file_x" in caplog.text


# ---------- Echter SDK-Code, nur das HTTP ist abgefangen ----------
def test_the_real_sdk_fetches_metadata_and_content_of_a_generated_file_over_http(app, home):
    seen = []

    def responder(request):
        seen.append((request.method, request.url.path))
        path = request.url.path
        if path.endswith("/results"):
            message = make_claude_message("Fertig.", files=["file_gen1"])
            return jsonl_response([{"custom_id": "prompt-1", "result": {"type": "succeeded", "message": message}}])
        if path == "/v1/files/file_gen1/content":
            return bytes_response(b"PK-ECHTE-BYTES")
        if path == "/v1/files/file_gen1":
            return json_response({**file_json("file_gen1", "Umsatz.xlsx", "application/vnd.ms-excel", None),
                                  "size_bytes": 14, "downloadable": True})
        return json_response(batch_json("msgbatch_x", "ended", succeeded=1))

    client = real_claude_client(responder)
    status, rows, error, model = app.fetch_claude_batch(client, {"name": "msgbatch_x", "prompts": {"prompt-1": "P"}})
    assert (status, error, model) == ("ended", None, "claude-sonnet-5-5")
    assert [path for _, path in seen if path.startswith("/v1/files")] == [  # erst die Metadaten, dann der Inhalt
        "/v1/files/file_gen1", "/v1/files/file_gen1/content"]
    assert {method for method, _ in seen} == {"GET"}
    [saved] = rows[0]["files"]
    assert saved["name"] == "Umsatz.xlsx" and saved["size"] == 14
    assert (home / "data" / saved["path"]).read_bytes() == b"PK-ECHTE-BYTES"

"""Tests der Bilder, die Gemini mit der Code-Ausführung erzeugt (Issue #124, #131): das Werkzeug in der Anfrage (Batch
und Hintergrund), die Bilder im Ergebnis erkennen und sichern, und dass die Base64-Daten nirgends im Verlauf oder im
Protokoll landen. Das Sichern selbst steht in tests/test_artifacts.py, die Fakes sind nach dem Schema des SDK gültig.
Am echten Dienst (gemini-4-hydrogen) am 18.12.2026 im Batch- und Hintergrund-Modus bestätigt (Issue #131; README,
„Verifikationsstand“)."""
import base64
import json
import logging
from types import SimpleNamespace

import pytest
from google.genai import interactions, types

from fakes import FakeGemini, make_interaction
from helpers import (
    PROVIDER_GEMINI,
    TAB_JOBS,
    TAB_NEW,
    batch_entry,
    captions,
    click,
    markdown,
    new_app,
    read_history,
    set_prompts,
    write_history,
)

ui = pytest.mark.ui
PNG = b"\x89PNG-diagramm-1"
JPG = b"\xff\xd8-diagramm-2"
B64_PNG, B64_JPG = (base64.b64encode(b).decode() for b in (PNG, JPG))
FILES = [SimpleNamespace(uri="https://example.test/files/a", mime_type="application/pdf", name="files/a")]
BATCH_TOOL = {"code_execution": {}}
BG_TOOL = {"type": "code_execution"}
ENTRY = "batches/abc123def456"
CODE_PARTS = [  # so antwortet generateContent mit Code-Ausführung: Text, Code, Ergebnis, Bild, Text
    {"text": "Ich zeichne das Diagramm."},
    {"executableCode": {"language": "PYTHON", "code": "plt.plot([1, 2])"}},
    {"codeExecutionResult": {"outcome": "OUTCOME_OK", "output": ""}},
    {"inlineData": {"mimeType": "image/png", "data": B64_PNG}},
    {"text": "Fertig."},
]


def answer(parts, key="prompt-1"):
    return {"key": key, "response": {"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}],
                                     "usageMetadata": {"promptTokenCount": 10}, "modelVersion": "gemini-4-carbon"}}


def artifacts(home):
    return home / "data" / "artifacts"


def file_buttons(at):
    return [b.proto.label for b in at.get("download_button") if "herunterladen" in b.proto.label]


# ---------- Das Werkzeug in der Anfrage ----------
def test_the_tools_are_the_ones_of_the_sdk(app):
    assert app.GEMINI_CODE_TOOL == BATCH_TOOL and app.GEMINI_INTERACTION_CODE_TOOL == BG_TOOL
    assert types.Tool.model_validate(app.GEMINI_CODE_TOOL).code_execution is not None
    assert interactions.CodeExecution.model_validate(app.GEMINI_INTERACTION_CODE_TOOL).type == "code_execution"


def test_a_batch_request_carries_the_tool_only_when_code_execution_is_on(app):
    for kwargs, expected in (({}, None), ({"code": False}, None), ({"code": True}, [BATCH_TOOL])):
        fake = FakeGemini()
        app.start_batch(fake, "m", FILES, ["Eins", "Zwei"], "", "high", 100, "name", **kwargs)
        assert [r["request"].get("tools") for r in fake.batch_requests] == [expected, expected]


def test_a_background_request_carries_the_tool_only_when_code_execution_is_on(app):
    plain = app.interaction_request("m", FILES, "Frage", "", "high", 100)
    assert "tools" not in plain and "tools" not in app.interaction_request("m", FILES, "F", "", "high", 100, False)
    assert app.interaction_request("m", FILES, "Frage", "", "high", 100, True)["tools"] == [BG_TOOL]
    fake = FakeGemini()
    app.start_background(fake, "m", FILES, ["Eins", "Zwei"], "", "high", 100, code=True)
    assert [r["tools"] for r in fake.interaction_requests] == [[BG_TOOL], [BG_TOOL]]


# ---------- Bilder im Ergebnis des Batches ----------
def test_a_batch_image_is_saved_and_the_row_names_it_without_the_data(app, home):
    row = app.parse_line(answer(CODE_PARTS), {"prompt-1": "Zeichne"}, entry_name=ENTRY)
    [f] = row["files"]
    assert f["name"] == "bild-1.png" and f["size"] == len(PNG) and len(f["id"]) == app.HASH_LENGTH
    assert f["path"] == f"artifacts/batches-abc123def456/prompt-1/{f['id']}/bild-1.png"
    assert (home / "data" / f["path"]).read_bytes() == PNG
    assert B64_PNG not in json.dumps(row)  # weder in der Zeile noch in usage
    assert row["text"] == "Ich zeichne das Diagramm.\n\nFertig."  # Code und Bild trennen die Texte mit einer Leerzeile


def test_without_the_name_of_the_entry_the_images_are_ignored_and_the_row_has_no_files(app, home):
    row = app.parse_line(answer(CODE_PARTS), {})
    assert "files" not in row and not artifacts(home).exists()


def test_several_images_are_numbered_and_the_same_image_counts_once(app):
    jpg = {"inline_data": {"mime_type": "image/jpeg", "data": B64_JPG}}  # auch die Schreibweise mit Unterstrich
    png = {"inlineData": {"mimeType": "image/png", "data": B64_PNG}}
    row = app.parse_line(answer([png, jpg, png]), {}, entry_name=ENTRY)
    assert [f["name"] for f in row["files"]] == ["bild-1.png", "bild-2.jpg"]


def test_thoughts_and_parts_that_are_no_images_are_ignored(app, home):
    parts = [{"thought": True, "inlineData": {"mimeType": "image/png", "data": B64_PNG}},
             {"inlineData": {"mimeType": "application/pdf", "data": B64_PNG}},
             {"inlineData": {"mimeType": "image/png"}}, {"text": "Nur Text"}]
    row = app.parse_line(answer(parts), {}, entry_name=ENTRY)
    assert "files" not in row and row["text"] == "Nur Text" and not artifacts(home).exists()


def test_a_second_read_does_not_write_the_saved_image_again(app, home):
    [f] = app.parse_line(answer(CODE_PARTS), {}, entry_name=ENTRY)["files"]
    path = home / "data" / f["path"]
    path.write_bytes(b"von Hand veraendert")
    [again] = app.parse_line(answer(CODE_PARTS), {}, entry_name=ENTRY)["files"]
    assert again["path"] == f["path"]
    assert path.read_bytes() == b"von Hand veraendert"


def test_invalid_base64_gives_a_file_with_the_reason_and_logs_no_data(app, home, caplog):
    bad = "!!kein-base64!!"
    with caplog.at_level(logging.WARNING):
        row = app.parse_line(answer([{"inlineData": {"mimeType": "image/png", "data": bad}}, {"text": "Text"}]), {},
                             entry_name=ENTRY)
    [f] = row["files"]
    assert "Base64" in f["error"] and "path" not in f and row["text"] == "Text"
    assert "kein gültiges Base64" in caplog.text and bad not in caplog.text


def test_a_disk_error_gives_a_file_with_the_reason_and_the_answer_stays(app, home, caplog):
    (home / "data").mkdir(exist_ok=True)
    (home / "data" / "artifacts").write_text("keine Ordner möglich")  # data/artifacts ist eine Datei
    with caplog.at_level(logging.WARNING):
        row = app.parse_line(answer(CODE_PARTS), {}, entry_name=ENTRY)
    [f] = row["files"]
    assert f["error"] and "path" not in f and row["text"].endswith("Fertig.")
    assert "ließ sich nicht sichern" in caplog.text and B64_PNG not in caplog.text


def test_fetch_gemini_batch_saves_the_images_under_the_name_of_the_entry(app, home):
    fake = FakeGemini(batch_parts={"prompt-1": CODE_PARTS})
    fake.batch_requests = [{"key": "prompt-1"}, {"key": "prompt-2"}]
    state, rows, error, _ = app.fetch_gemini_batch(fake, batch_entry(name=ENTRY, prompts={"prompt-1": "Z"}))
    assert state == "JOB_STATE_SUCCEEDED" and error is None
    assert len(rows[0]["files"]) == 1 and "files" not in rows[1]
    assert (artifacts(home) / "batches-abc123def456" / "prompt-1").is_dir()


# ---------- Bilder im Ergebnis des Hintergrund-Modus ----------
def test_background_images_are_read_from_the_answer_and_from_the_result_of_the_code(app, home):
    jpg = ("image/jpeg", B64_JPG)
    o = make_interaction("Ich zeichne.", code_images=[("image/png", B64_PNG)], images=[jpg], text_after="Fertig.")
    row = app.parse_interaction(o, "prompt-1", {}, entry_name="bg-1")
    assert [f["name"] for f in row["files"]] == ["bild-1.png", "bild-2.jpg"]
    assert row["text"] == "Ich zeichne.\n\nFertig."
    assert B64_PNG not in json.dumps(row) and B64_JPG not in json.dumps(row)


# ---------- Antwort nur mit Bild: kein Fehler „Keine Antwort“ (Issue #138) ----------
IMAGE_ONLY = [{"inlineData": {"mimeType": "image/png", "data": B64_PNG}}]


def test_a_batch_answer_with_an_image_and_no_text_is_no_error(app):
    row = app.parse_line(answer(IMAGE_ONLY), {}, entry_name=ENTRY)
    assert row["text"] == "" and row["error"] is None and [f["name"] for f in row["files"]] == ["bild-1.png"]


def test_a_batch_answer_without_text_and_without_image_still_reports_the_finish_reason(app):
    assert app.parse_line(answer([]), {}, entry_name=ENTRY)["error"] == "Keine Antwort (finishReason: STOP)"
    only_thought = [{"text": "Überlegung", "thought": True}]  # Denk-Teile zählen weder als Text noch als Datei
    assert app.parse_line(answer(only_thought), {}, entry_name=ENTRY)["error"] == "Keine Antwort (finishReason: STOP)"


def test_an_explicit_batch_error_stays_even_with_an_image(app):
    row = app.parse_line({**answer(IMAGE_ONLY), "error": {"message": "Quota"}}, {}, entry_name=ENTRY)
    assert row["error"] == {"message": "Quota"} and len(row["files"]) == 1


def test_a_background_answer_with_an_image_and_no_text_is_no_error(app):
    o = make_interaction("", images=[("image/png", B64_PNG)])
    row = app.parse_interaction(o, "prompt-1", {}, entry_name="bg-1")
    assert row["text"] == "" and row["error"] is None and [f["name"] for f in row["files"]] == ["bild-1.png"]


def test_a_background_answer_with_a_code_image_and_no_text_is_no_error(app):
    row = app.parse_interaction(make_interaction("", code_images=[("image/png", B64_PNG)]), "prompt-1", {},
                                entry_name="bg-1")
    assert row["error"] is None and len(row["files"]) == 1


def test_a_background_answer_without_text_and_without_image_still_reports_the_finish_reason(app):
    row = app.parse_interaction(make_interaction(""), "prompt-1", {}, entry_name="bg-1")
    assert row["error"] == "Keine Antwort (finishReason: STOP)" and "files" not in row


def test_a_failed_interaction_keeps_its_error_even_with_an_image(app):
    row = app.parse_interaction(make_interaction("", status="failed", images=[("image/png", B64_PNG)]), "prompt-1", {},
                                entry_name="bg-1")
    assert row["error"] == "Die Interaktion ist fehlgeschlagen." and len(row["files"]) == 1


def test_an_image_that_could_not_be_saved_still_counts_as_the_answer(app, monkeypatch):
    def full_disk(*args, **kwargs):
        raise OSError("Platte voll")
    monkeypatch.setattr("aibui.gemini_images.save_artifact", full_disk)
    row = app.parse_line(answer(IMAGE_ONLY), {}, entry_name=ENTRY)
    assert row["error"] is None and row["files"][0]["error"]  # die Anzeige nennt den Grund bei der Datei


@ui
def test_an_ended_batch_with_only_an_image_shows_no_error_box_and_offers_the_image(use_gemini, home):
    write_history(home, [batch_entry(provider=PROVIDER_GEMINI, code=True)])
    fake = use_gemini(batch_parts={"prompt-1": IMAGE_ONLY})
    fake.batch_requests = [{"key": "prompt-1"}]
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.error and file_buttons(at) == ["bild-1.png herunterladen (15 B)"]
    assert not any("Keine Antwort" in m for m in markdown(at) + captions(at))


def test_the_input_of_the_user_and_texts_of_long_decode_steps_are_not_changed(app):
    assert app.interaction_images([{"type": "user_input", "content": [
        {"type": "image", "data": B64_PNG, "mime_type": "image/png"}]}]) == []
    row = app.parse_interaction(make_interaction("Antwort", hops=3), "prompt-1", {}, entry_name="bg-1")
    assert "files" not in row
    assert row["text"] == "Antwort (Teil 1)Antwort (Teil 2)Antwort (Teil 3)"  # ohne Code klebt es wie bisher


def test_a_row_with_a_failed_image_is_fetched_again_and_the_others_stay(app):
    good = {"key": "prompt-1", "files": [{"id": "a", "name": "bild-1.png"}]}
    bad = {"key": "prompt-2", "files": [{"id": "b", "error": "Platte voll"}]}
    plain = {"key": "prompt-3"}
    assert set(app.settled_rows([good, bad, plain])) == {"prompt-1", "prompt-3"}
    assert app.settled_rows(None) == {}


def test_real_batch_shape_deduplicates_images_and_joins_split_text(app, home):
    """Nach den echten Rohdaten aus Issue #131 (gemini-4-hydrogen, Batch): savefig() + show() liefern zwei identische
    inlineData-PNGs, codeExecutionResult hat kein output, und die Antwort kann mitten im Satz auf zwei text-Parts
    geteilt sein."""
    parts = [
        {"executableCode": {"language": "PYTHON", "code": "plt.savefig('d.png')\nplt.show()", "id": "call_1"},
         "thoughtSignature": "sig-1"},
        {"codeExecutionResult": {"outcome": "OUTCOME_OK", "id": "call_1"}},
        {"inlineData": {"mimeType": "image/png", "data": B64_PNG}},
        {"inlineData": {"mimeType": "image/png", "data": B64_PNG}},
        {"text": "Hier ist das Diagramm (andere"},
        {"text": " Farben möglich).", "thoughtSignature": "sig-2"},
    ]
    row = app.parse_line(answer(parts), {"prompt-1": "Zeichne"}, entry_name=ENTRY)
    assert [f["name"] for f in row["files"]] == ["bild-1.png"]
    assert row["text"] == "Hier ist das Diagramm (andere Farben möglich)."
    assert B64_PNG not in json.dumps(row)
    assert (home / "data" / row["files"][0]["path"]).read_bytes() == PNG


def test_real_background_shape_reads_model_output_images_once_and_ignores_top_level_output_image(app, home):
    """Nach den echten Rohdaten aus Issue #131 (gemini-4-hydrogen, Hintergrund): Bilder stehen als image-Inhalt im
    model_output-Schritt, code_execution_result.result ist leer, und output_image steht zusätzlich auf oberster Ebene.
    savefig() + show() erzeugen zwei identische Bilder, die per Hash auf eines reduziert werden."""
    payload = {
        "id": "v1_real_shape_131",
        "status": "completed",
        "model": "gemini-4-hydrogen",
        "created": "2026-12-18T19:30:44Z",
        "updated": "2026-12-18T19:30:44Z",
        "output_image": {"type": "image", "mime_type": "image/png", "data": B64_PNG},
        "output_text": "Hier ist das erzeugte Liniendiagramm.",
        "steps": [
            {"type": "user_input", "content": [{"type": "text", "text": "Zeichne"}]},
            {"type": "thought", "signature": "sig-1"},
            {"type": "code_execution_call", "id": "call_1",
             "arguments": {"language": "python", "code": "plt.savefig('d.png')\nplt.show()"}},
            {"type": "code_execution_result", "call_id": "call_1", "result": "", "is_error": False},
            {"type": "model_output", "content": [
                {"type": "image", "mime_type": "image/png", "data": B64_PNG},
                {"type": "image", "mime_type": "image/png", "data": B64_PNG},
            ]},
            {"type": "thought", "signature": "sig-2"},
            {"type": "model_output", "content": [{"type": "text", "text": "Hier ist das erzeugte Liniendiagramm."}]},
        ],
        "usage": {
            "total_input_tokens": 256,
            "total_cached_tokens": 0,
            "total_output_tokens": 137,
            "total_thought_tokens": 152,
            "total_tool_use_tokens": 2908,
            "total_tokens": 3453,
        },
    }
    interaction = interactions.Interaction.model_validate(payload)
    row = app.parse_interaction(interaction, "prompt-1", {"prompt-1": "Zeichne"}, entry_name="bg-131")
    assert [f["name"] for f in row["files"]] == ["bild-1.png"]
    assert row["text"] == "Hier ist das erzeugte Liniendiagramm."
    assert B64_PNG not in json.dumps(row)
    assert (home / "data" / row["files"][0]["path"]).read_bytes() == PNG


def test_gemini_code_help_reflects_verified_batch_and_background_support(app):
    help_text = app.PROVIDERS[PROVIDER_GEMINI].code.help
    assert "Batch" in help_text and "Hintergrund" in help_text
    assert "offen" not in help_text and "nennt die Doku nicht" not in help_text


# ---------- Oberfläche ----------
@ui
def test_only_the_gemini_and_claude_forms_show_their_code_execution_option(use_all):
    at = new_app()
    at.run()
    assert [c.label for c in at.checkbox if c.key == "code_gemini"] == ["Bilder erzeugen lassen (Code-Ausführung)"]
    assert at.checkbox(key="code_gemini").value is False  # eine bewusste Entscheidung: mehr Token
    assert not [c for c in at.checkbox if c.key == "code_claude"]


@ui
@pytest.mark.parametrize("background", [False, True])
def test_the_option_gives_every_request_the_tool_and_is_stored_in_the_entry(use_gemini, home, background):
    fake = use_gemini()
    at = new_app()
    at.run()
    if background:
        at.radio(key="mode").set_value(at.radio(key="mode").options[1]).run()
    at.checkbox(key="code_gemini").set_value(True)
    set_prompts(at, "Erster Prompt\n---\nZweiter Prompt")
    click(at, "Im Hintergrund starten" if background else "Batch starten")
    assert not at.exception and not at.error
    sent = [r["tools"] for r in fake.interaction_requests] if background else [
        r["request"]["tools"] for r in fake.batch_requests]
    assert sent == [[BG_TOOL if background else BATCH_TOOL]] * 2
    assert read_history(home)[0]["code"] is True
    at.run()
    assert any("Code-Ausführung" in c for c in captions(at))


@ui
def test_without_the_option_no_request_carries_a_tool(use_gemini, home):
    fake = use_gemini()
    at = new_app()
    at.run()
    set_prompts(at, "Erster Prompt")
    click(at, "Batch starten")
    assert "tools" not in json.dumps(fake.batch_requests) and read_history(home)[0]["code"] is False


@ui
def test_an_ended_batch_offers_the_image_and_history_and_log_hold_no_image_data(use_gemini, home):
    write_history(home, [batch_entry(provider=PROVIDER_GEMINI, code=True)])
    fake = use_gemini(batch_parts={"prompt-1": CODE_PARTS})
    fake.batch_requests = [{"key": "prompt-1"}]
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and file_buttons(at) == ["bild-1.png herunterladen (15 B)"]
    assert B64_PNG not in (home / "data" / "batch_jobs.json").read_text("utf-8")
    log = home / "data" / "logs" / "ai-batch-ui.log"
    assert B64_PNG not in (log.read_text("utf-8") if log.exists() else "")


@ui
@pytest.mark.parametrize("fields, expected", [({"code": True}, True), ({}, False)])  # alt: ohne Feld
def test_reuse_inputs_restores_the_option(use_gemini, home, fields, expected):
    entry = batch_entry(provider=PROVIDER_GEMINI, **fields)
    write_history(home, [entry])
    use_gemini()
    at = new_app(TAB_NEW)
    at.session_state["code_gemini"] = not expected
    at.run()
    at.session_state["view"] = TAB_JOBS
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.session_state["view"] == TAB_NEW
    assert at.checkbox(key="code_gemini").value is expected


@ui
def test_deleting_an_entry_removes_its_images(use_gemini, home):
    entry = batch_entry(provider=PROVIDER_GEMINI, code=True)
    write_history(home, [entry])
    fake = use_gemini(batch_parts={"prompt-1": CODE_PARTS})
    fake.batch_requests = [{"key": "prompt-1"}]
    at = new_app(TAB_JOBS)
    at.run()
    assert (artifacts(home) / "batches-abc123def456").is_dir()
    at.button(key="del:" + entry["name"]).click()
    at.run()
    assert read_history(home) == [] and not (artifacts(home) / "batches-abc123def456").exists()

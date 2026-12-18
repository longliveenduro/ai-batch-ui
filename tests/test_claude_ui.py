"""Tests der Claude-Oberfläche (Issue #65, aus test_claude.py geteilt): Formular, Cache-Option, Dateifilter,
Namensvergabe, Jobs-Tab und Eingaben übernehmen.

Gemeinsame Oberflächentests für OpenAI und Claude stehen in tests/test_provider_parity.py, die Claude-Logik in
tests/test_claude.py.
"""
import json
import re

import pytest

import helpers
from fakes import ClaudeError, claude_errored
from helpers import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    TAB_JOBS,
    TAB_NEW,
    button,
    captions,
    claude_entry,
    click,
    finished_batch,
    finished_claude_batch,
    markdown,
    new_app,
    new_claude_app,
    read_history,
    sent_to_browser,
    set_prompts,
    write_history,
)

ui = pytest.mark.ui
PDF = "application/pdf"
CACHE = {"type": "ephemeral", "ttl": "1h"}
CODE_TOOL = {"type": "code_execution_20250825", "name": "code_execution"}  # Issue #43
FILE_X, FILE_Y = ("Umsatz.xlsx", b"PK" * 1024), ("Bericht.pdf", b"%PDF-1.7")  # erzeugte Dateien: 2 KB und 8 Byte


def requests(*keys):
    return [{"custom_id": k, "params": {}} for k in keys]


def file_buttons(at):
    """Die Knöpfe zum Herunterladen erzeugter Dateien (nicht „Ergebnisse als Markdown“)."""
    return [b.proto.label for b in at.get("download_button") if "herunterladen" in b.proto.label]


def generated_files_batch(use_claude, home, **fake_args):
    """Ein Claude-Batch mit Code-Ausführung im Verlauf, dessen erste Antwort zwei erzeugte Dateien nennt: Gibt (Eintrag,
    Ersatzdienst) zurück. Die erste Ausführung der Oberfläche holt das Ergebnis."""
    entry = claude_entry(code=True, prompts={"prompt-1": "Mach Dateien", "prompt-2": "Nur Text"})
    write_history(home, [entry])
    fake = use_claude(answers={"prompt-1": {"text": "Fertig.", "files": ["file_x", "file_y"]}},
                      generated={"file_x": FILE_X, "file_y": FILE_Y}, **fake_args)
    fake.batch_requests = requests("prompt-1", "prompt-2")
    return entry, fake


# ---------- Oberfläche: Anbieter und Formular ----------
@ui
def test_only_the_claude_form_shows_the_prompt_cache_option(use_gemini, use_openai, use_claude):
    use_gemini(), use_openai(), use_claude()
    at = new_app()
    at.run()
    assert not [c for c in at.checkbox if c.key == "cache_claude"]
    at.radio(key="provider").set_value(PROVIDER_OPENAI)
    at.run()
    assert not [c for c in at.checkbox if c.key == "cache_claude"]
    at.radio(key="provider").set_value(PROVIDER_CLAUDE)
    at.run()
    assert not at.exception and [c.label for c in at.checkbox if c.key == "cache_claude"] == [
        "Dateien im Prompt-Cache halten (1 Stunde)"]
    assert at.checkbox(key="cache_claude").value is False  # der Prompt-Cache ist eine bewusste Entscheidung


@ui
def test_the_provider_radio_offers_all_three_providers_in_order(use_gemini):
    use_gemini()
    at = new_app()
    at.run()
    assert at.radio(key="provider").options == [PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE]


# ---------- Oberfläche: Formularwerte beim Anbieterwechsel ----------
@ui
def test_each_provider_keeps_its_own_settings_when_claude_joins_the_switching(use_gemini, use_openai, use_claude):
    use_gemini(), use_openai(), use_claude()
    at = new_app()
    at.run()
    at.selectbox(key="think").set_value("low")
    at.number_input(key="max_batch").set_value(4096)
    at.run()
    at.radio(key="provider").set_value(PROVIDER_OPENAI)
    at.run()
    at.selectbox(key="model_openai").set_value("gpt-6-luna")
    at.selectbox(key="effort").set_value("high")
    at.run()
    at.radio(key="provider").set_value(PROVIDER_CLAUDE)
    at.run()
    at.selectbox(key="model_claude").set_value("claude-opus-5-5")
    at.selectbox(key="effort_claude").set_value("xhigh")
    at.number_input(key="max_claude").set_value(65536)
    at.checkbox(key="cache_claude").set_value(True)
    at.run()
    for _ in range(2):  # zweimal rund durch alle drei: Jeder behält seine eigenen Werte
        for provider in (PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE):
            at.radio(key="provider").set_value(provider)
            at.run()
            assert not at.exception
            if provider == PROVIDER_GEMINI:
                sent_to_browser(at.selectbox(key="think"), "low")
                sent_to_browser(at.number_input(key="max_batch"), 4096)
            elif provider == PROVIDER_OPENAI:
                sent_to_browser(at.selectbox(key="model_openai"), "gpt-6-luna")
                sent_to_browser(at.selectbox(key="effort"), "high")
            else:
                sent_to_browser(at.selectbox(key="model_claude"), "claude-opus-5-5")
                sent_to_browser(at.selectbox(key="effort_claude"), "xhigh")
                sent_to_browser(at.number_input(key="max_claude"), 65536)
                sent_to_browser(at.checkbox(key="cache_claude"), True)


@ui
def test_the_claude_settings_survive_a_run_without_the_claude_key(use_claude):
    use_claude()
    at = new_claude_app()
    at.run()
    at.selectbox(key="effort_claude").set_value("max")
    at.checkbox(key="cache_claude").set_value(True)
    at.run()
    [t for t in at.text_input if t.label == "Claude API-Key"][0].set_value("")  # Formular fehlt einen Lauf lang
    at.run()
    assert not at.button
    [t for t in at.text_input if t.label == "Claude API-Key"][0].set_value("sk-ant-neu")
    at.run()
    assert not at.exception
    sent_to_browser(at.selectbox(key="effort_claude"), "max")
    sent_to_browser(at.checkbox(key="cache_claude"), True)
    assert at.number_input(key="max_claude").proto.value == 32768


# ---------- Oberfläche: Start ----------
@ui
def test_claude_batch_start_uploads_the_files_and_stores_the_entry(use_claude, home, app):
    fake = use_claude()
    at = new_claude_app()
    at.run()
    at.file_uploader[0].set_value([("Buch 1.pdf", b"PDF-1", PDF), ("Buch 2.pdf", b"PDF-2", PDF)])
    at.text_area(key="system").set_value("Sei kurz.")
    at.selectbox(key="effort_claude").set_value("high")
    at.number_input(key="max_claude").set_value(4096)
    set_prompts(at, "Erster Prompt\n---\nZweiter Prompt")
    click(at, "Batch starten")
    assert not at.exception and not at.error and "läuft" in at.success[0].value
    assert fake.uploads == [b"PDF-1", b"PDF-2"] and fake.upload_names == ["Buch 1.pdf", "Buch 2.pdf"]
    assert fake.upload_mimes == [PDF, PDF] and fake.created_batches == [{"count": 2}]
    first, second = fake.batch_requests
    assert (first["custom_id"], second["custom_id"]) == ("prompt-1", "prompt-2")
    params = first["params"]
    assert params["model"] == "claude-fable-5-2" and params["system"] == "Sei kurz."  # die Voreinstellung
    assert params["output_config"] == {"effort": "high"} and params["max_tokens"] == 4096
    assert [b.get("source", {}).get("file_id") or b["text"] for b in params["messages"][0]["content"]] == [
        "file_fake000001", "file_fake000002", "Erster Prompt"]
    assert second["params"]["messages"][0]["content"][-1]["text"] == "Zweiter Prompt"
    entry = read_history(home)[0]
    assert entry["provider"] == PROVIDER_CLAUDE and entry["name"] == "msgbatch_fake000001" and "state" not in entry
    assert (entry["model"], entry["think"], entry["max_out"], entry["cache"]) == (
        "claude-fable-5-2", "high", 4096, False)
    assert entry["pdf"] == "Buch 1.pdf, Buch 2.pdf" and entry["pdfs"] == ["Buch 1.pdf", "Buch 2.pdf"]
    assert entry["system"] == "Sei kurz."
    assert entry["prompts"] == {"prompt-1": "Erster Prompt", "prompt-2": "Zweiter Prompt"}
    assert at.session_state["sel"] == app.entry_label(entry)
    assert (home / "data" / "claude_files.json").exists() and list((home / "data").glob("requests_claude_*.jsonl"))
    assert not (home / "data" / "pdf_files.json").exists() and not (home / "data" / "openai_files.json").exists()


@ui
def test_claude_batch_start_sends_pdf_text_csv_and_images_in_the_order_shown(use_claude, home):
    fake = use_claude()
    at = new_claude_app()
    at.run()
    at.file_uploader[0].set_value([("Bericht.pdf", b"PDF", PDF), ("Foto.png", b"PNG", "image/png"),
                                   ("Notiz.md", b"# Hallo", "text/markdown"), ("Zahlen.csv", b"a,b", "text/csv")])
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and not at.error and "läuft" in at.success[0].value
    assert fake.upload_names == ["Bericht.pdf", "Foto.png", "Notiz.md", "Zahlen.csv"]
    assert fake.upload_mimes == [PDF, "image/png", "text/plain", "text/plain"]  # Text und CSV gehen als text/plain
    content = fake.batch_requests[0]["params"]["messages"][0]["content"]
    assert [(b["type"], b.get("source", {}).get("file_id")) for b in content] == [
        ("document", "file_fake000001"), ("image", "file_fake000002"), ("document", "file_fake000003"),
        ("document", "file_fake000004"), ("text", None)]
    assert read_history(home)[0]["pdf"] == "Bericht.pdf, Foto.png, Notiz.md, Zahlen.csv"  # alle Dateinamen


@ui
def test_claude_blocks_the_start_for_office_files_audio_and_video_and_names_the_files(use_claude):
    fake = use_claude()
    at = new_claude_app()
    at.run()
    docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    at.file_uploader[0].set_value([("Bericht.docx", b"DOCX", docx), ("Buch.pdf", b"PDF", PDF),
                                   ("Ton.mp3", b"MP3", "audio/mpeg")])
    set_prompts(at, "Frage")
    assert len(at.error) == 1
    message = at.error[0].value
    assert "Bericht.docx" in message and "Ton.mp3" in message and "Buch.pdf" not in message
    assert ".docx-Dateien nimmt Claude nicht an" in message and "Exportiere sie als PDF" in message
    assert "Audio nimmt Claude nicht an, nur Gemini" in message and "Der Start ist gesperrt" in message
    assert button(at, "Batch starten").disabled
    at.file_uploader[0].set_value([("Buch.pdf", b"PDF", PDF)])  # die Dateien weg, die Claude nicht annimmt
    at.run()
    assert not at.error and not button(at, "Batch starten").disabled
    assert fake.uploads == []  # bis hierher wurde nichts hochgeladen


@ui
def test_the_same_word_file_is_fine_for_gemini_and_openai_and_blocked_only_while_claude_is_selected(
        use_gemini, use_openai, use_claude):
    use_gemini(), use_openai(), use_claude()
    at = new_app()
    at.session_state["auto_name"] = False
    at.run()
    docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    at.file_uploader[0].set_value([("Bericht.docx", b"DOCX", docx)])
    set_prompts(at, "Frage")
    assert not at.error and not button(at, "Batch starten").disabled  # Gemini nimmt Word an
    at.radio(key="provider").set_value(PROVIDER_OPENAI)
    at.run()
    assert not at.error and not button(at, "Batch starten").disabled  # OpenAI auch
    at.radio(key="provider").set_value(PROVIDER_CLAUDE)
    at.run()
    assert len(at.error) == 1 and button(at, "Batch starten").disabled
    # der Anbieterwechsel verwirft die Datei nicht
    assert [f.name for f in at.file_uploader[0].value] == ["Bericht.docx"]
    at.radio(key="provider").set_value(PROVIDER_GEMINI)
    at.run()
    assert not at.error and not button(at, "Batch starten").disabled


@ui
def test_the_hint_without_a_file_names_what_claude_takes(use_claude, use_gemini):
    use_claude(), use_gemini()
    at = new_claude_app()
    at.run()
    [hint] = [c for c in captions(at) if c.startswith("Keine Datei angehängt")]
    assert "PDF, Text (auch CSV) und Bilder" in hint and "Word" not in hint and "Audio" not in hint
    at.radio(key="provider").set_value(PROVIDER_GEMINI)
    at.run()
    [hint] = [c for c in captions(at) if c.startswith("Keine Datei angehängt")]
    assert "Word" in hint and "Audio und Video" in hint


@ui
def test_the_file_uploader_help_lists_the_extensions_claude_does_not_take(use_claude):
    use_claude()
    at = new_claude_app()
    at.run()
    assert "Nicht bei Claude: .docx" in at.file_uploader[0].proto.help


# ---------- Oberfläche: Prompt-Cache ----------
@ui
def test_the_prompt_cache_option_marks_the_last_file_and_is_stored_in_the_entry(use_claude, home):
    fake = use_claude()
    at = new_claude_app()
    at.run()
    at.file_uploader[0].set_value([("Buch 1.pdf", b"PDF-1", PDF), ("Buch 2.pdf", b"PDF-2", PDF)])
    at.checkbox(key="cache_claude").set_value(True)
    set_prompts(at, "Erster Prompt\n---\nZweiter Prompt")
    click(at, "Batch starten")
    assert not at.exception and not at.error
    for request in fake.batch_requests:  # jede Anfrage trägt dieselbe Marke an derselben Stelle
        assert [b.get("cache_control") for b in request["params"]["messages"][0]["content"]] == [None, CACHE, None]
    assert read_history(home)[0]["cache"] is True
    at.run()
    assert any("Batch (Claude)" in c and "Prompt-Cache (1 Stunde)" in c for c in captions(at))


@ui
def test_without_the_prompt_cache_option_no_request_carries_a_marker(use_claude, home):
    fake = use_claude()
    at = new_claude_app()
    at.run()
    at.file_uploader[0].set_value([("Buch.pdf", b"PDF", PDF)])
    set_prompts(at, "Erster Prompt\n---\nZweiter Prompt")
    click(at, "Batch starten")
    assert "cache_control" not in json.dumps(fake.batch_requests)
    assert read_history(home)[0]["cache"] is False
    at.run()  # beide Tabs werden gezeichnet: Die Zeile des Eintrags im Jobs-Tab nennt den Cache nur, wenn er an war
    assert any("Batch (Claude)" in c for c in captions(at))
    assert not any("Batch (Claude)" in c and "Prompt-Cache" in c for c in captions(at))


# ---------- Oberfläche: Code-Ausführung und erzeugte Dateien (Issue #43) ----------
@ui
def test_only_the_claude_form_shows_the_code_execution_option(use_gemini, use_openai, use_claude):
    use_gemini(), use_openai(), use_claude()
    at = new_app()
    at.run()
    assert not [c for c in at.checkbox if c.key == "code_claude"]
    at.radio(key="provider").set_value(PROVIDER_OPENAI)
    at.run()
    assert not [c for c in at.checkbox if c.key == "code_claude"]
    at.radio(key="provider").set_value(PROVIDER_CLAUDE)
    at.run()
    assert not at.exception and [c.label for c in at.checkbox if c.key == "code_claude"] == [
        "Dateien erzeugen lassen (Code-Ausführung)"]
    assert at.checkbox(key="code_claude").value is False  # die Code-Ausführung kostet extra: eine bewusste Entscheidung


@ui
def test_the_code_execution_option_gives_every_request_the_tool_and_is_stored_in_the_entry(use_claude, home):
    fake = use_claude()
    at = new_claude_app()
    at.run()
    at.checkbox(key="code_claude").set_value(True)
    set_prompts(at, "Erster Prompt\n---\nZweiter Prompt")
    click(at, "Batch starten")
    assert not at.exception and not at.error
    assert [r["params"]["tools"] for r in fake.batch_requests] == [[CODE_TOOL], [CODE_TOOL]]
    assert read_history(home)[0]["code"] is True
    at.run()
    assert any("Batch (Claude)" in c and "Code-Ausführung" in c for c in captions(at))


@ui
def test_without_the_code_execution_option_no_request_carries_a_tool(use_claude, home):
    fake = use_claude()
    at = new_claude_app()
    at.run()
    set_prompts(at, "Erster Prompt\n---\nZweiter Prompt")
    click(at, "Batch starten")
    assert "tools" not in json.dumps(fake.batch_requests)
    assert read_history(home)[0]["code"] is False
    at.run()
    assert any("Batch (Claude)" in c for c in captions(at))
    assert not any("Batch (Claude)" in c and "Code-Ausführung" in c for c in captions(at))


@ui
def test_an_ended_claude_batch_offers_every_generated_file_for_download(use_claude, home):
    entry, fake = generated_files_batch(use_claude, home)
    at = new_claude_app(TAB_JOBS)
    at.run()
    at.run()
    assert not at.exception and not [w for w in at.warning if "nicht verfügbar" in w.value]
    assert file_buttons(at) == ["Umsatz.xlsx herunterladen (2 KB)", "Bericht.pdf herunterladen (8 B)"]
    folder = home / "data" / "artifacts" / entry["name"]
    assert (folder / "prompt-1" / "file_x" / "Umsatz.xlsx").read_bytes() == FILE_X[1]
    assert (folder / "prompt-1" / "file_y" / "Bericht.pdf").read_bytes() == FILE_Y[1]
    rows = read_history(home)[0]["rows"]  # die Pfade stehen im Verlauf, relativ zu data/
    assert [f["path"] for f in rows[0]["files"]] == [f"artifacts/{entry['name']}/prompt-1/file_{k}/{n}"
                                                    for k, (n, _) in (("x", FILE_X), ("y", FILE_Y))]
    assert "files" not in rows[1] and any("Ich erzeuge die Datei." in m for m in markdown(at))
    assert fake.download_calls == ["file_x", "file_y"]


@ui
def test_the_saved_files_stay_available_without_asking_anthropic_again(use_claude, home):
    entry, fake = generated_files_batch(use_claude, home)
    at = new_claude_app(TAB_JOBS)
    at.run()
    at.run()
    fake.gone.update({"file_x", "file_y"})  # bei Anthropic weg
    click(at, "Status prüfen / Ergebnisse laden")
    assert not at.exception and len(file_buttons(at)) == 2 and fake.download_calls == ["file_x", "file_y"]


@ui
def test_a_generated_file_that_could_not_be_fetched_is_a_warning_and_the_check_button_tries_again(use_claude, home):
    entry, fake = generated_files_batch(use_claude, home, download_error=ClaudeError(500, "Server kaputt"))
    at = new_claude_app(TAB_JOBS)
    at.run()
    at.run()
    assert not at.exception and file_buttons(at) == []
    warnings = [w.value for w in at.warning if "nicht verfügbar" in w.value]
    assert len(warnings) == 2 and all("Server kaputt" in w and "Status prüfen" in w for w in warnings)
    assert any("file_x" in w for w in warnings)  # ohne Namen nennt die Warnung die ID
    assert read_history(home)[0]["rows"][0]["text"].endswith("Fertig.")  # die Antwort ist trotzdem gesichert
    fake.download_error = None
    click(at, "Status prüfen / Ergebnisse laden")
    assert not at.exception
    assert file_buttons(at) == ["Umsatz.xlsx herunterladen (2 KB)", "Bericht.pdf herunterladen (8 B)"]
    assert not [w for w in at.warning if "nicht verfügbar" in w.value]
    assert all("error" not in f for f in read_history(home)[0]["rows"][0]["files"])


@ui
def test_a_file_that_was_deleted_from_data_is_shown_as_missing(use_claude, home):
    entry, fake = generated_files_batch(use_claude, home)
    at = new_claude_app(TAB_JOBS)
    at.run()
    at.run()
    (home / "data" / read_history(home)[0]["rows"][0]["files"][0]["path"]).unlink()
    at.run()
    assert file_buttons(at) == ["Bericht.pdf herunterladen (8 B)"]
    [warning] = [w.value for w in at.warning if "nicht verfügbar" in w.value]
    assert "Umsatz.xlsx" in warning and "fehlt in data/artifacts/" in warning


@ui
def test_deleting_an_entry_removes_its_generated_files_too(use_claude, home):
    entry, _ = generated_files_batch(use_claude, home)
    at = new_claude_app(TAB_JOBS)
    at.run()
    at.run()
    folder = home / "data" / "artifacts" / entry["name"]
    assert folder.is_dir()
    at.button(key="del:" + entry["name"]).click()
    at.run()
    assert read_history(home) == [] and not folder.exists() and not at.exception


@ui
def test_reuse_inputs_of_a_claude_entry_restores_the_code_execution_option(use_claude, use_gemini, home):
    entry = claude_entry(code=True)
    write_history(home, [entry])
    use_claude(), use_gemini()
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.session_state["view"] == TAB_NEW
    assert at.checkbox(key="code_claude").value is True


@ui
def test_reuse_inputs_of_a_claude_entry_without_the_code_field_turns_the_option_off(use_claude, use_gemini, home):
    entry = claude_entry()  # Einträge von vor Issue #43 haben das Feld nicht
    write_history(home, [entry])
    use_claude(), use_gemini()
    at = new_claude_app(TAB_NEW)
    at.session_state["code_claude"] = True
    at.run()
    at.session_state["view"] = TAB_JOBS
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.checkbox(key="code_claude").value is False


# ---------- Oberfläche: Namensvergabe ----------
@ui
def test_a_claude_run_is_named_with_gemini_and_the_form_says_so(use_gemini, use_claude, home):
    gemini, claude_fake = use_gemini(name_text="Vertrag auf Fristen prüfen"), use_claude()
    at = new_claude_app(auto_name=True)
    at.run()
    assert any("an Google" in c and "Claude-Lauf" in c for c in captions(at))  # der Auszug verlässt Claude
    at.text_input(key="label_claude").set_value("Eigener Name")
    at.run()
    assert not any("an Google" in c for c in captions(at))  # mit eigenem Namen geht nichts an Google
    at.text_input(key="label_claude").set_value("")
    set_prompts(at, "Prüfe den Vertrag auf Fristen")
    click(at, "Batch starten")
    assert not at.exception and not at.error and not at.warning
    entry = read_history(home)[0]
    assert entry["provider"] == PROVIDER_CLAUDE and entry["label"] == "Vertrag auf Fristen prüfen"
    assert gemini.name_calls[0]["contents"] == "Prüfe den Vertrag auf Fristen"
    assert len(claude_fake.created_batches) == 1
    assert "Vertrag auf Fristen prüfen" not in json.dumps(claude_fake.batch_requests, ensure_ascii=False)  # nur lokal


@ui
def test_without_a_gemini_key_a_claude_run_gets_the_default_name(use_claude, monkeypatch, home):
    monkeypatch.setenv("GEMINI_API_KEY", "")  # kein Gemini-Client, die Namensvergabe fällt still aus
    use_claude()
    at = new_claude_app(auto_name=True)
    at.run()
    assert not at.exception and any("Ohne Gemini API-Key" in c for c in captions(at))
    assert at.text_input(key="label_claude").placeholder.startswith("claude-")
    assert not any("an Google" in c for c in captions(at))
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and not at.error and not at.warning
    assert re.fullmatch(r"claude-\d{8}-\d{4}(-\d+)?", read_history(home)[0]["label"])


# ---------- Oberfläche: Jobs-Tab ----------
@ui
def test_a_batch_that_is_being_canceled_keeps_polling_until_it_ends(use_claude, home):
    write_history(home, [claude_entry()])
    use_claude(batch_status="canceling")
    at = new_claude_app(TAB_JOBS)
    at.run()
    assert not at.exception and any("canceling" in m for m in markdown(at))
    assert any("Automatische Prüfung" in c for c in captions(at)) and "state" not in read_history(home)[0]


@ui
def test_an_ended_claude_batch_keeps_answers_errors_and_expired_requests(use_claude, home):
    write_history(home, [claude_entry(prompts={"prompt-1": "A", "prompt-2": "B", "prompt-3": "C"})])
    fake = use_claude(failing={"prompt-2": claude_errored("overloaded_error", "Zu voll"),
                               "prompt-3": {"type": "expired"}})
    fake.batch_requests = requests("prompt-1", "prompt-2", "prompt-3")
    at = new_claude_app(TAB_JOBS)
    at.run()
    at.run()
    saved = read_history(home)[0]
    assert saved["state"] == "ended" and [bool(r["text"]) for r in saved["rows"]] == [True, False, False]
    assert saved["rows"][1]["error"].startswith("overloaded_error: Zu voll")
    assert saved["rows"][2]["error"].startswith("Abgelaufen")
    assert not at.exception and any("Zu voll" in e.value for e in at.error)


@ui
def test_a_truncated_claude_answer_gets_the_usual_warning(use_claude, home):
    write_history(home, [claude_entry()])
    fake = use_claude(answers={"prompt-1": {"stop_reason": "max_tokens"}})
    fake.batch_requests = requests("prompt-1")
    at = new_claude_app(TAB_JOBS)
    at.run()
    at.run()
    assert read_history(home)[0]["rows"][0]["finish"] == "MAX_TOKENS"
    assert any(w.value == "Abgeschnitten: Denk- und Ausgabe-Token haben das Limit erreicht." for w in at.warning)
    assert not any("Ein Gemini-Batch ist auf" in c for c in captions(at))  # der Gemini-Hinweis gehört nicht hierher


@ui
def test_a_refused_claude_answer_shows_the_reason_and_the_finish_warning(use_claude, home):
    write_history(home, [claude_entry()])
    fake = use_claude(answers={"prompt-1": {"refusal": {"category": "cyber", "explanation": "Dabei helfe ich nicht."}}})
    fake.batch_requests = requests("prompt-1")
    at = new_claude_app(TAB_JOBS)
    at.run()
    at.run()
    row = read_history(home)[0]["rows"][0]
    assert row["finish"] == "REFUSAL" and row["text"] == ""
    assert any(e.value == "Das Modell hat abgelehnt (Kategorie: cyber): Dabei helfe ich nicht." for e in at.error)
    assert any("„REFUSAL“" in w.value for w in at.warning)


# ---------- Oberfläche: Eingaben übernehmen ----------
@ui
def test_reuse_inputs_of_a_claude_entry_restores_the_cache_option(use_claude, use_gemini, home):
    entry = claude_entry(cache=True)
    write_history(home, [entry])
    use_claude(), use_gemini()
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.session_state["view"] == TAB_NEW
    assert at.checkbox(key="cache_claude").value is True


@ui
def test_reuse_inputs_of_a_claude_entry_without_the_cache_field_turns_the_option_off(use_claude, use_gemini, home):
    entry = claude_entry()  # Einträge ohne das Feld cache (und solche mit cache False) schalten die Option aus
    write_history(home, [entry])
    use_claude(), use_gemini()
    at = new_claude_app(TAB_NEW)
    at.session_state["cache_claude"] = True
    at.run()
    at.session_state["view"] = TAB_JOBS
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.checkbox(key="cache_claude").value is False


@ui
def test_reuse_inputs_restores_a_stored_effort_claude_does_not_list(use_claude, use_gemini, home):
    entry = claude_entry(think="minimal")  # keine Stufe von Claude, aber jede Stufe lässt sich eintippen (Issue #10)
    write_history(home, [entry])
    use_claude(), use_gemini()
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.selectbox(key="effort_claude").value == "minimal"
    assert "minimal" in at.selectbox(key="effort_claude").options  # der Wert bleibt sichtbar und wählbar
    assert any("claude-sonnet-5-5 kennt laut Doku die Denktiefe „minimal“ nicht" in w.value for w in at.warning)


@ui
def test_entries_of_all_three_providers_open_next_to_each_other(use_claude, use_openai, use_gemini, home):
    old = finished_batch()
    old.pop("api_model")  # ältere Einträge kennen weder provider noch manche anderen Felder
    entries = [finished_claude_batch(), helpers.finished_openai_batch(), old]
    write_history(home, entries)
    use_claude(), use_openai(), use_gemini()
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.error
    options = at.selectbox(key="sel").options
    assert any(o.startswith("altbatch") for o in options) and any(o.startswith("openai-batch") for o in options)
    assert any(o.startswith("claude-batch") for o in options)
    assert read_history(home) == entries  # der Start ergänzt das Feld provider nicht

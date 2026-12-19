"""Tests der reinen Logik ohne Oberfläche: Parser, Hilfsfunktionen, Dateiverwaltung, Anfrageaufbau."""
import json
import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import helpers
from fakes import ApiError, FakeGemini
from helpers import read_history, write_history


def result_line(key="prompt-1", text="Hallo", finish="STOP", usage=None, parts=None, **extra):
    """Eine Ergebniszeile, wie sie die Batch-API liefert."""
    if usage is None:
        usage = {"promptTokenCount": 100, "candidatesTokenCount": 5, "thoughtsTokenCount": 7}
    response = {"candidates": [{"content": {"parts": parts or [{"text": text}]}, "finishReason": finish}],
                "usageMetadata": usage, "modelVersion": "gemini-4-carbon"}
    return {"key": key, "response": response, **extra}


def test_ui_texts_used_by_tests_match_the_app(app):
    assert app.MODE_BATCH == helpers.MODE_BATCH
    assert app.MODE_BG == helpers.MODE_BG
    assert app.TABS == [helpers.TAB_NEW, helpers.TAB_JOBS]


# ---------- parse_line / parse_results ----------
def test_parse_line_reads_text_tokens_and_model(app):
    row = app.parse_line(result_line(), {"prompt-1": "Frage"})
    assert (row["key"], row["prompt"], row["text"]) == ("prompt-1", "Frage", "Hallo")
    assert (row["in"], row["cached"], row["think"], row["out"]) == (100, 0, 7, 5)
    assert (row["model"], row["finish"], row["error"]) == ("gemini-4-carbon", "STOP", None)
    assert row["usage"]["promptTokenCount"] == 100


@pytest.mark.parametrize("field", ["cachedContentTokenCount", "cached_content_token_count",
                                   "totalCachedTokens", "total_cached_tokens"])
def test_parse_line_accepts_all_known_cache_field_names(app, field):
    assert app.parse_line(result_line(usage={"promptTokenCount": 10, field: 7}), {})["cached"] == 7


def test_parse_line_accepts_snake_case_responses(app):
    response = {"candidates": [{"content": {"parts": [{"text": "A"}]}, "finish_reason": "STOP"}],
                "usage_metadata": {"prompt_token_count": 3, "candidates_token_count": 2, "thoughts_token_count": 1},
                "model_version": "m"}
    row = app.parse_line({"key": "prompt-1", "response": response}, {})
    assert (row["in"], row["out"], row["think"], row["model"], row["finish"]) == (3, 2, 1, "m", "STOP")


@pytest.mark.parametrize("field", ["toolUsePromptTokenCount", "tool_use_prompt_token_count"])
def test_parse_line_reads_the_tool_use_tokens_apart_from_the_prompt(app, field):
    """Issue #137: Die Ergebnisse der Code-Ausführung stehen nicht in promptTokenCount, sondern zusätzlich in tool."""
    usage = {"promptTokenCount": 215, field: 1660}
    row = app.parse_line(result_line(usage=usage), {})
    assert (row["in"], row["tool"]) == (215, 1660) and row["usage"] == usage


def test_parse_line_has_no_tool_field_without_tool_use_tokens(app):
    assert "tool" not in app.parse_line(result_line(), {})
    assert "tool" not in app.parse_line(result_line(usage={"promptTokenCount": 3, "toolUsePromptTokenCount": 0}), {})


def test_parse_line_ignores_thought_parts(app):
    parts = [{"text": "Denkschritt", "thought": True}, {"text": "Antwort"}]
    assert app.parse_line(result_line(parts=parts), {})["text"] == "Antwort"


def test_parse_line_without_text_reports_the_finish_reason(app):
    row = app.parse_line(result_line(parts=[{}], finish="SAFETY"), {})
    assert row["text"] == ""
    assert "SAFETY" in row["error"]


def test_parse_line_passes_errors_through(app):
    obj = {"code": 500, "message": "kaputt"}
    assert app.parse_line({"key": "prompt-2", "error": obj}, {})["error"] == obj
    assert app.parse_line({"key": "prompt-2", "error": "Übersprungen: x"}, {})["error"] == "Übersprungen: x"


def test_parse_line_without_response_has_zero_tokens(app):
    row = app.parse_line({"key": "prompt-1", "error": "x"}, {})
    assert (row["in"], row["cached"], row["think"], row["out"]) == (0, 0, 0, 0)
    assert (row["text"], row["finish"]) == ("", "unbekannt")


def test_parse_line_unknown_key_has_empty_prompt(app):
    assert app.parse_line(result_line(key="prompt-9"), {"prompt-1": "x"})["prompt"] == ""


def test_parse_results_sorts_numerically_and_skips_blank_lines(app):
    raw = "\n".join(json.dumps(result_line(key=f"prompt-{i}")) for i in (10, 2, 1)) + "\n\n"
    assert [r["key"] for r in app.parse_results(raw.encode("utf-8"), {})] == ["prompt-1", "prompt-2", "prompt-10"]


def test_parse_results_puts_unnumbered_keys_first(app):
    raw = "\n".join(json.dumps(result_line(key=k)) for k in ("prompt-3", "sonderfall"))
    assert [r["key"] for r in app.parse_results(raw.encode("utf-8"), {})] == ["sonderfall", "prompt-3"]


def test_pick_skips_none_but_keeps_zero(app):
    assert app.pick({"a": None, "b": 0}, "a", "b", default=9) == 0
    assert app.pick({}, "a", default=5) == 5


# ---------- kleine Hilfsfunktionen ----------
@pytest.mark.parametrize("text, expected", [
    ("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUv/view?usp=sharing", "1AbCdEfGhIjKlMnOpQrStUv"),
    ("https://drive.google.com/open?id=1AbCdEfGhIjKlMnOpQrStUv", "1AbCdEfGhIjKlMnOpQrStUv"),
    ("https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUv/edit", "1AbCdEfGhIjKlMnOpQrStUv"),
    ("  1AbCdEfGhIjKlMnOpQrStUv  ", "1AbCdEfGhIjKlMnOpQrStUv"),
])
def test_drive_id_extracts_the_file_id(app, text, expected):
    assert app.drive_id(text) == expected


def test_entry_label_format(app):
    entry = {"label": "Lauf", "created": "2026-10-19T14:38:00", "name": "batches/abc123def456"}
    assert app.entry_label(entry) == "Lauf (2026-10-19 14:38) def456"


# ---------- Ordner ----------
def test_base_dir_prefers_environment_variable(app, home):
    assert app._base_dir() == home.resolve()
    assert app.CONF_DIR == home.resolve() / "conf" and app.DATA_DIR == home.resolve() / "data"


def test_base_dir_defaults_to_the_project_folder_above_src(app, monkeypatch):
    monkeypatch.delenv("AI_BATCH_UI_HOME")
    assert app._base_dir() == helpers.ROOT  # das Paket aibui liegt in <Projektordner>/src/


def test_base_dir_for_other_file_locations(app, monkeypatch, tmp_path):
    monkeypatch.delenv("AI_BATCH_UI_HOME")
    config = app.modules["config"]  # sein Ort bestimmt den Projektordner; aibui liegt neben dem Hauptskript
    in_src = tmp_path / "projekt" / "src" / "aibui" / "config.py"  # Ordner „src“: der Ordner darüber
    flat = tmp_path / "flach" / "aibui" / "config.py"  # älteres, flaches Layout: der Ordner mit aibui
    monkeypatch.setattr(config, "__file__", str(in_src))
    assert app._base_dir() == (tmp_path / "projekt").resolve()
    monkeypatch.setattr(config, "__file__", str(flat))
    assert app._base_dir() == (tmp_path / "flach").resolve()
    monkeypatch.delattr(config, "__file__")  # ohne Dateiangabe (z. B. exec): der Arbeitsordner
    assert app._base_dir() == Path.cwd()


def test_prepare_folders_creates_both_folders(app, home):
    app.prepare_folders()
    app.prepare_folders()  # ein zweiter Aufruf stört nicht
    assert (home / "conf").is_dir() and (home / "data").is_dir()


def test_prepare_folders_leaves_files_in_the_project_folder_alone(app, home):
    """Seit Issue #34 übernimmt die App keine Dateien eines älteren Stands mehr: Sie bleiben, wo sie sind."""
    names = ["credentials.json", "token.json", "batch_jobs.json", "pdf_files.json", "requests_1.jsonl",
             "batch_jobs.defekt-5.json", "notes.txt"]
    for name in names:
        (home / name).write_text(name)
    app.prepare_folders()
    assert all((home / name).read_text() == name for name in names)
    assert list((home / "conf").iterdir()) == [] and list((home / "data").iterdir()) == []


# ---------- Verlaufsdatei ----------
def test_load_jobs_without_file_is_empty(app):
    assert app.load_jobs() == []


def test_load_jobs_reads_entries(app, home):
    write_history(home, [{"name": "x"}])
    assert app.load_jobs() == [{"name": "x"}]


def test_load_jobs_backs_up_a_corrupt_file(app, home):
    path = helpers.history_path(home)
    path.parent.mkdir(parents=True)
    path.write_text("{kaputt")
    assert app.load_jobs() == []
    backups = list(path.parent.glob("batch_jobs.defekt-*.json"))
    assert len(backups) == 1 and backups[0].read_text() == "{kaputt" and not path.exists()


# Die Beschädigungen aus Issue #111: je Inhalt der Datei (Bytes) ein Teil des Grundes, den die Warnung nennt.
DAMAGED_HISTORY = [
    pytest.param(b'[{"name": "x", ', "Expecting", id="abgeschnitten"),
    pytest.param(b'[{"name": "\xff\xfe"}]', "utf-8", id="kein-UTF-8"),
    pytest.param(b'{"a": 1}', "kein JSON-Array, sondern dict", id="kein-Array"),
    pytest.param(b"42", "kein JSON-Array, sondern int", id="Zahl"),
]


def write_damaged_history(home, content: bytes):
    path = helpers.history_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


@pytest.mark.parametrize("damaged, reason", DAMAGED_HISTORY)
def test_load_jobs_sets_a_damaged_history_aside_and_warns(app, home, caplog, damaged, reason):
    path = write_damaged_history(home, damaged)
    with caplog.at_level(logging.WARNING, logger="aibui"):
        assert app.load_jobs() == []
    backups = list(path.parent.glob("batch_jobs.defekt-*.json"))
    assert [b.read_bytes() for b in backups] == [damaged] and not path.exists()  # unverändert daneben
    warnings = [r for r in caplog.records if r.name == "aibui.history"]
    assert len(warnings) == 1 and warnings[0].levelno == logging.WARNING
    assert all(text in warnings[0].getMessage() for text in ("batch_jobs.json", reason, backups[0].name))


@pytest.mark.parametrize("damaged, reason", DAMAGED_HISTORY)
def test_after_a_damaged_history_is_set_aside_mutate_jobs_writes_a_new_valid_one(app, home, rt, damaged, reason):
    path = write_damaged_history(home, damaged)
    app.mutate_jobs(rt.lock, lambda jobs: jobs.append({"name": "neu"}))
    assert read_history(home) == [{"name": "neu"}]  # gültig, ohne die Einträge der beschädigten Datei
    assert [b.read_bytes() for b in path.parent.glob("batch_jobs.defekt-*.json")] == [damaged]
    app.mutate_jobs(rt.lock, lambda jobs: jobs.append({"name": "zwei"}))
    assert [e["name"] for e in read_history(home)] == ["neu", "zwei"]  # und die nächste Änderung sichert nichts mehr


def test_load_jobs_leaves_a_missing_or_valid_history_alone(app, home, caplog):
    with caplog.at_level(logging.WARNING, logger="aibui"):
        assert app.load_jobs() == []
        assert not (home / "data").exists()  # Lesen legt nichts an
        write_history(home, [{"name": "x"}])
        assert app.load_jobs() == [{"name": "x"}]
    assert not list(helpers.history_path(home).parent.glob("*.defekt-*")) and not caplog.records


def test_mutate_jobs_creates_the_data_folder(app, home, rt):
    app.mutate_jobs(rt.lock, lambda jobs: jobs.append({"name": "a"}))
    assert read_history(home) == [{"name": "a"}]


def test_mutate_jobs_is_thread_safe_and_leaves_no_temp_file(app, home, rt):
    def add(i):
        app.mutate_jobs(rt.lock, lambda jobs: jobs.append({"name": f"e{i}"}))

    threads = [threading.Thread(target=add, args=(i,)) for i in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert sorted(e["name"] for e in read_history(home)) == sorted(f"e{i}" for i in range(30))
    assert not (home / "data" / "batch_jobs.tmp").exists()


# ---------- Datei-Upload ----------
def test_upload_file_different_content_gets_a_new_file(app):
    fake = FakeGemini()
    a, b = app.upload_file(fake, "a.pdf", b"A"), app.upload_file(fake, "b.pdf", b"B")
    assert len(fake.uploads) == 2 and a.uri != b.uri


def test_upload_file_reuploads_when_the_file_expired(app, home):
    fake = FakeGemini()
    app.upload_file(fake, "b.pdf", b"X")
    fake.get_states.append(ApiError(404))  # bei Google abgelaufen
    again = app.upload_file(fake, "b.pdf", b"X")
    assert len(fake.uploads) == 2
    assert list(json.loads((home / "data" / "pdf_files.json").read_text()).values()) == [again.name]


def test_upload_file_reuploads_when_the_remembered_file_is_not_active(app):
    fake = FakeGemini()
    app.upload_file(fake, "b.pdf", b"X")
    fake.get_states.append("PROCESSING")
    app.upload_file(fake, "b.pdf", b"X")
    assert len(fake.uploads) == 2


def test_upload_file_waits_while_google_processes_the_file(app, fake_time):
    fake = FakeGemini(upload_state="PROCESSING", get_states=["PROCESSING", "ACTIVE"])
    f = app.upload_file(fake, "b.pdf", b"X")
    assert f.state.name == "ACTIVE" and fake_time.sleeps == [2, 2]


def test_upload_file_raises_and_remembers_nothing_when_processing_fails(app, home):
    with pytest.raises(RuntimeError, match="FAILED"):
        app.upload_file(FakeGemini(upload_state="FAILED"), "b.pdf", b"X")
    assert not (home / "data" / "pdf_files.json").exists()


@pytest.mark.parametrize("name, mime", [
    ("buch.pdf", "application/pdf"),
    ("Scan.PDF", "application/pdf"),  # Groß- und Kleinschreibung der Endung ist egal
    ("bericht.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("zahlen.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ("tabelle.csv", "text/csv"),
    ("notiz.md", "text/plain"),
    ("daten.json", "text/plain"),
    ("foto.jpeg", "image/jpeg"),
    ("bild.png", "image/png"),
    ("ton.mp3", "audio/mp3"),
    ("film.mp4", "video/mp4"),
])
def test_upload_file_sends_the_mime_type_of_the_extension(app, name, mime):
    fake = FakeGemini()
    f = app.upload_file(fake, name, b"X")
    assert fake.upload_mimes == [mime] and f.mime_type == mime


def test_upload_file_rejects_an_unknown_type_before_anything_is_uploaded(app, home):
    fake = FakeGemini()
    with pytest.raises(ValueError, match="Dateityp .zip"):
        app.upload_file(fake, "archiv.zip", b"X")
    with pytest.raises(ValueError, match="Ohne Endung"):
        app.upload_file(fake, "LIESMICH", b"X")
    assert fake.uploads == [] and not (home / "data" / "pdf_files.json").exists()


def test_upload_file_remembers_any_file_by_content_and_keeps_its_mime_type(app):
    fake = FakeGemini()
    first = app.upload_file(fake, "foto.png", b"BILD")
    again = app.upload_file(fake, "anderes-foto.png", b"BILD")
    assert len(fake.uploads) == 1 and again.uri == first.uri and again.mime_type == "image/png"


# ---------- Batch-Anfragen ----------
PDFS = [SimpleNamespace(uri="https://example.test/v1beta/files/A"), SimpleNamespace(uri="https://example.test/v1beta/files/B")]


def test_start_batch_builds_requests_with_the_files_first(app, home):
    fake = FakeGemini()
    job, keyed = app.start_batch(fake, "gemini-4-carbon", PDFS, ["P1", "P2"], "Sei kurz.", "high", 32768, "lauf")
    assert keyed == {"prompt-1": "P1", "prompt-2": "P2"} and job.name.startswith("batches/")
    assert [r["key"] for r in fake.batch_requests] == ["prompt-1", "prompt-2"]
    request = fake.batch_requests[0]["request"]
    parts = request["contents"][0]["parts"]
    assert [p["file_data"]["file_uri"].rsplit("/", 1)[1] for p in parts[:2]] == ["A", "B"]
    assert all(p["file_data"]["mime_type"] == "application/pdf" for p in parts[:2])
    assert parts[2] == {"text": "P1"}
    assert request["contents"][0]["role"] == "user"
    assert request["generation_config"] == {"max_output_tokens": 32768, "thinking_config": {"thinking_level": "high"}}
    assert request["system_instruction"] == {"parts": [{"text": "Sei kurz."}]}


def test_start_batch_gives_every_file_its_own_mime_type_and_keeps_the_order(app):
    base = "https://example.test/v1beta/files/"
    files = [SimpleNamespace(uri=base + "IMG", mime_type="image/png"),
             SimpleNamespace(uri=base + "DOC", mime_type="application/pdf"),
             SimpleNamespace(uri=base + "TXT", mime_type="text/plain")]
    fake = FakeGemini()
    app.start_batch(fake, "gemini-4-carbon", files, ["P1"], "", "Standard", 1024, "x")
    parts = fake.batch_requests[0]["request"]["contents"][0]["parts"]
    assert [(p["file_data"]["file_uri"].rsplit("/", 1)[1], p["file_data"]["mime_type"]) for p in parts[:3]] == [
        ("IMG", "image/png"), ("DOC", "application/pdf"), ("TXT", "text/plain")]
    assert parts[3] == {"text": "P1"}


def test_start_batch_uploads_the_jsonl_into_the_data_folder_and_creates_the_batch(app, home):
    fake = FakeGemini()
    app.start_batch(fake, "gemini-4-carbon", PDFS, ["P1"], "", "high", 1024, "mein-lauf")
    assert fake.jsonl_uploads[0].parent == home.resolve() / "data"
    assert fake.jsonl_uploads[0].name.startswith("requests_") and fake.jsonl_uploads[0].suffix == ".jsonl"
    assert (fake.jsonl_configs[0].mime_type, fake.jsonl_configs[0].display_name) == ("jsonl", "mein-lauf")
    assert fake.created_batches == [("gemini-4-carbon", "files/jsonl1", {"display_name": "mein-lauf"})]


def test_start_batch_standard_thinking_and_no_system_send_neither(app):
    fake = FakeGemini()
    app.start_batch(fake, "gemini-4-carbon", [], ["P1"], "", "Standard", 2048, "x")
    request = fake.batch_requests[0]["request"]
    assert request["generation_config"] == {"max_output_tokens": 2048}
    assert "system_instruction" not in request
    assert request["contents"][0]["parts"] == [{"text": "P1"}]  # ohne Datei nur der Prompt


def test_start_batch_keeps_umlauts_readable_in_the_file(app, home):
    fake = FakeGemini()
    app.start_batch(fake, "m", [], ["Götzen-Dämmerung"], "", "Standard", 1024, "x")
    assert "Götzen-Dämmerung" in fake.jsonl_uploads[0].read_text("utf-8")


# ---------- Gesprächsverlauf als Text ----------
TURNS = [("Frage eins", "Antwort eins"), ("Frage zwei", "Antwort zwei")]


def talk_entry(count, group=1, mode="sync", **extra):
    """Eintrag mit count Prompts. Gespräche über mehrere Prompts (group > 1) gab es nur im früheren synchronen Modus."""
    prompts = {f"prompt-{i}": f"P{i}" for i in range(1, count + 1)}
    return {"name": "e", "mode": mode, "prompts": prompts, "group": group, **extra}


def talk_rows(entry, skip=()):
    """Je Prompt eine Zeile mit der Antwort „A<Nummer>“."""
    return [{"key": k, "prompt": p, "text": f"A{k.rsplit('-', 1)[1]}", "error": None}
            for k, p in entry["prompts"].items() if k not in skip]


def test_entry_group_reads_group_or_the_old_chat_flag(app):
    sync = {"mode": "sync", "prompts": {"prompt-1": "a", "prompt-2": "b", "prompt-3": "c"}}
    assert app.entry_group(sync) == 1
    assert app.entry_group({**sync, "group": 2}) == 2
    assert app.entry_group({**sync, "chat": True}) == 3  # ältere Einträge: der ganze Lauf ist ein Gespräch
    assert app.entry_group({**sync, "mode": None, "group": 2}) == 1  # Batches kennen keine Gespräche


def test_conversation_text_lists_each_round_with_my_prompt_and_your_answer(app):
    text = app.conversation_text(TURNS, "Neu?")
    assert text.startswith(app.TALK_INTRO)
    order = [app.TALK_BEGIN, "[Runde 1: Mein Prompt]", "Frage eins", "[Runde 1: Deine Antwort dazu]", "Antwort eins",
             "[Runde 2: Mein Prompt]", "Frage zwei", "[Runde 2: Deine Antwort dazu]", "Antwort zwei",
             app.TALK_END, app.TALK_NEW, "Neu?"]
    positions = [text.index(part) for part in order]
    assert positions == sorted(positions)
    assert app.conversation_text(TURNS).endswith(app.TALK_NEW + "\n")  # darunter ist Platz für den neuen Prompt


def test_every_mark_constant_is_recognized_by_the_mark_pattern(app):
    marks = {"begin": app.TALK_BEGIN, "mine": app.TALK_MINE.format(n=7), "yours": app.TALK_YOURS.format(n=7),
             "end": app.TALK_END, "new": app.TALK_NEW}
    for kind, mark in marks.items():
        found = app.TALK_MARK.fullmatch(mark)
        assert found and found.lastgroup == kind, kind


def test_parse_conversation_reads_back_what_conversation_text_wrote(app):
    assert app.parse_conversation(app.conversation_text(TURNS, "Neuer\nPrompt")) == (TURNS, "Neuer\nPrompt")
    assert app.parse_conversation(app.conversation_text(TURNS)) == (TURNS, "")  # noch kein neuer Prompt


def test_parse_conversation_leaves_a_plain_prompt_alone(app):
    for text in ["Ein ganz normaler Prompt\nüber zwei Zeilen", "", "Er erwähnt [Mein neuer Prompt] mitten im Satz"]:
        assert app.parse_conversation(text) == ([], text)


def test_parse_conversation_takes_the_rest_as_new_prompt_when_its_mark_was_deleted(app):
    text = app.conversation_text(TURNS, "Neu?").replace(app.TALK_NEW + "\n", "")
    assert app.parse_conversation(text) == (TURNS, "Neu?")


@pytest.mark.parametrize("deleted", ["[Runde 1: Deine Antwort dazu]", "[Ende des bisherigen Gesprächsverlaufs]",
                                     "[Bisheriger Gesprächsverlauf]"])
def test_parse_conversation_gives_up_on_a_damaged_structure(app, deleted):
    text = app.conversation_text(TURNS, "Neu?").replace(deleted, "")
    assert app.parse_conversation(text) == ([], text)  # zählt als gewöhnlicher Prompt


def test_separator_lines_in_a_text_never_split_the_prompts(app):
    answer = "Oben\n---\nMitte\n  ---  \nUnten\r\n---\r\nEnde"
    text = app.conversation_text([("Frage", answer)], "Neu")
    assert not app.SEPARATOR.search(text) and len(app.SEPARATOR.split(text)) == 1
    assert app.parse_conversation(text)[0][0][1].count("***") == 3  # Markdown liest *** wie ---


def test_talk_safe_touches_only_lone_separator_lines_and_mark_lookalikes(app):
    text = "a --- b\n----\n|---|---|\n---\n[Mein neuer Prompt]\n   [Runde 3: Mein Prompt]  \nok"
    safe = app.talk_safe(text)
    assert safe.splitlines() == ["a --- b", "----", "|---|---|", "***", r"\[Mein neuer Prompt]",
                                 r"\[Runde 3: Mein Prompt]", "ok"]
    assert app.talk_safe(safe) == safe  # ein zweites Mal ändert sich nichts


def test_marks_inside_an_answer_cannot_break_the_structure(app):
    tricky = "Text\n[Runde 1: Mein Prompt]\nmehr\n[Ende des bisherigen Gesprächsverlaufs]\nEnde"
    turns = [("Frage", tricky), ("Zwei", "Antwort zwei")]
    parsed, new = app.parse_conversation(app.conversation_text(turns, "Neu"))
    assert new == "Neu" and len(parsed) == 2 and parsed[1] == ("Zwei", "Antwort zwei")
    assert parsed[0][0] == "Frage" and r"\[Runde 1: Mein Prompt]" in parsed[0][1]
    assert app.conversation_text(parsed, "Neu") == app.conversation_text(turns, "Neu")  # stabil beim Wiederholen


def test_history_turns_of_a_batch_or_single_prompt_is_that_one_round(app):
    for entry in (talk_entry(3, mode="batch"), talk_entry(3, group=1)):
        assert app.history_turns(entry, talk_rows(entry), "prompt-2") == [("P2", "A2")]


def test_history_turns_includes_the_earlier_rounds_of_the_same_conversation(app):
    entry = talk_entry(4, group=2)
    rows = talk_rows(entry)
    assert app.history_turns(entry, rows, "prompt-1") == [("P1", "A1")]
    assert app.history_turns(entry, rows, "prompt-2") == [("P1", "A1"), ("P2", "A2")]
    assert app.history_turns(entry, rows, "prompt-3") == [("P3", "A3")]  # neues Gespräch
    assert app.history_turns(entry, rows, "prompt-4") == [("P3", "A3"), ("P4", "A4")]


def test_history_turns_of_an_old_chat_entry_is_the_whole_run(app):
    entry = {"name": "e", "mode": "sync", "chat": True,
             "prompts": {"prompt-1": "P1", "prompt-2": "P2", "prompt-3": "P3"}}
    assert app.history_turns(entry, talk_rows(entry), "prompt-3") == [("P1", "A1"), ("P2", "A2"), ("P3", "A3")]


def test_history_turns_needs_every_answer_of_the_conversation(app):
    entry = talk_entry(2, group=2)
    assert app.history_turns(entry, talk_rows(entry, skip=["prompt-1"]), "prompt-2") is None
    assert app.history_turns(entry, [{**talk_rows(entry)[0], "text": ""}], "prompt-1") is None  # Fehler statt Antwort
    assert app.history_turns(entry, talk_rows(entry), "prompt-9") is None


def test_history_turns_falls_back_to_the_stored_prompt_when_a_row_lacks_it(app):
    entry = talk_entry(1)
    assert app.history_turns(entry, [{"key": "prompt-1", "text": "A1"}], "prompt-1") == [("P1", "A1")]


def test_a_continued_conversation_grows_by_one_round_each_time_without_nesting(app):
    entry = talk_entry(1)
    turns = app.history_turns(entry, talk_rows(entry), "prompt-1")  # [("P1", "A1")]
    for follow_up in ("Zwei", "Drei", "Vier"):
        sent = app.conversation_text(turns, follow_up)  # so geht die Fortsetzung hinaus
        entry = {**talk_entry(1), "prompts": {"prompt-1": sent}}
        turns = app.history_turns(entry, [{"key": "prompt-1", "prompt": sent, "text": f"A-{follow_up}"}], "prompt-1")
        assert sent.count(app.TALK_BEGIN) == 1
    assert turns == [("P1", "A1"), ("Zwei", "A-Zwei"), ("Drei", "A-Drei"), ("Vier", "A-Vier")]


def test_a_continuation_inside_a_synchronous_conversation_flattens_only_the_first_prompt(app):
    sent = app.conversation_text([("Alt", "Alte Antwort")], "Neu")
    entry = {"name": "e", "mode": "sync", "group": 2, "prompts": {"prompt-1": sent, "prompt-2": "Nachfrage"}}
    rows = [{"key": "prompt-1", "prompt": sent, "text": "A1"}, {"key": "prompt-2", "prompt": "Nachfrage", "text": "A2"}]
    assert app.history_turns(entry, rows, "prompt-2") == [("Alt", "Alte Antwort"), ("Neu", "A1"), ("Nachfrage", "A2")]


def test_short_prompt_shows_the_new_part_of_a_continuation(app):
    assert app.short_prompt("x" * 200) == "x" * 90
    short = app.short_prompt(app.conversation_text(TURNS, "Neue Frage " + "y" * 200))
    assert short.startswith("↪ Neue Frage ") and len(short) == len("↪ ") + 90
